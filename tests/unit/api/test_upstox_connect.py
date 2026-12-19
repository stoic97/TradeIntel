"""TICKET-1277: the Upstox client, Upstox's fetched trades as a record, and the fetch on a visit.

Consent version 3 promises "Scope's connection to Upstox only ever asks for your trades". An
Upstox token could place an order, so the promise is this client: GET only, to the profile and
the day's trades, plus the one POST that turns his sign-in into a day's token
(``/v2/login/authorization/token``). Anything else is refused before it is sent. Gate 3: fetched
trades go through the same intake as Upstox's trade report, and the same day fetched and uploaded
gives the same record.

Gate 2, measured from Upstox's documentation (read 18 Dec 2026): Get Trades lists today's trades
with their times; Trade History reaches three financial years back but gives each trade's date
with no time of day ("trade_date" : "2023-03-28"), and a trip's entry and exit need the time. So a
connection fills from today and the downloaded report fills the past.

Every key, secret, token, code and user id is made up. No live call is made; a fake transport
stands in for Upstox. The API shapes come from Upstox's documentation, not from this code.
"""

from __future__ import annotations

import importlib
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from urllib.parse import parse_qs, urlparse
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import select

from scripts import make_upstox_fixture
from services.production.accounts import broker_connection as bc
from services.production.accounts import deletion
from services.production.ctr.intake import outcomes as oc
from services.production.ctr.intake import pipeline as pl
from services.production.db import models as m
from services.production.db.session import make_session
from tests.helpers import worlds
from tests.helpers.upload import upload
from tests.helpers.upstox_fake import (
    ACCESS_TOKEN,
    API_KEY,
    API_SECRET,
    CODE,
    SAME_DAY_AS_REPORT,
    SAME_DAY_AS_UPSTOX,
    USER_ID,
    FakeUpstox,
    as_if_read,
    upstox_trade,
)


@pytest.fixture(autouse=True)
def _upstox_read(monkeypatch):
    """Changed by hand: connect is offered only while Scope reads Upstox's trades (ruling of
    19 Dec), so these tests of the connection run as once it does."""
    as_if_read(monkeypatch)


IST = ZoneInfo("Asia/Kolkata")
RIKK = worlds.LOGIN_ID
BASE = "https://api.upstox.com"
REDIRECT = "https://scope.example/connect/upstox/callback"


def _mod(name: str):
    """The module under test, or an assertion that it isn't built yet."""
    try:
        return importlib.import_module(name)
    except ModuleNotFoundError as missing:
        raise AssertionError(f"{name} is not built yet") from missing


def uc():
    return _mod("services.production.accounts.upstox_client")


def uf():
    return _mod("services.production.accounts.upstox_fetched")


def upf():
    return _mod("services.production.api.upstox_fetch")


# ---------- the client: GET to two read paths, one POST to the token exchange, nothing else ----------


def test_every_request_is_a_read_or_the_token_exchange():
    fake = FakeUpstox(SAME_DAY_AS_UPSTOX)
    answer = uc().UpstoxClient(transport=fake).exchange(CODE, API_KEY, API_SECRET, REDIRECT)
    assert answer["access_token"] == ACCESS_TOKEN and answer["user_id"] == USER_ID
    reader = uc().UpstoxClient(ACCESS_TOKEN, transport=fake)
    reader.profile()
    assert len(reader.trades()) == 4
    sent = [(method, url.removeprefix(BASE)) for method, url, _, _ in fake.calls]
    assert sent == [
        ("POST", "/v2/login/authorization/token"),
        ("GET", "/v2/user/profile"),
        ("GET", "/v2/order/trades/get-trades-for-day"),
    ]


def test_the_token_exchange_sends_what_upstox_asks_in_the_body_and_nowhere_else():
    fake = FakeUpstox()
    uc().UpstoxClient(transport=fake).exchange(CODE, API_KEY, API_SECRET, REDIRECT)
    ((_, url, headers, body),) = fake.calls
    # Upstox's Get Token page: code, client_id, client_secret, redirect_uri and
    # grant_type=authorization_code, as a form.
    assert parse_qs(body.decode()) == {
        "code": [CODE],
        "client_id": [API_KEY],
        "client_secret": [API_SECRET],
        "redirect_uri": [REDIRECT],
        "grant_type": ["authorization_code"],
    }
    assert API_SECRET not in url and API_SECRET not in str(headers)


@pytest.mark.parametrize(
    "method,path",
    [
        ("POST", "/v2/order/place"),
        ("POST", "/v3/order/place"),
        ("PUT", "/v2/order/modify"),
        ("DELETE", "/v2/order/cancel"),
        ("POST", "/v2/order/multi/place"),
        ("GET", "/v2/order/retrieve-all"),
        ("GET", "/v2/portfolio/short-term-positions"),
        ("GET", "/v2/charges/historical-trades"),
        ("POST", "/v2/order/trades/get-trades-for-day"),
        ("GET", "/v2/login/authorization/token"),
        ("GET", "/v2/order/trades/get-trades-for-day/../../order/place"),
    ],
)
def test_an_order_or_any_other_request_is_refused_before_anything_is_sent(method, path):
    fake = FakeUpstox()
    client = uc().UpstoxClient(ACCESS_TOKEN, transport=fake)
    with pytest.raises(uc().NotAllowed):
        client._send(method, path)
    assert fake.calls == []


def test_the_module_spells_no_method_but_get_and_the_one_post():
    source = Path(uc().__file__).read_text(encoding="utf-8")
    for method in ('"PUT"', '"DELETE"', '"PATCH"', "'PUT'", "'DELETE'", "'PATCH'"):
        assert method not in source, method
    assert source.count('"POST"') == 1, "one POST, to the token exchange"
    assert "/order/place" not in source and "/order/modify" not in source
    assert "/order/cancel" not in source and "/gtt" not in source


def test_the_token_goes_in_the_bearer_header_and_the_url_carries_nothing_of_his():
    fake = FakeUpstox()
    uc().UpstoxClient(ACCESS_TOKEN, transport=fake).profile()
    ((_, url, headers, _),) = fake.calls
    assert headers["Authorization"] == f"Bearer {ACCESS_TOKEN}"
    assert ACCESS_TOKEN not in url


def test_an_ended_token_is_rejected_and_no_error_carries_a_credential():
    fake = FakeUpstox(status=401)
    with pytest.raises(uc().TokenRejected) as refused:
        uc().UpstoxClient(ACCESS_TOKEN, transport=fake).trades()
    assert ACCESS_TOKEN not in str(refused.value) and ACCESS_TOKEN not in repr(refused.value)


def test_a_failed_exchange_is_rejected_without_the_secret():
    fake = FakeUpstox(token_status=401)
    with pytest.raises(uc().TokenRejected) as refused:
        uc().UpstoxClient(transport=fake).exchange(CODE, API_KEY, API_SECRET, REDIRECT)
    for secret in (API_SECRET, API_KEY, CODE):
        assert secret not in str(refused.value)


@pytest.mark.parametrize("status", [500, 502, 429, 400])
def test_any_other_failure_is_upstox_being_unavailable(status):
    with pytest.raises(uc().UpstoxUnavailable):
        uc().UpstoxClient(ACCESS_TOKEN, transport=FakeUpstox(status=status)).trades()


def test_a_transport_that_breaks_is_upstox_being_unavailable():
    def broken(method, url, headers, body, timeout):
        raise OSError(f"refused {headers}")

    with pytest.raises(uc().UpstoxUnavailable) as failed:
        uc().UpstoxClient(ACCESS_TOKEN, transport=broken).trades()
    assert ACCESS_TOKEN not in str(failed.value)


def test_the_client_never_shows_its_token():
    client = uc().UpstoxClient(ACCESS_TOKEN, transport=FakeUpstox())
    for shown in (repr(client), str(client)):
        assert ACCESS_TOKEN not in shown


def test_the_login_page_is_upstoxs_own_with_his_app_and_scopes_callback():
    url = uc().login_url(API_KEY, REDIRECT, "madeupstate")
    parts = urlparse(url)
    assert f"{parts.scheme}://{parts.netloc}{parts.path}" == (
        "https://api.upstox.com/v2/login/authorization/dialog"
    )
    assert parse_qs(parts.query) == {
        "response_type": ["code"],
        "client_id": [API_KEY],
        "redirect_uri": [REDIRECT],
        "state": ["madeupstate"],
    }
    assert API_SECRET not in url


@pytest.mark.parametrize(
    "now_ist,ends_ist",
    [
        # Upstox: the token lasts "until 3:30 AM the following day, regardless of the time it was
        # generated". Worked by hand: the next 03:30 in India.
        ("2026-12-18 09:15", "2026-12-19 03:30"),
        ("2026-12-18 23:59", "2026-12-19 03:30"),
        ("2026-12-19 03:00", "2026-12-19 03:30"),
        ("2026-12-19 03:30", "2026-12-20 03:30"),
    ],
)
def test_a_days_token_ends_at_the_next_half_past_three_in_the_morning_in_india(now_ist, ends_ist):
    now = datetime.fromisoformat(now_ist).replace(tzinfo=IST)
    assert uc().next_half_past_three(now.astimezone(UTC)) == datetime.fromisoformat(
        ends_ist
    ).replace(tzinfo=IST)


# ---------- gate 3: Upstox's trades, read as the trade report is read ----------


def _fills(text: str):
    reader = oc.adapter_for("upstox_trades_v1")
    assert reader is not None and reader.read_map is not None, "Upstox is read from its map"
    result = reader.parse(text.splitlines(), trader_id="T", raw_hash="0" * 64)
    return [
        (
            f.ts,
            f.exchange,
            f.segment,
            f.symbol,
            f.expiry,
            f.strike,
            f.option_type,
            f.side,
            f.quantity,
            f.price,
            f.trade_value,
        )
        for f in result.fills
    ], result.rejected


OWN_LINE = "Not a trade: the broker's own line."


def _report_text() -> str:
    """The made-up report as an upload reads it: the workbook, then the reader's own lines."""
    return pl.text_of(make_upstox_fixture.build(SAME_DAY_AS_REPORT))


def test_fetched_trades_read_as_the_same_fills_as_the_report():
    from_upstox, rejected = _fills(uf().to_report(SAME_DAY_AS_UPSTOX))
    from_file, file_rejected = _fills(_report_text())
    # Changed by hand: main's made-up report now ends with a note under the last row, which the
    # reader refuses as the broker's own line. The fetched report has no such line.
    assert rejected == []
    assert [r.reason for r in file_rejected] == [OWN_LINE]
    assert len(from_upstox) == 4
    assert from_upstox == from_file


def test_the_same_trade_twice_is_one_row():
    twice = [*SAME_DAY_AS_UPSTOX, SAME_DAY_AS_UPSTOX[0]]
    lines = uf().to_report(twice).strip().splitlines()
    assert lines[0] == ",".join(uf().HEADER)
    assert len(lines) == 1 + 4


def test_a_future_is_kept_as_a_row_the_reader_refuses_with_its_reason():
    """The reader reads options only on the F&O side: a future is written, never dropped or
    guessed, and the reader says why it can't read it."""
    future = upstox_trade(9, "02-Nov-2026 13:00:00", "NIFTY FUT 24 NOV 26", "NFO", "BUY", 65, 24100)
    fills, rejected = _fills(uf().to_report([future]))
    assert fills == [] and len(rejected) == 1
    assert "call or put" in rejected[0].reason


def test_an_exchange_the_reader_doesnt_know_is_kept_for_it_to_refuse():
    crude = upstox_trade(
        8, "02-Nov-2026 19:05:00", "CRUDEOIL FUT 18 DEC 26", "MCX", "BUY", 100, 5800
    )
    fills, rejected = _fills(uf().to_report([crude]))
    assert fills == [] and len(rejected) == 1


def test_the_record_keeps_earlier_days_and_takes_the_fetched_day_from_the_fetch():
    later = [
        upstox_trade(6, "03-Nov-2026 09:30:00", "INFY-EQ", "NSE", "BUY", 1, 1601.0),
        upstox_trade(7, "03-Nov-2026 10:30:00", "INFY-EQ", "NSE", "SELL", 1, 1605.0),
    ]
    text = uf().record_text([_report_text()], uf().to_report(later), from_day=date(2026, 11, 3))
    lines = text.strip().splitlines()
    assert lines[0] == ",".join(uf().HEADER)
    # Changed by hand: the report's note line is carried as it is, for the reader to refuse.
    dated = [line[:10] for line in lines[1:] if line[:2].isdigit()]
    assert sorted(dated) == ["02-11-2026"] * 4 + ["03-11-2026"] * 2


def test_a_day_fetched_again_replaces_that_day_rather_than_adding_to_it():
    text = uf().record_text(
        [_report_text()], uf().to_report(SAME_DAY_AS_UPSTOX), from_day=date(2026, 11, 2)
    )
    # Changed by hand: the report's note line is carried as it is; the day's four trades come
    # from the fetch alone.
    lines = text.strip().splitlines()[1:]
    assert len([line for line in lines if line[:2].isdigit()]) == 4


def test_a_file_in_another_brokers_shape_is_not_carried():
    dhan = "Date,Time,Name,Buy/Sell,Order,Exchange,Segment,Quantity/Lot,Trade Price\n2026-11-01,x\n"
    text = uf().record_text([dhan], uf().to_report([]), from_day=date(2026, 11, 2))
    assert text.strip().splitlines() == [",".join(uf().HEADER)]


# ---------- gate 3 through the intake: the same day fetched and uploaded, the same record ----------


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


def _file_key() -> str:
    import os

    return os.environ["SCOPE_FILE_KEY"]


def _keep(engine, login_id: str, *, expires_at: datetime | None = None) -> None:
    """A development account that has agreed and connected: his app kept, and a day's token."""
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader).where(m.Trader.login_id == login_id)).one()
        trader.development_data = True
        bc.grant(sess, trader)
        bc.store_app(sess, trader, "upstox", USER_ID, API_KEY, API_SECRET, _file_key())
        bc.store_key(
            sess,
            trader,
            "upstox",
            ACCESS_TOKEN,
            _file_key(),
            expires_at=expires_at or datetime.now(UTC) + timedelta(hours=10),
            account=USER_ID,
        )
        sess.commit()


def test_fetched_and_uploaded_trades_give_the_same_record(engine):
    """rikk uploads Upstox's report; "other", on the same site, connects and fetches the day."""
    rikk = worlds.client_of(worlds.TWO_TRADERS, engine)
    sent = upload(rikk, content=make_upstox_fixture.build(SAME_DAY_AS_REPORT), name="trade.xlsx")
    assert sent.status_code == 303
    other = worlds.log_in(rikk.app, "other")
    _keep(engine, "other")
    rikk.app.state.upstox_transport = FakeUpstox(SAME_DAY_AS_UPSTOX)
    other.get("/", follow_redirects=False)

    assert _trips(engine, "other") == _trips(engine, worlds.LOGIN_ID)


# ---------- the visit ----------


def _row(engine, login_id: str = RIKK, broker: str = "upstox") -> m.BrokerConnection | None:
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader).where(m.Trader.login_id == login_id)).one()
        return sess.scalars(
            select(m.BrokerConnection).where(
                m.BrokerConnection.trader_id == trader.id,
                m.BrokerConnection.broker == broker,
            )
        ).first()


def _app(engine, login_id: str = RIKK, broker: str = "upstox") -> m.BrokerApp | None:
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader).where(m.Trader.login_id == login_id)).one()
        return sess.scalars(
            select(m.BrokerApp).where(
                m.BrokerApp.trader_id == trader.id, m.BrokerApp.broker == broker
            )
        ).first()


def test_a_visit_fetches_the_days_trades_with_the_kept_token(client, engine):
    _keep(engine, RIKK)
    fake = FakeUpstox(SAME_DAY_AS_UPSTOX)
    client.app.state.upstox_transport = fake
    client.get("/", follow_redirects=False)
    assert [url.removeprefix(BASE) for _, url, _, _ in fake.calls] == [
        "/v2/order/trades/get-trades-for-day"
    ]
    assert _row(engine).last_fetched_at is not None


def test_a_second_visit_soon_after_does_not_call_upstox_again(client, engine):
    _keep(engine, RIKK)
    fake = FakeUpstox(SAME_DAY_AS_UPSTOX)
    client.app.state.upstox_transport = fake
    client.get("/", follow_redirects=False)
    sent = len(fake.calls)
    client.get("/", follow_redirects=False)
    assert len(fake.calls) == sent


def test_an_ended_token_asks_him_to_sign_in_again_and_keeps_the_app(client, engine):
    _keep(engine, RIKK)
    with make_session(engine) as sess:
        row = sess.get(m.BrokerConnection, _row(engine).id)
        row.key_expires_at = datetime.now(UTC) - timedelta(minutes=1)
        sess.commit()
    fake = FakeUpstox(SAME_DAY_AS_UPSTOX)
    client.app.state.upstox_transport = fake
    home = client.get("/", follow_redirects=False)
    assert home.status_code == 303 and home.headers["location"] == upf().RECONNECT
    assert fake.calls == []
    assert _row(engine) is None, "Scope's copy of the day's token is gone"
    assert _app(engine) is not None, "the app's key and secret stay"


def test_a_token_upstox_rejects_is_treated_as_ended(client, engine):
    _keep(engine, RIKK)
    client.app.state.upstox_transport = FakeUpstox(status=401)
    home = client.get("/", follow_redirects=False)
    assert home.status_code == 303 and home.headers["location"] == upf().RECONNECT
    assert _row(engine) is None and _app(engine) is not None


def test_a_failed_fetch_leaves_the_since_point_and_the_page_still_opens(client, engine):
    _keep(engine, RIKK)
    client.app.state.upstox_transport = FakeUpstox(status=502)
    home = client.get("/", follow_redirects=False)
    assert home.status_code in (200, 303)
    assert home.headers.get("location") != upf().RECONNECT
    assert _row(engine).last_fetched_at is None


def test_a_trader_without_a_kept_token_never_calls_upstox(client, engine):
    fake = FakeUpstox(SAME_DAY_AS_UPSTOX)
    client.app.state.upstox_transport = fake
    client.get("/", follow_redirects=False)
    assert fake.calls == []


def test_a_fetch_writes_no_credential_into_the_log(client, engine, caplog):
    _keep(engine, RIKK)
    client.app.state.upstox_transport = FakeUpstox(status=502)
    with caplog.at_level("DEBUG"):
        client.get("/", follow_redirects=False)
    for secret in (ACCESS_TOKEN, API_KEY, API_SECRET):
        assert secret not in caplog.text


def test_deleting_his_account_leaves_no_upstox_key_or_app(client, engine, tmp_path):
    from services.production.accounts.file_store import FileStore

    _keep(engine, RIKK)
    store = FileStore(root=tmp_path, key=_file_key())
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader).where(m.Trader.login_id == RIKK)).one()
        trader_id = trader.id
        deletion.delete_trader(sess, store, trader=trader)
        sess.commit()
        assert sess.scalars(select(m.BrokerApp)).all() == []
        assert sess.scalars(select(m.BrokerConnection)).all() == []
        assert deletion.nothing_remains(sess, store, trader_id) == []


def test_a_fetch_keeps_the_days_his_uploaded_report_gave(engine):
    """He uploaded Upstox's report for 2 Nov, then connected: a fetch of 3 Nov adds that day and
    keeps 2 Nov, read from the report."""
    rikk = worlds.client_of(worlds.TWO_TRADERS, engine)
    sent = upload(rikk, content=make_upstox_fixture.build(SAME_DAY_AS_REPORT), name="trade.xlsx")
    assert sent.status_code == 303
    _keep(engine, RIKK)
    later = [
        upstox_trade(6, "03-Nov-2026 09:30:00", "INFY-EQ", "NSE", "BUY", 1, 1601.0),
        upstox_trade(7, "03-Nov-2026 10:30:00", "INFY-EQ", "NSE", "SELL", 1, 1605.0),
    ]
    rikk.app.state.upstox_transport = FakeUpstox(later)
    rikk.get("/", follow_redirects=False)
    days = sorted({str(t[0]) for t in _trips(engine, RIKK)})
    assert days == ["2026-11-02", "2026-11-03"]


def test_a_record_from_another_brokers_file_is_never_shrunk_by_a_fetch(engine):
    """His record is a Zerodha Console file; an Upstox fetch could not carry it, so it stops
    before calling Upstox and the record stays as it was."""
    from tests.helpers.kite_fake import SAME_DAY_AS_CONSOLE

    rikk = worlds.client_of(worlds.TWO_TRADERS, engine)
    sent = upload(rikk, content=SAME_DAY_AS_CONSOLE.encode(), name="tradebook.csv")
    assert sent.status_code == 303
    before = _trips(engine, RIKK)
    _keep(engine, RIKK)
    fake = FakeUpstox(SAME_DAY_AS_UPSTOX)
    rikk.app.state.upstox_transport = fake
    home = rikk.get("/", follow_redirects=False)
    assert home.status_code in (200, 303)
    assert fake.calls == []
    assert _trips(engine, RIKK) == before
    assert _row(engine).last_fetched_at is None
