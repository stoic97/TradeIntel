"""TICKET-1190, phase A: the Dhan client, the fetched trades as a record, and the fetch on a visit.

Gate 2: each visit with a kept key fetches his trades since the last fetch and sends them through
the same intake as an upload; the same trades fetched and uploaded give the same record. Gate 3:
an expired key sends him to the page that asks him to connect again. Consent version 3's promise
("Scope's connection ... only ever asks for your trades") rests on the client sending GET requests
to three read paths and nothing else, which is pinned here.

Every token below is made up in the test: a JWT-shaped string with an invented client id and
expiry. No live call is made; a fake transport stands in for Dhan. The API shapes come from Dhan's
own documentation (https://docs.dhanhq.co/docs-export.md, read 18 Dec 2026: Trade History, User
Profile, the DH-901 error), not from this code.
"""

from __future__ import annotations

import json
import logging
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import select

from services.production.accounts import broker_connection as bc
from services.production.accounts import dhan_client as dc
from services.production.accounts import dhan_trades as dt
from services.production.api import broker_fetch as bf
from services.production.ctr.adapters import dhan_tradebook
from services.production.db import models as m
from services.production.db.session import make_session
from tests.helpers import worlds
from tests.helpers.dhan_fake import CLEAN_AS_API, FakeDhan, api_trade, made_up_token
from tests.helpers.upload import upload

IST = ZoneInfo("Asia/Kolkata")
CLEAN = Path("data/fixtures/duplicates/clean.csv")
RIKK = worlds.LOGIN_ID


# ---------- the client sends GET, to three read paths, and nothing else ----------


def test_every_request_is_a_get_to_a_read_path():
    fake = FakeDhan(CLEAN_AS_API)
    client = dc.DhanClient(made_up_token(), transport=fake)
    client.profile()
    client.trades(date(2026, 10, 1), date(2026, 10, 31))
    assert fake.calls, "nothing was sent"
    for method, url, _ in fake.calls:
        assert method == "GET"
        assert url.startswith("https://api.dhan.co/v2/")
        path = url.removeprefix("https://api.dhan.co")
        assert path == "/v2/profile" or path.startswith("/v2/trades/2026-10-01/2026-10-31/")


@pytest.mark.parametrize(
    "path",
    [
        "/v2/orders",
        "/v2/orders/123",
        "/v2/super/orders",
        "/v2/forever/orders",
        "/v2/killswitch",
        "/v2/positions/convert",
        "/v2/ip/modifyIP",
        "/v2/trades/../orders",
        "/v1/trades",
    ],
)
def test_an_order_or_any_other_path_is_refused_before_anything_is_sent(path):
    fake = FakeDhan()
    client = dc.DhanClient(made_up_token(), transport=fake)
    with pytest.raises(dc.NotAllowed):
        client._get(path)
    assert fake.calls == []


def test_the_client_has_no_way_to_send_anything_but_get():
    """Read the module itself: no other HTTP method is spelled anywhere in it.

    Changed by hand for TICKET-1465: one POST is spelled, Dhan's generate-consent on its auth
    host, which asks for a sign-in and carries no body; it is the only one, and no order path
    is spelled."""
    source = Path(dc.__file__).read_text(encoding="utf-8")
    for method in ('"PUT"', '"DELETE"', '"PATCH"', "'POST'", "'PUT'", "'DELETE'"):
        assert method not in source, method
    assert source.count('"POST"') == 1
    assert '("POST", "/app/generate-consent")' in source
    assert "/orders" not in source and "data=" not in source


def test_the_token_goes_in_dhans_header_and_nowhere_else():
    token = made_up_token()
    fake = FakeDhan()
    dc.DhanClient(token, transport=fake).profile()
    ((_, url, headers),) = fake.calls
    assert headers.get("access-token") == token
    assert token not in url


# ---------- errors: DH-901 is the reconnect answer; nothing ever carries the token ----------


def test_dh_901_means_the_token_is_no_good():
    token = made_up_token()
    fake = FakeDhan(
        status=401,
        error={
            "errorType": "Invalid_Authentication",
            "errorCode": "DH-901",
            "errorMessage": "Client ID or user generated access token is invalid or expired.",
        },
    )
    with pytest.raises(dc.TokenRejected) as refused:
        dc.DhanClient(token, transport=fake).profile()
    assert token not in str(refused.value) and token not in repr(refused.value)


@pytest.mark.parametrize("status", [500, 502, 429])
def test_any_other_failure_is_dhan_being_unavailable(status):
    fake = FakeDhan(status=status, error={"errorCode": "DH-908"})
    with pytest.raises(dc.DhanUnavailable):
        dc.DhanClient(made_up_token(), transport=fake).profile()


def test_a_transport_that_breaks_is_dhan_being_unavailable_without_the_token():
    token = made_up_token()

    def broken(method, url, headers, timeout):
        raise OSError(f"connection reset while sending {headers}")

    with pytest.raises(dc.DhanUnavailable) as failed:
        dc.DhanClient(token, transport=broken).profile()
    assert token not in str(failed.value) and token not in repr(failed.value)


def test_the_client_never_shows_its_token():
    token = made_up_token()
    client = dc.DhanClient(token, transport=FakeDhan())
    assert token not in repr(client) and token not in str(client)


# ---------- the token's own facts: whose it is and when it ends ----------


def test_the_tokens_client_id_and_expiry_are_read_from_it():
    exp = datetime(2026, 12, 19, 9, 0, tzinfo=UTC)
    facts = dc.token_facts(made_up_token("1000000777", exp))
    assert facts.client_id == "1000000777"
    assert facts.expires_at == exp


@pytest.mark.parametrize("token", ["not-a-jwt", "a.b", "a.%%%.c", ""])
def test_a_token_that_is_not_a_jwt_has_no_facts(token):
    facts = dc.token_facts(token)
    assert facts.client_id is None and facts.expires_at is None


# ---------- paging, and one trade never counted twice ----------


def test_trades_are_read_page_by_page_until_an_empty_page():
    pages = {0: CLEAN_AS_API[:2], 1: CLEAN_AS_API[2:], 2: []}
    seen = []

    def paged(method, url, headers, timeout):
        n = int(url.rsplit("/", 1)[1])
        seen.append(n)
        return 200, json.dumps(pages.get(n, [])).encode()

    got = dc.DhanClient(made_up_token(), transport=paged).trades(
        date(2026, 10, 1), date(2026, 10, 31)
    )
    assert seen == [0, 1, 2]
    assert [t["exchangeTradeId"] for t in got] == ["50011", "50012", "50013", "50014"]


def test_the_same_trade_on_two_pages_is_one_row():
    rows = dt.to_tradebook(CLEAN_AS_API + [CLEAN_AS_API[0]])
    assert len(rows.strip().splitlines()) == 1 + 4


# ---------- the fetched trades in the tradebook's own shape ----------


def _fills(text: str):
    result = dhan_tradebook.parse(text.splitlines(), trader_id="T", raw_hash="0" * 64)
    return [
        (
            f.ts,
            f.symbol,
            f.expiry,
            f.strike,
            f.option_type,
            f.side,
            f.quantity,
            f.price,
            f.trade_value,
            f.exchange,
            f.segment,
            f.product,
        )
        for f in result.fills
    ], result.rejected


def test_fetched_trades_read_as_the_same_fills_as_the_uploaded_file():
    from_api, rejected = _fills(dt.to_tradebook(CLEAN_AS_API))
    from_file, _ = _fills(CLEAN.read_text(encoding="utf-8"))
    assert rejected == []
    assert from_api == from_file


def test_a_trade_with_an_unknown_segment_is_kept_as_a_row_the_reader_refuses():
    """Nothing is dropped silently: the reader records why it could not read the row."""
    odd = dict(CLEAN_AS_API[0], exchangeSegment="NSE_CURRENCY", exchangeTradeId="777")
    _, rejected = _fills(dt.to_tradebook([odd]))
    assert len(rejected) == 1


def test_the_record_keeps_earlier_days_and_takes_the_fetched_ones_from_the_first_fetched_day():
    earlier = CLEAN.read_text(encoding="utf-8")  # 14 Oct
    later = [
        api_trade(5, "2026-10-15 09:30:00", "BUY", 100, 53.00),
        api_trade(6, "2026-10-15 10:30:00", "SELL", 100, 53.10),
    ]
    text = dt.record_text([earlier], dt.to_tradebook(later), from_day=date(2026, 10, 15))
    lines = text.strip().splitlines()
    # the export's columns, then each fetched trade's own charges
    assert lines[0] == ",".join(dhan_tradebook.CHARGED_HEADER)
    days = sorted(line.split(",")[0] for line in lines[1:])
    assert days == ["2026-10-14"] * 4 + ["2026-10-15"] * 2


def test_a_day_fetched_again_replaces_that_day_rather_than_adding_to_it():
    earlier = CLEAN.read_text(encoding="utf-8")
    text = dt.record_text([earlier], dt.to_tradebook(CLEAN_AS_API), from_day=date(2026, 10, 14))
    assert len(text.strip().splitlines()) == 1 + 4


# ---------- gate 2: through the same intake, the same record ----------


def _trips(engine, login_id: str) -> list[tuple]:
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader).where(m.Trader.login_id == login_id)).one()
        latest = sess.scalars(
            select(m.Import)
            .join(m.Trip, m.Trip.import_id == m.Import.id)
            .where(m.Import.trader_id == trader.id)
            .order_by(m.Import.id.desc())
        ).first()
        assert latest is not None, f"{login_id} has no record"
        trips = sess.scalars(select(m.Trip).where(m.Trip.import_id == latest.id)).all()
        return sorted(
            (
                t.trading_day,
                t.symbol,
                t.segment,
                t.direction,
                t.entry_ts,
                t.exit_ts,
                t.quantity,
                t.entry_price,
                t.exit_price,
                t.gross,
                t.net,
            )
            for t in trips
        )


def _keep_key(engine, login_id: str, token: str, *, expires_at: datetime | None = None) -> None:
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader).where(m.Trader.login_id == login_id)).one()
        bc.grant(sess, trader)
        bc.store_key(
            sess,
            trader,
            "dhan",
            token,
            FILE_KEY_OF(sess),
            expires_at=expires_at or datetime.now(UTC) + timedelta(hours=20),
        )
        sess.commit()


def FILE_KEY_OF(sess) -> str:
    import os

    return os.environ["SCOPE_FILE_KEY"]


def test_fetched_and_uploaded_trades_give_the_same_record(engine):
    """rikk uploads the file; "other", on the same site, connects Dhan and fetches the same trades."""
    rikk = worlds.client_of(worlds.TWO_TRADERS, engine)
    assert upload(rikk, CLEAN).status_code == 303
    other = worlds.log_in(rikk.app, "other")
    _keep_key(engine, "other", made_up_token())
    rikk.app.state.dhan_transport = FakeDhan(CLEAN_AS_API)
    other.get("/", follow_redirects=False)

    assert _trips(engine, "other") == _trips(engine, worlds.LOGIN_ID)


# ---------- the visit: fetch since the last fetch, not on every page load ----------


def _row(engine, login_id: str) -> m.BrokerConnection | None:
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader).where(m.Trader.login_id == login_id)).one()
        return sess.scalars(
            select(m.BrokerConnection).where(m.BrokerConnection.trader_id == trader.id)
        ).first()


def _connected(client, engine, trades=None, **key):
    """rikk (the folder's client: signed up, consented, nothing uploaded) with a kept key."""
    _keep_key(engine, RIKK, made_up_token(), **key)
    fake = FakeDhan(CLEAN_AS_API if trades is None else trades)
    client.app.state.dhan_transport = fake
    return client, fake


def test_a_second_visit_soon_after_does_not_call_dhan_again(client, engine):
    trader, fake = _connected(client, engine)
    trader.get("/", follow_redirects=False)
    sent = len(fake.calls)
    assert sent > 0
    trader.get("/", follow_redirects=False)
    assert len(fake.calls) == sent


def test_the_next_fetch_starts_on_the_day_of_the_last_one(client, engine):
    trader, fake = _connected(client, engine)
    trader.get("/", follow_redirects=False)
    last = _row(engine, RIKK).last_fetched_at
    assert last is not None
    with make_session(engine) as sess:
        row = sess.get(m.BrokerConnection, _row(engine, RIKK).id)
        row.last_fetched_at = last - bf.FETCH_GAP - timedelta(minutes=1)
        sess.commit()
        since_day = (last - bf.FETCH_GAP - timedelta(minutes=1)).astimezone(IST).date()
    fake.calls.clear()
    trader.get("/", follow_redirects=False)
    history = [url for _, url, _ in fake.calls if "/v2/trades/" in url]
    assert history and all(f"/v2/trades/{since_day.isoformat()}/" in url for url in history)


def test_a_failed_fetch_leaves_the_since_point_and_the_page_still_opens(client, engine):
    trader, fake = _connected(client, engine)
    fake.error, fake.status = {"errorCode": "DH-908"}, 500
    answer = trader.get("/", follow_redirects=False)
    assert answer.status_code in (200, 303)
    assert answer.headers.get("location", "") != bf.RECONNECT
    row = _row(engine, RIKK)
    assert row is not None and row.last_fetched_at is None


# ---------- gate 3: an expired key asks him to connect again ----------


def test_an_expired_key_sends_him_to_connect_again_and_scopes_copy_is_gone(client, engine):
    trader, fake = _connected(client, engine, expires_at=datetime.now(UTC) + timedelta(seconds=1))
    with make_session(engine) as sess:
        row = sess.get(m.BrokerConnection, _row(engine, RIKK).id)
        row.key_expires_at = datetime.now(UTC) - timedelta(minutes=1)
        sess.commit()
    answer = trader.get("/", follow_redirects=False)
    assert answer.status_code == 303
    assert answer.headers["location"] == bf.RECONNECT
    # Changed by hand for TICKET-1337: Scope's copy of the key is gone; the row stays with no key
    # and the account it was for, so the accounts list can offer to reconnect that account.
    assert _row(engine, RIKK).token_ciphertext == ""
    assert fake.calls == []


def test_a_token_dhan_rejects_is_treated_as_expired(client, engine):
    trader, fake = _connected(client, engine)
    fake.status = 401
    fake.error = {
        "errorType": "Invalid_Authentication",
        "errorCode": "DH-901",
        "errorMessage": "Client ID or user generated access token is invalid or expired.",
    }
    answer = trader.get("/", follow_redirects=False)
    assert answer.headers.get("location") == bf.RECONNECT
    assert _row(engine, RIKK).token_ciphertext == ""  # the key is gone (changed for TICKET-1337)


# ---------- negative space: the token is never on a page or in a log ----------


def test_the_token_never_reaches_a_page_or_the_log(client, engine, caplog):
    token = made_up_token("1000000999")
    _keep_key(engine, RIKK, token)
    client.app.state.dhan_transport = FakeDhan(
        status=500, error={"errorCode": "DH-908", "errorMessage": f"echo {token}"}
    )
    with caplog.at_level(logging.DEBUG):
        page = client.get("/", follow_redirects=True)
    assert token not in page.text
    assert token not in caplog.text


def test_a_trader_without_a_kept_key_never_calls_dhan(client, engine):
    fake = FakeDhan(CLEAN_AS_API)
    client.app.state.dhan_transport = fake
    client.get("/", follow_redirects=False)
    assert fake.calls == []


def test_the_first_fetch_reaches_back_a_year_when_there_is_no_record(client, engine):
    trader, fake = _connected(client, engine, trades=[])
    trader.get("/", follow_redirects=False)
    history = [url for _, url, _ in fake.calls if "/v2/trades/" in url]
    today = datetime.now(IST).date()
    start = today - timedelta(days=bf.FIRST_LOOKBACK_DAYS)
    assert history[0].endswith(f"/v2/trades/{start.isoformat()}/{today.isoformat()}/0")


# ---------- a fetch never shrinks his record (review of #413, change 1) ----------
#
# rikk uploads the clean file (14 Oct), connects Dhan, and his last fetch was on 15 Oct. The next
# visit fetches 15 Oct onward. The record it writes is the 14 Oct rows from the uploaded file plus
# the fetch, so if that file can't be opened, or is another broker's, nothing must be written.

LATER = [
    api_trade(5, "2026-10-15 09:30:00", "BUY", 100, 53.00),
    api_trade(6, "2026-10-15 10:30:00", "SELL", 100, 53.10),
]


def _uploaded_then_fetched_since(client, engine, *, content: bytes | None = None, name="t.csv"):
    """rikk's record from an upload, a kept key, and a since-point on 15 Oct, long past the gap."""
    answer = (
        upload(client, CLEAN) if content is None else upload(client, content=content, name=name)
    )
    assert answer.status_code == 303
    trader, fake = _connected(client, engine, trades=LATER)
    with make_session(engine) as sess:
        row = sess.get(m.BrokerConnection, _row(engine, RIKK).id)
        row.last_fetched_at = datetime(2026, 10, 15, 4, 0, tzinfo=UTC)
        sess.commit()
    return trader, fake


def _counts(engine) -> tuple[int, int]:
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader).where(m.Trader.login_id == RIKK)).one()
        files = sess.scalars(select(m.RawFile.id).where(m.RawFile.trader_id == trader.id)).all()
        imports = sess.scalars(select(m.Import.id).where(m.Import.trader_id == trader.id)).all()
        return len(files), len(imports)


def _break_the_uploaded_file(client, engine, how: str) -> None:
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader).where(m.Trader.login_id == RIKK)).one()
        raw = sess.scalars(select(m.RawFile).where(m.RawFile.trader_id == trader.id)).one()
        path = Path(client.app.state.settings.file_store) / f"{raw.sha256}.enc"
    assert path.exists()
    if how == "gone":
        path.unlink()
    else:
        path.write_bytes(b"not a file this key encrypted")


def test_a_fetch_keeps_the_earlier_days_and_adds_the_fetched_ones(client, engine):
    """The working case, end to end: 14 Oct from the upload stays, 15 Oct comes from Dhan."""
    trader, _ = _uploaded_then_fetched_since(client, engine)
    before = _trips(engine, RIKK)
    trader.get("/", follow_redirects=False)
    after = _trips(engine, RIKK)
    assert {t[0] for t in after} == {"2026-10-14", "2026-10-15"}
    assert [t for t in after if t[0] == "2026-10-14"] == before


@pytest.mark.parametrize("how", ["gone", "unreadable"])
def test_an_earlier_file_that_cant_be_opened_stops_the_fetch_and_keeps_his_record(
    client, engine, caplog, how
):
    trader, fake = _uploaded_then_fetched_since(client, engine)
    before, counts = _trips(engine, RIKK), _counts(engine)
    since = _row(engine, RIKK).last_fetched_at
    _break_the_uploaded_file(client, engine, how)

    with caplog.at_level(logging.WARNING):
        answer = trader.get("/", follow_redirects=False)

    assert answer.status_code in (200, 303)
    assert answer.headers.get("location", "") != bf.RECONNECT
    assert _trips(engine, RIKK) == before, "the fetch wrote a shorter record"
    assert _counts(engine) == counts, "the fetch wrote a file or a reading"
    assert _row(engine, RIKK).last_fetched_at == since, "the since-point moved"
    assert not [url for _, url, _ in fake.calls if "/v2/trades/" in url], "Dhan was called"
    assert "stopped before writing" in caplog.text


def test_a_record_from_another_brokers_file_is_not_replaced_by_a_fetch(client, engine, caplog):
    """Review note 2: opening Scope never swaps his record for a fetch he did not choose."""
    zerodha = Path("data/fixtures/zerodha_tradebook_sample.csv").read_bytes()
    trader, fake = _uploaded_then_fetched_since(
        client, engine, content=zerodha, name="tradebook-zerodha.csv"
    )
    before, counts = _trips(engine, RIKK), _counts(engine)
    with caplog.at_level(logging.WARNING):
        trader.get("/", follow_redirects=False)
    assert _trips(engine, RIKK) == before
    assert _counts(engine) == counts
    assert not [url for _, url, _ in fake.calls if "/v2/trades/" in url]
    assert "tradebook shape" in caplog.text


def test_only_tradebook_shaped_files_can_be_carried_into_a_fetched_record():
    assert dt.carries(CLEAN.read_text(encoding="utf-8"))
    assert dt.carries("")
    assert not dt.carries("Symbol,Realised P&L\nWIDGETOIL,1500.00\n")


# ---------- review notes 3 and 4: the day's upload cap, and how long home waits ----------


def test_a_fetched_file_does_not_count_against_the_days_uploads(client, engine):
    from services.production.api import limits

    trader, _ = _uploaded_then_fetched_since(client, engine)

    def sent_today() -> int:
        with make_session(engine) as sess:
            me = sess.scalars(select(m.Trader).where(m.Trader.login_id == RIKK)).one()
            return limits._files_today(sess, me)

    sent = sent_today()
    files, _ = _counts(engine)
    trader.get("/", follow_redirects=False)
    assert _counts(engine)[0] == files + 1, "the fetch wrote no file"
    assert sent_today() == sent


def test_the_whole_history_waits_no_longer_than_its_budget(monkeypatch):
    clock = iter([100.0, 100.0, 104.0, 111.0])
    monkeypatch.setattr(dc.time, "monotonic", lambda: next(clock))
    waits: list[float] = []

    def slow(method, url, headers, timeout):
        waits.append(timeout)
        return 200, json.dumps([CLEAN_AS_API[0]]).encode()

    client = dc.DhanClient(made_up_token(), transport=slow)
    with pytest.raises(dc.DhanUnavailable):
        client.trades(date(2026, 10, 1), date(2026, 10, 31), budget=10.0)
    assert waits == [10.0, 6.0]


def test_a_visit_gives_dhan_a_shorter_budget_than_one_page_alone():
    assert bf.VISIT_BUDGET_SECONDS < dc.TIMEOUT_SECONDS
