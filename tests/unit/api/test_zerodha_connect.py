"""TICKET-1276: the Kite client, Zerodha's fetched trades as a record, and the fetch on a visit.

Consent version 3 promises "Scope's connection to Zerodha only ever asks for your trades". A Kite
key could place an order, so the promise is this client: GET only, to the profile and the day's
trades, plus the one POST that turns his sign-in into a day's key (``/session/token``). Anything
else is refused before it is sent. Gate 3: fetched trades go through the same intake as the
Console tradebook, and the same day fetched and uploaded gives the same record.

Every key, secret, token and client id is made up. No live call is made; a fake transport stands
in for Kite. The API shapes come from Kite Connect's documentation (https://kite.trade/docs/
connect/v3/orders/ and .../user/, read 18 Dec 2026), not from this code.
"""

from __future__ import annotations

import hashlib
import logging
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from urllib.parse import parse_qs
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import select

from services.production.accounts import broker_connection as bc
from services.production.accounts import deletion
from services.production.accounts import kite_client as kc
from services.production.accounts import zerodha_trades as zt
from services.production.api import zerodha_fetch as zf
from services.production.ctr.intake import outcomes as oc
from services.production.db import models as m
from services.production.db.session import make_session
from tests.helpers import worlds
from tests.helpers.kite_fake import (
    ACCESS_TOKEN,
    API_KEY,
    API_SECRET,
    CLIENT_ID,
    SAME_DAY_AS_CONSOLE,
    SAME_DAY_AS_KITE,
    TOKEN_EXPIRED,
    FakeKite,
    kite_trade,
)
from tests.helpers.upload import upload

IST = ZoneInfo("Asia/Kolkata")
RIKK = worlds.LOGIN_ID
BASE = "https://api.kite.trade"


# ---------- the client: GET to two read paths, one POST to the token exchange, nothing else ----------


def test_every_request_is_a_read_or_the_token_exchange():
    fake = FakeKite(SAME_DAY_AS_KITE)
    client = kc.KiteClient(API_KEY, transport=fake)
    session = client.exchange("madeuprequesttoken", API_SECRET)
    assert session["access_token"] == ACCESS_TOKEN
    reader = kc.KiteClient(API_KEY, ACCESS_TOKEN, transport=fake)
    reader.profile()
    reader.trades()
    sent = [(method, url.removeprefix(BASE)) for method, url, _, _ in fake.calls]
    assert sent == [("POST", "/session/token"), ("GET", "/user/profile"), ("GET", "/trades")]


def test_the_token_exchange_sends_kites_checksum_and_never_the_secret_itself():
    fake = FakeKite()
    kc.KiteClient(API_KEY, transport=fake).exchange("madeuprequesttoken", API_SECRET)
    ((_, _, headers, body),) = fake.calls
    sent = parse_qs(body.decode())
    # Kite's checksum, worked from its documentation: SHA-256 of api_key + request_token +
    # api_secret, written as hex.
    expected = hashlib.sha256(f"{API_KEY}madeuprequesttoken{API_SECRET}".encode()).hexdigest()
    assert sent == {
        "api_key": [API_KEY],
        "request_token": ["madeuprequesttoken"],
        "checksum": [expected],
    }
    assert API_SECRET not in body.decode() and API_SECRET not in str(headers)


@pytest.mark.parametrize(
    "method,path",
    [
        ("POST", "/orders/regular"),
        ("PUT", "/orders/regular/123"),
        ("DELETE", "/orders/regular/123"),
        ("GET", "/orders"),
        ("POST", "/gtt/triggers"),
        ("POST", "/mf/orders"),
        ("GET", "/portfolio/positions"),
        ("POST", "/trades"),
        ("GET", "/session/token"),
        ("GET", "/trades/../orders"),
    ],
)
def test_an_order_or_any_other_request_is_refused_before_anything_is_sent(method, path):
    fake = FakeKite()
    client = kc.KiteClient(API_KEY, ACCESS_TOKEN, transport=fake)
    with pytest.raises(kc.NotAllowed):
        client._send(method, path)
    assert fake.calls == []


def test_the_module_spells_no_method_but_get_and_the_one_post():
    source = Path(kc.__file__).read_text(encoding="utf-8")
    for method in ('"PUT"', '"DELETE"', '"PATCH"', "'PUT'", "'DELETE'", "'PATCH'"):
        assert method not in source, method
    assert source.count('"POST"') == 1, "one POST, to the token exchange"
    assert "/orders" not in source and "/gtt" not in source


def test_kites_headers_carry_the_key_and_token_and_the_url_carries_neither():
    fake = FakeKite()
    kc.KiteClient(API_KEY, ACCESS_TOKEN, transport=fake).profile()
    ((_, url, headers, _),) = fake.calls
    assert headers["X-Kite-Version"] == "3"
    assert headers["Authorization"] == f"token {API_KEY}:{ACCESS_TOKEN}"
    assert ACCESS_TOKEN not in url and API_KEY not in url


def test_an_expired_token_is_rejected_and_no_error_carries_a_credential():
    fake = FakeKite(status=403, error=TOKEN_EXPIRED)
    with pytest.raises(kc.TokenRejected) as refused:
        kc.KiteClient(API_KEY, ACCESS_TOKEN, transport=fake).trades()
    for secret in (ACCESS_TOKEN, API_KEY):
        assert secret not in str(refused.value) and secret not in repr(refused.value)


def test_a_failed_exchange_is_rejected_without_the_secret():
    fake = FakeKite(token_status=403)
    with pytest.raises(kc.TokenRejected) as refused:
        kc.KiteClient(API_KEY, transport=fake).exchange("madeuprequesttoken", API_SECRET)
    assert API_SECRET not in str(refused.value)


@pytest.mark.parametrize("status", [500, 502, 429])
def test_any_other_failure_is_kite_being_unavailable(status):
    fake = FakeKite(status=status, error={"status": "error", "error_type": "NetworkException"})
    with pytest.raises(kc.KiteUnavailable):
        kc.KiteClient(API_KEY, ACCESS_TOKEN, transport=fake).trades()


def test_a_transport_that_breaks_is_kite_being_unavailable():
    def broken(method, url, headers, body, timeout):
        raise OSError(f"refused {headers}")

    with pytest.raises(kc.KiteUnavailable) as failed:
        kc.KiteClient(API_KEY, ACCESS_TOKEN, transport=broken).trades()
    assert ACCESS_TOKEN not in str(failed.value)


def test_the_client_never_shows_its_key_or_token():
    client = kc.KiteClient(API_KEY, ACCESS_TOKEN, transport=FakeKite())
    for shown in (repr(client), str(client)):
        assert API_KEY not in shown and ACCESS_TOKEN not in shown


@pytest.mark.parametrize(
    "now_ist,ends_ist",
    [
        # Kite: "it'll expire at 6 AM on the next day". Worked by hand: the next 06:00 in India.
        ("2026-12-18 09:15", "2026-12-19 06:00"),
        ("2026-12-18 23:59", "2026-12-19 06:00"),
        ("2026-12-19 05:30", "2026-12-19 06:00"),
        ("2026-12-19 06:00", "2026-12-20 06:00"),
    ],
)
def test_a_days_key_ends_at_the_next_six_in_the_morning_in_india(now_ist, ends_ist):
    now = datetime.fromisoformat(now_ist).replace(tzinfo=IST)
    assert kc.next_six_am(now.astimezone(UTC)) == datetime.fromisoformat(ends_ist).replace(
        tzinfo=IST
    )


# ---------- gate 3: Kite's trades, read as the Console tradebook is read ----------


def _fills(text: str):
    reader = oc.adapter_for("zerodha_tradebook_v1")
    assert reader is not None and reader.read_map is not None, "Zerodha is read from its map"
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


def test_fetched_trades_read_as_the_same_fills_as_the_console_file():
    from_kite, rejected = _fills(zt.to_tradebook(SAME_DAY_AS_KITE))
    from_file, file_rejected = _fills(SAME_DAY_AS_CONSOLE)
    assert rejected == [] and file_rejected == []
    assert len(from_kite) == 5
    assert from_kite == from_file


def test_the_same_trade_twice_is_one_row():
    twice = [*SAME_DAY_AS_KITE, SAME_DAY_AS_KITE[0]]
    lines = zt.to_tradebook(twice).strip().splitlines()
    assert lines[0] == ",".join(zt.HEADER)
    assert len(lines) == 1 + 5


def test_a_commodity_trade_is_kept_as_a_row_the_reader_refuses_with_its_reason():
    """Kite's trade carries no expiry, and a commodity month has no weekday rule: nothing is
    guessed and nothing is dropped. His Console file reads it."""
    crude = kite_trade(9, "2026-11-16 19:05:00", "CRUDEOIL26DECFUT", "MCX", "BUY", 100, 5800.0)
    fills, rejected = _fills(zt.to_tradebook([crude]))
    assert fills == [] and len(rejected) == 1
    assert "expiry" in rejected[0].reason


def test_the_record_keeps_earlier_days_and_takes_the_fetched_day_from_the_fetch():
    earlier = SAME_DAY_AS_CONSOLE
    later = [
        kite_trade(6, "2026-11-03 09:30:00", "INFY", "NSE", "BUY", 1, 1601.0),
        kite_trade(7, "2026-11-03 10:30:00", "INFY", "NSE", "SELL", 1, 1605.0),
    ]
    text = zt.record_text([earlier], zt.to_tradebook(later), from_day=date(2026, 11, 3))
    lines = text.strip().splitlines()
    assert lines[0] == ",".join(zt.HEADER)
    days = sorted(line.split(",")[2] for line in lines[1:])
    assert days == ["2026-11-02"] * 5 + ["2026-11-03"] * 2


def test_a_day_fetched_again_replaces_that_day_rather_than_adding_to_it():
    text = zt.record_text(
        [SAME_DAY_AS_CONSOLE], zt.to_tradebook(SAME_DAY_AS_KITE), from_day=date(2026, 11, 2)
    )
    assert len(text.strip().splitlines()) == 1 + 5


def test_an_equity_only_download_is_carried_with_its_columns_in_place():
    equity = (
        "symbol,isin,trade_date,exchange,segment,series,trade_type,auction,quantity,price,"
        "trade_id,order_id,order_execution_time\n"
        "ITC,INE154A01025,2026-11-01,NSE,EQ,EQ,buy,false,10,410.00,1,11,2026-11-01T09:45:00\n"
    )
    text = zt.record_text([equity], zt.to_tradebook([]), from_day=date(2026, 11, 2))
    fills, rejected = _fills(text)
    assert rejected == [] and [f[3] for f in fills] == ["ITC"]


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
    """A development account that has agreed and connected: his app kept, and a day's key."""
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader).where(m.Trader.login_id == login_id)).one()
        trader.development_data = True
        bc.grant(sess, trader)
        bc.store_app(sess, trader, "zerodha", CLIENT_ID, API_KEY, API_SECRET, _file_key())
        bc.store_key(
            sess,
            trader,
            "zerodha",
            ACCESS_TOKEN,
            _file_key(),
            expires_at=expires_at or datetime.now(UTC) + timedelta(hours=10),
        )
        sess.commit()


def test_fetched_and_uploaded_trades_give_the_same_record(engine):
    """rikk uploads the Console file; "other", on the same site, connects and fetches the day."""
    rikk = worlds.client_of(worlds.TWO_TRADERS, engine)
    assert (
        upload(rikk, content=SAME_DAY_AS_CONSOLE.encode(), name="tradebook.csv").status_code == 303
    )
    other = worlds.log_in(rikk.app, "other")
    _keep(engine, "other")
    rikk.app.state.kite_transport = FakeKite(SAME_DAY_AS_KITE)
    other.get("/", follow_redirects=False)

    assert _trips(engine, "other") == _trips(engine, worlds.LOGIN_ID)


# ---------- the visit ----------


def _row(engine, login_id: str) -> m.BrokerConnection | None:
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader).where(m.Trader.login_id == login_id)).one()
        return sess.scalars(
            select(m.BrokerConnection).where(
                m.BrokerConnection.trader_id == trader.id,
                m.BrokerConnection.broker == "zerodha",
            )
        ).first()


def _app(engine, login_id: str) -> m.BrokerApp | None:
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader).where(m.Trader.login_id == login_id)).one()
        return sess.scalars(select(m.BrokerApp).where(m.BrokerApp.trader_id == trader.id)).first()


def test_a_visit_fetches_the_days_trades_with_the_kept_key_and_app(client, engine):
    _keep(engine, RIKK)
    fake = FakeKite(SAME_DAY_AS_KITE)
    client.app.state.kite_transport = fake
    client.get("/", follow_redirects=False)
    assert [url.removeprefix(BASE) for _, url, _, _ in fake.calls] == ["/trades"]
    assert _row(engine, RIKK).last_fetched_at is not None


def test_a_second_visit_soon_after_does_not_call_kite_again(client, engine):
    _keep(engine, RIKK)
    fake = FakeKite(SAME_DAY_AS_KITE)
    client.app.state.kite_transport = fake
    client.get("/", follow_redirects=False)
    sent = len(fake.calls)
    client.get("/", follow_redirects=False)
    assert len(fake.calls) == sent


def test_an_ended_key_asks_him_to_sign_in_again_and_keeps_the_app(client, engine):
    _keep(engine, RIKK, expires_at=datetime.now(UTC) + timedelta(seconds=1))
    with make_session(engine) as sess:
        row = sess.get(m.BrokerConnection, _row(engine, RIKK).id)
        row.key_expires_at = datetime.now(UTC) - timedelta(minutes=1)
        sess.commit()
    fake = FakeKite(SAME_DAY_AS_KITE)
    client.app.state.kite_transport = fake
    home = client.get("/", follow_redirects=False)
    assert home.status_code == 303 and home.headers["location"] == zf.RECONNECT
    assert fake.calls == []
    assert _row(engine, RIKK) is None, "Scope's copy of the day's key is gone"
    assert _app(engine, RIKK) is not None, "the app's key and secret stay"


def test_a_token_kite_rejects_is_treated_as_ended(client, engine):
    _keep(engine, RIKK)
    client.app.state.kite_transport = FakeKite(status=403, error=TOKEN_EXPIRED)
    home = client.get("/", follow_redirects=False)
    assert home.status_code == 303 and home.headers["location"] == zf.RECONNECT
    assert _row(engine, RIKK) is None and _app(engine, RIKK) is not None


def test_a_failed_fetch_leaves_the_since_point_and_the_page_still_opens(client, engine):
    _keep(engine, RIKK)
    client.app.state.kite_transport = FakeKite(status=502, error={"status": "error"})
    home = client.get("/", follow_redirects=False)
    assert home.status_code in (200, 303)
    assert home.headers.get("location") != zf.RECONNECT
    assert _row(engine, RIKK).last_fetched_at is None


def test_a_trader_without_a_kept_key_never_calls_kite(client, engine):
    fake = FakeKite(SAME_DAY_AS_KITE)
    client.app.state.kite_transport = fake
    client.get("/", follow_redirects=False)
    assert fake.calls == []


def test_no_credential_reaches_a_page_or_the_log(client, engine, caplog):
    _keep(engine, RIKK)
    client.app.state.kite_transport = FakeKite(SAME_DAY_AS_KITE)
    with caplog.at_level(logging.DEBUG):
        page = client.get("/", follow_redirects=True)
        connect = client.get("/connect/zerodha")
    for secret in (ACCESS_TOKEN, API_KEY, API_SECRET, CLIENT_ID):
        assert secret not in page.text and secret not in connect.text, secret
        assert secret not in caplog.text, secret


# ---------- storage: the app is encrypted, and goes with disconnect and with his account ----------


def test_the_apps_key_and_secret_are_stored_encrypted(client, engine):
    _keep(engine, RIKK)
    app = _app(engine, RIKK)
    assert app is not None and app.client_id == CLIENT_ID
    assert API_KEY not in app.key_ciphertext and API_SECRET not in app.secret_ciphertext
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader).where(m.Trader.login_id == RIKK)).one()
        kept = bc.app_for(sess, trader, "zerodha", _file_key())
        assert kept is not None
        assert (kept.api_key, kept.api_secret, kept.client_id) == (API_KEY, API_SECRET, CLIENT_ID)
        assert API_SECRET not in repr(kept) and API_KEY not in repr(kept)


def test_an_app_needs_a_grant_that_names_the_broker(client, engine):
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader).where(m.Trader.login_id == RIKK)).one()
        trader.development_data = True
        with pytest.raises(bc.NoConsentInForce):
            bc.store_app(sess, trader, "zerodha", CLIENT_ID, API_KEY, API_SECRET, _file_key())
        bc.grant(sess, trader)
        with pytest.raises(bc.NoConsentInForce):
            bc.store_app(sess, trader, "angelone", CLIENT_ID, API_KEY, API_SECRET, _file_key())


def test_disconnect_deletes_the_app_too(client, engine):
    _keep(engine, RIKK)
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader).where(m.Trader.login_id == RIKK)).one()
        bc.disconnect(sess, trader, "zerodha")
        sess.commit()
    assert _row(engine, RIKK) is None and _app(engine, RIKK) is None


def test_deleting_his_account_leaves_no_app_behind(client, engine, tmp_path):
    from services.production.accounts.file_store import FileStore

    _keep(engine, RIKK)
    store = FileStore(root=tmp_path, key=_file_key())
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader).where(m.Trader.login_id == RIKK)).one()
        trader_id = trader.id
        deletion.delete_trader(sess, store, trader=trader)
        sess.commit()
        assert sess.scalars(select(m.BrokerApp)).all() == []
        assert deletion.nothing_remains(sess, store, trader_id) == []


def test_nothing_remains_notices_an_app_left_behind(client, engine, tmp_path):
    from services.production.accounts.file_store import FileStore

    _keep(engine, RIKK)
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader).where(m.Trader.login_id == RIKK)).one()
        left = deletion.nothing_remains(sess, FileStore(root=tmp_path, key=_file_key()), trader.id)
        assert any("broker_app" in found for found in left)


# ---------- his uploaded Console file is carried; another broker's stops the fetch ----------

DHAN_CLEAN = Path("data/fixtures/duplicates/clean.csv")  # a made-up Dhan tradebook
DHAN_SHAPED = (
    "Date,Time,Name,Buy/Sell,Order,Exchange,Segment,Quantity/Lot,Trade Price,Trade Value,Status\n"
)


def test_a_console_tradebook_is_carried_and_another_brokers_file_is_not():
    assert zt.carries(SAME_DAY_AS_CONSOLE)
    assert zt.carries("")
    assert not zt.carries(DHAN_SHAPED)


def _days(engine, login_id: str) -> list[str]:
    return sorted({str(trip[0]) for trip in _trips(engine, login_id)})


def test_a_trader_who_uploaded_his_console_file_still_fetches_and_keeps_its_days(engine):
    """Found on the Groww build (#423): the fetch checked earlier files against Dhan's shape, so
    every Zerodha fetch for a trader who had uploaded his Console tradebook stopped."""
    site = worlds.client_of(worlds.TWO_TRADERS, engine)
    other = worlds.log_in(site.app, "other")
    assert (
        upload(other, content=SAME_DAY_AS_CONSOLE.encode(), name="tradebook.csv").status_code == 303
    )
    before = _days(engine, "other")
    _keep(engine, "other")
    later = [
        kite_trade(6, "2026-11-03 09:30:00", "INFY", "NSE", "BUY", 1, 1601.0),
        kite_trade(7, "2026-11-03 10:30:00", "INFY", "NSE", "SELL", 1, 1605.0),
    ]
    fake = FakeKite(later)
    site.app.state.kite_transport = fake
    other.get("/", follow_redirects=False)

    assert [url.removeprefix(BASE) for _, url, _, _ in fake.calls] == ["/trades"]
    assert _row(engine, "other").last_fetched_at is not None
    after = _days(engine, "other")
    assert set(before) <= set(after), "the fetch dropped days his Console file gave"
    assert "2026-11-03" in after


def test_a_record_in_another_brokers_shape_stops_the_fetch_before_kite_is_called(engine):
    """A Dhan record can't be one record with a Zerodha fetch: nothing is fetched or written,
    and his record stays as it was."""
    site = worlds.client_of(worlds.TWO_TRADERS, engine)
    assert upload(site, DHAN_CLEAN).status_code == 303
    before = _trips(engine, worlds.LOGIN_ID)
    _keep(engine, worlds.LOGIN_ID)
    fake = FakeKite(SAME_DAY_AS_KITE)
    site.app.state.kite_transport = fake
    site.get("/", follow_redirects=False)

    assert fake.calls == []
    assert _row(engine, worlds.LOGIN_ID).last_fetched_at is None
    assert _trips(engine, worlds.LOGIN_ID) == before
