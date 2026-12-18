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

import base64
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
from tests.helpers.upload import sign_up, upload

IST = ZoneInfo("Asia/Kolkata")
CLEAN = Path("data/fixtures/duplicates/clean.csv")


def _b64(obj: dict) -> str:
    return base64.urlsafe_b64encode(json.dumps(obj).encode()).decode().rstrip("=")


def made_up_token(client_id: str = "1000000001", exp: datetime | None = None) -> str:
    exp = exp or datetime.now(UTC) + timedelta(hours=20)
    payload = {"iss": "dhan", "dhanClientId": client_id, "exp": int(exp.timestamp())}
    return f"{_b64({'alg': 'HS512', 'typ': 'JWT'})}.{_b64(payload)}.made-up-signature-for-tests"


# The four trades of data/fixtures/duplicates/clean.csv, written by hand as Dhan's Trade History
# API returns them (field names and shapes from the docs' sample response).
def api_trade(n: int, ts: str, side: str, qty: int, price: float) -> dict:
    return {
        "dhanClientId": "1000000001",
        "orderId": f"9000000{n}",
        "exchangeOrderId": f"1100000000{n}",
        "exchangeTradeId": f"5001{n}",
        "transactionType": side,
        "exchangeSegment": "MCX_COMM",
        "productType": "INTRADAY",
        "orderType": "MARKET",
        "customSymbol": "WIDGETOIL 19 NOV 5000 CALL",
        "securityId": "424242",
        "tradedQuantity": qty,
        "tradedPrice": price,
        "isin": "NA",
        "instrument": "OPTFUT",
        "sebiTax": 0.0,
        "stt": 0.0,
        "brokerageCharges": 0.0,
        "serviceTax": 0.0,
        "exchangeTransactionCharges": 0.0,
        "stampDuty": 0.0,
        "createTime": ts,
        "updateTime": ts,
        "exchangeTime": ts,
        "drvExpiryDate": "2026-11-19",
        "drvOptionType": "CALL",
        "drvStrikePrice": 5000.0,
    }


CLEAN_AS_API = [
    api_trade(1, "2026-10-14 09:20:01", "BUY", 100, 52.00),
    api_trade(2, "2026-10-14 10:11:30", "SELL", 100, 52.15),
    api_trade(3, "2026-10-14 13:40:07", "BUY", 200, 51.90),
    api_trade(4, "2026-10-14 14:55:44", "SELL", 200, 52.05),
]


class FakeDhan:
    """Dhan, as far as the client can see it: records every request, answers from a script."""

    def __init__(
        self, trades: list[dict] | None = None, status: int = 200, error: dict | None = None
    ):
        self.calls: list[tuple[str, str, dict[str, str]]] = []
        self.trades = trades or []
        self.status = status
        self.error = error

    def __call__(self, method: str, url: str, headers: dict[str, str], timeout: float):
        self.calls.append((method, url, dict(headers)))
        if self.error is not None:
            return self.status, json.dumps(self.error).encode()
        if url.endswith("/v2/profile"):
            return 200, json.dumps({"dhanClientId": "1000000001"}).encode()
        page = int(url.rsplit("/", 1)[1]) if "/v2/trades/" in url else 0
        return 200, json.dumps(self.trades if page == 0 else []).encode()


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
    """Read the module itself: no other HTTP method is spelled anywhere in it."""
    source = Path(dc.__file__).read_text(encoding="utf-8")
    for method in ('"POST"', '"PUT"', '"DELETE"', '"PATCH"', "'POST'", "'PUT'", "'DELETE'"):
        assert method not in source, method
    assert "data=" not in source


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
    assert lines[0] == ",".join(dhan_tradebook.HEADER)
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


def test_fetched_and_uploaded_trades_give_the_same_record(client, engine):
    from fastapi.testclient import TestClient

    uploader = TestClient(client.app)
    sign_up(uploader, engine, "U-7", "uploads-a-file")
    assert upload(uploader, CLEAN).status_code == 303

    connected = TestClient(client.app)
    sign_up(connected, engine, "U-8", "connects-dhan")
    _keep_key(engine, "connects-dhan", made_up_token())
    client.app.state.dhan_transport = FakeDhan(CLEAN_AS_API)
    connected.get("/", follow_redirects=False)

    assert _trips(engine, "connects-dhan") == _trips(engine, "uploads-a-file")


# ---------- the visit: fetch since the last fetch, not on every page load ----------


def _row(engine, login_id: str) -> m.BrokerConnection | None:
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader).where(m.Trader.login_id == login_id)).one()
        return sess.scalars(
            select(m.BrokerConnection).where(m.BrokerConnection.trader_id == trader.id)
        ).first()


def _connected(client, engine, login_id: str, trades=None, **key):
    from fastapi.testclient import TestClient

    trader = TestClient(client.app)
    sign_up(trader, engine, "U-9", login_id)
    _keep_key(engine, login_id, made_up_token(), **key)
    fake = FakeDhan(CLEAN_AS_API if trades is None else trades)
    client.app.state.dhan_transport = fake
    return trader, fake


def test_a_second_visit_soon_after_does_not_call_dhan_again(client, engine):
    trader, fake = _connected(client, engine, "visits-twice")
    trader.get("/", follow_redirects=False)
    sent = len(fake.calls)
    assert sent > 0
    trader.get("/", follow_redirects=False)
    assert len(fake.calls) == sent


def test_the_next_fetch_starts_on_the_day_of_the_last_one(client, engine):
    trader, fake = _connected(client, engine, "fetches-since")
    trader.get("/", follow_redirects=False)
    last = _row(engine, "fetches-since").last_fetched_at
    assert last is not None
    with make_session(engine) as sess:
        row = sess.get(m.BrokerConnection, _row(engine, "fetches-since").id)
        row.last_fetched_at = last - bf.FETCH_GAP - timedelta(minutes=1)
        sess.commit()
        since_day = (last - bf.FETCH_GAP - timedelta(minutes=1)).astimezone(IST).date()
    fake.calls.clear()
    trader.get("/", follow_redirects=False)
    history = [url for _, url, _ in fake.calls if "/v2/trades/" in url]
    assert history and all(f"/v2/trades/{since_day.isoformat()}/" in url for url in history)


def test_a_failed_fetch_leaves_the_since_point_and_the_page_still_opens(client, engine):
    trader, fake = _connected(client, engine, "dhan-down")
    fake.error, fake.status = {"errorCode": "DH-908"}, 500
    answer = trader.get("/", follow_redirects=False)
    assert answer.status_code in (200, 303)
    assert answer.headers.get("location", "") != bf.RECONNECT
    row = _row(engine, "dhan-down")
    assert row is not None and row.last_fetched_at is None


# ---------- gate 3: an expired key asks him to connect again ----------


def test_an_expired_key_sends_him_to_connect_again_and_scopes_copy_is_gone(client, engine):
    trader, fake = _connected(
        client, engine, "expired", expires_at=datetime.now(UTC) + timedelta(seconds=1)
    )
    with make_session(engine) as sess:
        row = sess.get(m.BrokerConnection, _row(engine, "expired").id)
        row.key_expires_at = datetime.now(UTC) - timedelta(minutes=1)
        sess.commit()
    answer = trader.get("/", follow_redirects=False)
    assert answer.status_code == 303
    assert answer.headers["location"] == bf.RECONNECT
    assert _row(engine, "expired") is None
    assert fake.calls == []


def test_a_token_dhan_rejects_is_treated_as_expired(client, engine):
    trader, fake = _connected(client, engine, "rejected")
    fake.status = 401
    fake.error = {
        "errorType": "Invalid_Authentication",
        "errorCode": "DH-901",
        "errorMessage": "Client ID or user generated access token is invalid or expired.",
    }
    answer = trader.get("/", follow_redirects=False)
    assert answer.headers.get("location") == bf.RECONNECT
    assert _row(engine, "rejected") is None


# ---------- negative space: the token is never on a page or in a log ----------


def test_the_token_never_reaches_a_page_or_the_log(client, engine, caplog):
    token = made_up_token("1000000999")
    from fastapi.testclient import TestClient

    trader = TestClient(client.app)
    sign_up(trader, engine, "U-10", "never-shown")
    _keep_key(engine, "never-shown", token)
    client.app.state.dhan_transport = FakeDhan(
        status=500, error={"errorCode": "DH-908", "errorMessage": f"echo {token}"}
    )
    with caplog.at_level(logging.DEBUG):
        page = trader.get("/", follow_redirects=True)
    assert token not in page.text
    assert token not in caplog.text


def test_a_trader_without_a_kept_key_never_calls_dhan(client, engine):
    from fastapi.testclient import TestClient

    trader = TestClient(client.app)
    sign_up(trader, engine, "U-11", "no-key")
    fake = FakeDhan(CLEAN_AS_API)
    client.app.state.dhan_transport = fake
    trader.get("/", follow_redirects=False)
    assert fake.calls == []


def test_the_first_fetch_reaches_back_a_year_when_there_is_no_record(client, engine):
    trader, fake = _connected(client, engine, "first-fetch", trades=[])
    trader.get("/", follow_redirects=False)
    history = [url for _, url, _ in fake.calls if "/v2/trades/" in url]
    today = datetime.now(IST).date()
    start = today - timedelta(days=bf.FIRST_LOOKBACK_DAYS)
    assert history[0].endswith(f"/v2/trades/{start.isoformat()}/{today.isoformat()}/0")
