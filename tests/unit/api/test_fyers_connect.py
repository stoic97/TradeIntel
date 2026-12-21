"""TICKET-1342: the Fyers client, Fyers' fetched trades as a Trade Book, and the fetch on a visit.

Consent version 3.1 promises "Scope's connection to Fyers only ever asks for your trades". A
Fyers key could place an order, so the promise is this client: GET only, to the profile and the
day's trade book, plus the one POST that turns his sign-in into a day's key
(``/validate-authcode``). Anything else, an order above all, is refused before it is sent (gate 2's
GET-only client and order-rejection test). Fetched trades go through the same intake as the
Trade Book CSV, read by the verified Fyers reader, and the same day fetched and uploaded gives the
same record.

Every App ID, secret, token and client ID is made up. No live call is made; a fake transport
stands in for Fyers. The API shapes and the 6:30 AM expiry come from Fyers' API v3 documentation
(addresses in tests/helpers/fyers_fake.py and on the ticket's Round 1 comment), not from this code.
"""

from __future__ import annotations

import hashlib
import json
import logging
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import select

from services.production.accounts import broker_connection as bc
from services.production.accounts import deletion
from services.production.accounts import fyers_client as fc
from services.production.accounts import fyers_trades as ft
from services.production.api import fyers_fetch as ff
from services.production.ctr.intake import outcomes as oc
from services.production.db import models as m
from services.production.db.session import make_session
from tests.helpers import worlds
from tests.helpers.fyers_fake import (
    ACCESS_TOKEN,
    APP_ID,
    AUTH_CODE,
    BASE,
    CLIENT_ID,
    REFRESH_TOKEN,
    SAME_DAY_AS_FYERS,
    SAME_DAY_AS_TRADE_BOOK,
    SECRET_ID,
    TOKEN_EXPIRED,
    FakeFyers,
    a_token,
    fyers_trade,
)
from tests.helpers.upload import upload

IST = ZoneInfo("Asia/Kolkata")
RIKK = worlds.LOGIN_ID


# ---------- the client: GET to two read paths, one POST to the sign-in exchange, nothing else ----------


def test_every_request_is_a_read_or_the_sign_in_exchange():
    fake = FakeFyers(SAME_DAY_AS_FYERS)
    token = fc.FyersClient(APP_ID, transport=fake).exchange(AUTH_CODE, SECRET_ID)
    assert token == ACCESS_TOKEN
    reader = fc.FyersClient(APP_ID, token, transport=fake)
    assert reader.client_id() == CLIENT_ID
    assert len(reader.trades()) == len(SAME_DAY_AS_FYERS)
    sent = [(method, url.removeprefix(BASE)) for method, url, _, _ in fake.calls]
    assert sent == [("POST", "/validate-authcode"), ("GET", "/profile"), ("GET", "/tradebook")]


def test_the_exchange_sends_fyers_app_id_hash_and_never_the_secret_itself():
    fake = FakeFyers()
    fc.FyersClient(APP_ID, transport=fake).exchange(AUTH_CODE, SECRET_ID)
    ((_, url, headers, body),) = fake.calls
    sent = json.loads(body.decode())
    # Fyers' appIdHash, worked from its documentation: SHA-256 of "app_id:app_secret", in hex.
    expected = hashlib.sha256(f"{APP_ID}:{SECRET_ID}".encode()).hexdigest()
    assert sent == {"grant_type": "authorization_code", "appIdHash": expected, "code": AUTH_CODE}
    assert SECRET_ID not in body.decode() and SECRET_ID not in str(headers) and SECRET_ID not in url


def test_the_refresh_token_is_never_taken():
    """Fyers' docs give no life for it and no refresh call: he signs in each day (Round 1, 3)."""
    token = fc.FyersClient(APP_ID, transport=FakeFyers()).exchange(AUTH_CODE, SECRET_ID)
    assert token == ACCESS_TOKEN and REFRESH_TOKEN not in token


@pytest.mark.parametrize(
    "method,path",
    [
        # Fyers' order calls (the Order Placement template's), each refused before it is sent.
        ("POST", "/orders/sync"),
        ("POST", "/orders"),
        ("POST", "/multi-order/sync"),
        ("PATCH", "/orders/sync"),
        ("DELETE", "/orders/sync"),
        ("DELETE", "/positions"),
        ("POST", "/positions"),
        ("PUT", "/positions"),
        ("POST", "/gtt/orders/sync"),
        # Reads Scope does not need, and the allowed paths with another method.
        ("GET", "/orders"),
        ("GET", "/positions"),
        ("GET", "/holdings"),
        ("GET", "/funds"),
        ("GET", "/trade-history"),
        ("POST", "/tradebook"),
        ("GET", "/validate-authcode"),
        ("POST", "/profile"),
        ("GET", "/tradebook/../orders"),
    ],
)
def test_an_order_or_any_other_request_is_refused_before_anything_is_sent(method, path):
    fake = FakeFyers()
    client = fc.FyersClient(APP_ID, ACCESS_TOKEN, transport=fake)
    with pytest.raises(fc.NotAllowed):
        client._send(method, path)
    assert fake.calls == []


def test_the_module_spells_no_method_but_get_and_the_one_post():
    source = Path(fc.__file__).read_text(encoding="utf-8")
    for method in ('"PUT"', '"DELETE"', '"PATCH"', "'PUT'", "'DELETE'", "'PATCH'"):
        assert method not in source, method
    assert source.count('"POST"') == 1, "one POST, to the sign-in exchange"
    assert "/orders" not in source and "/positions" not in source and "/gtt" not in source
    assert "fyers_apiv3" not in source, "Fyers' own library can place orders; it is not used"


def test_the_trader_connection_shares_nothing_with_the_admins_market_data_login():
    for module in (fc, ft, ff):
        source = Path(module.__file__).read_text(encoding="utf-8")
        assert "services.production.market" not in source, module.__name__
        assert "FYERS_APP_ID" not in source and "FyersToken" not in source, module.__name__


def test_fyers_header_carries_the_app_id_and_token_and_the_url_carries_neither():
    fake = FakeFyers()
    fc.FyersClient(APP_ID, ACCESS_TOKEN, transport=fake).trades()
    ((_, url, headers, _),) = fake.calls
    assert headers["Authorization"] == f"{APP_ID}:{ACCESS_TOKEN}"
    assert ACCESS_TOKEN not in url and APP_ID not in url


@pytest.mark.parametrize("code", [-8, -15, -16, -17])
def test_an_expired_or_invalid_token_is_rejected_and_no_error_carries_a_credential(code):
    fake = FakeFyers(status=400, error={**TOKEN_EXPIRED, "code": code})
    with pytest.raises(fc.TokenRejected) as refused:
        fc.FyersClient(APP_ID, ACCESS_TOKEN, transport=fake).trades()
    for secret in (ACCESS_TOKEN, APP_ID):
        assert secret not in str(refused.value) and secret not in repr(refused.value)


def test_a_refused_sign_in_is_rejected_without_the_secret():
    fake = FakeFyers(exchange_status=400, exchange_error={"s": "error", "code": -413})
    with pytest.raises(fc.TokenRejected) as refused:
        fc.FyersClient(APP_ID, transport=fake).exchange(AUTH_CODE, SECRET_ID)
    assert SECRET_ID not in str(refused.value) and AUTH_CODE not in str(refused.value)


@pytest.mark.parametrize("status", [500, 502, 429])
def test_any_other_failure_is_fyers_being_unavailable(status):
    fake = FakeFyers(status=status, error={"s": "error", "code": -429})
    with pytest.raises(fc.FyersUnavailable):
        fc.FyersClient(APP_ID, ACCESS_TOKEN, transport=fake).trades()


def test_a_transport_that_breaks_is_fyers_being_unavailable():
    def broken(method, url, headers, body, timeout):
        raise OSError(f"refused {headers}")

    with pytest.raises(fc.FyersUnavailable) as failed:
        fc.FyersClient(APP_ID, ACCESS_TOKEN, transport=broken).trades()
    assert ACCESS_TOKEN not in str(failed.value)


def test_the_client_never_shows_its_app_id_or_token():
    client = fc.FyersClient(APP_ID, ACCESS_TOKEN, transport=FakeFyers())
    for shown in (repr(client), str(client)):
        assert APP_ID not in shown and ACCESS_TOKEN not in shown


def test_the_login_address_is_fyers_own_with_the_app_and_scopes_callback():
    url = fc.login_url(APP_ID, "https://scope.example/connect/fyers/callback", "madeupstate")
    assert url.startswith("https://api-t1.fyers.in/api/v3/generate-authcode?")
    assert "client_id=MADEUPAPP1-100" in url and "response_type=code" in url
    assert "state=madeupstate" in url
    assert "redirect_uri=https%3A%2F%2Fscope.example%2Fconnect%2Ffyers%2Fcallback" in url
    assert SECRET_ID not in url


@pytest.mark.parametrize(
    "now_ist,ends_ist",
    [
        # Fyers: "Access tokens expire daily at 6:30 AM". Worked by hand: the next 06:30 in India.
        ("2026-12-18 09:15", "2026-12-19 06:30"),
        ("2026-12-18 23:59", "2026-12-19 06:30"),
        ("2026-12-19 06:00", "2026-12-19 06:30"),
        ("2026-12-19 06:30", "2026-12-20 06:30"),
    ],
)
def test_a_days_key_ends_at_the_next_six_thirty_in_india(now_ist, ends_ist):
    now = datetime.fromisoformat(now_ist).replace(tzinfo=IST)
    expected = datetime.fromisoformat(ends_ist).replace(tzinfo=IST)
    assert fc.next_six_thirty(now.astimezone(UTC)) == expected
    assert fc.key_ends(a_token(), now.astimezone(UTC)) == expected


def test_a_token_that_says_it_ends_sooner_ends_then():
    """Worked by hand: signed in at 09:15 on 18 Dec; the token's own exp is 06:00 on 19 Dec,
    half an hour before the documented 06:30, so Scope stops using it at 06:00."""
    now = datetime(2026, 12, 18, 9, 15, tzinfo=IST)
    own = datetime(2026, 12, 19, 6, 0, tzinfo=IST)
    assert fc.key_ends(a_token(int(own.timestamp())), now) == own
    later = datetime(2026, 12, 19, 7, 0, tzinfo=IST)
    assert fc.key_ends(a_token(int(later.timestamp())), now) == datetime(
        2026, 12, 19, 6, 30, tzinfo=IST
    )


# ---------- Fyers' trades, read as the Trade Book is read ----------


def _fills(text: str):
    reader = oc.adapter_for("fyers_tradebook_v1")
    assert reader is not None and reader.read_map is not None, "Fyers is read from its map"
    lines = text.splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith("Name,"))
    result = reader.parse(lines[start:], trader_id="T", raw_hash="0" * 64)
    return sorted(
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
    ), result.rejected


def test_fetched_trades_read_as_the_same_fills_as_the_trade_book_file():
    from_fyers, rejected = _fills(ft.to_tradebook(SAME_DAY_AS_FYERS))
    from_file, file_rejected = _fills(SAME_DAY_AS_TRADE_BOOK)
    assert rejected == [] and file_rejected == []
    assert len(from_fyers) == 6
    assert from_fyers == from_file


def test_a_fetch_is_read_by_the_verified_fyers_reader():
    reader = oc.select_adapter(ft.to_tradebook(SAME_DAY_AS_FYERS))
    assert reader is not None and reader.adapter_id == "fyers_tradebook_v1"
    assert reader.read_map is not None


def test_the_trade_book_words_are_written_as_the_file_writes_them():
    (line,) = ft.to_tradebook(SAME_DAY_AS_FYERS[:1]).splitlines()[1:]
    # Typed by hand from the trade above, in the Trade Book's words and column order (the header
    # of data/fixtures/fyers_tradebook_sample.csv): no exchange prefix, its time, BUY, Intraday.
    assert line == (
        'NIFTY26N1724000CE,"11 Nov 2026, 09:25:10 AM",BUY,Intraday,130,105.5,13715.0,Derivatives,'
        "11000000000001,26110000000001"
    )


def test_fyers_two_documented_time_forms_both_read():
    """Fyers' table says DD-MM-YYYY hh:mm:ss; its sample says DD-Mon-YYYY. Both are read."""
    one = fyers_trade(1, "11-11-2026 09:25:10", "NSE:NIFTY26N1724000CE", 1, 65, "100", "6500")
    other = fyers_trade(2, "11-Nov-2026 09:25:10", "NSE:NIFTY26N1724000CE", 1, 65, "100", "6500")
    rows = ft.to_tradebook([one, other]).splitlines()[1:]
    assert [r.split('"')[1] for r in rows] == ["11 Nov 2026, 09:25:10 AM"] * 2


def test_the_same_trade_twice_is_one_row():
    twice = [*SAME_DAY_AS_FYERS, SAME_DAY_AS_FYERS[0]]
    lines = ft.to_tradebook(twice).strip().splitlines()
    assert lines[0] == ",".join(ft.HEADER)
    assert len(lines) == 1 + 6


def test_a_share_trade_is_kept_as_a_row_the_reader_refuses_by_name():
    """The verified reader keeps Derivatives and Commodity. A share bought on Fyers is written as
    the Trade Book writes it, and refused with the reader's own reason; nothing is dropped."""
    share = fyers_trade(9, "11-Nov-2026 10:00:00", "NSE:SBIN-EQ", 1, 10, "800", "8000", segment=10)
    text = ft.to_tradebook([share])
    assert text.splitlines()[1].startswith("SBIN,")
    fills, rejected = _fills(text)
    assert fills == [] and len(rejected) == 1
    assert "Capital Market" in rejected[0].reason


def test_the_record_keeps_earlier_days_and_takes_the_fetched_day_from_the_fetch():
    later = [
        fyers_trade(7, "12-Nov-2026 09:30:00", "NSE:NIFTY26N1724000CE", 1, 65, "101", "6565"),
        fyers_trade(8, "12-Nov-2026 10:30:00", "NSE:NIFTY26N1724000CE", -1, 65, "103", "6695"),
    ]
    text = ft.record_text(
        [SAME_DAY_AS_TRADE_BOOK], ft.to_tradebook(later), from_day=date(2026, 11, 12)
    )
    lines = text.strip().splitlines()
    assert lines[0] == ",".join(ft.HEADER)
    assert sorted(ft.fetched_days(text)) == [date(2026, 11, 11)] * 6 + [date(2026, 11, 12)] * 2
    fills, rejected = _fills(text)
    assert rejected == [] and len(fills) == 8


def test_a_day_fetched_again_replaces_that_day_rather_than_adding_to_it():
    text = ft.record_text(
        [SAME_DAY_AS_TRADE_BOOK], ft.to_tradebook(SAME_DAY_AS_FYERS), from_day=date(2026, 11, 11)
    )
    assert len(text.strip().splitlines()) == 1 + 6


def test_a_trade_book_under_the_other_header_is_carried_in_the_maps_columns():
    """The header public readers recorded (Symbol name, Symbol code, Date & time, OMS order ID)."""
    other = (
        "Symbol name,Symbol code,Date & time,Side,Product type,Qty,Traded price,Total value,"
        "Segment,Exchange order ID,OMS order ID\n"
        'NIFTY26N1724000CE,NSE:NIFTY26N1724000CE,"10 Nov 2026, 09:20:00 AM",BUY,Intraday,65,'
        '100,"6,500.00",Derivatives,1.1E+15,2.6E+13\n'
    )
    assert ft.carries(other)
    text = ft.record_text([other], ft.to_tradebook([]), from_day=date(2026, 11, 11))
    fills, rejected = _fills(text)
    assert rejected == [] and [f[3] for f in fills] == ["NIFTY"]


# ---------- through the intake: the same day fetched and uploaded, the same record ----------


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
        bc.store_app(sess, trader, "fyers", CLIENT_ID, APP_ID, SECRET_ID, _file_key())
        bc.store_key(
            sess,
            trader,
            "fyers",
            ACCESS_TOKEN,
            _file_key(),
            expires_at=expires_at or datetime.now(UTC) + timedelta(hours=10),
        )
        sess.commit()


def test_fetched_and_uploaded_trades_give_the_same_record(engine):
    """rikk uploads the Trade Book; "other", on the same site, connects and fetches the day."""
    rikk = worlds.client_of(worlds.TWO_TRADERS, engine)
    answer = upload(rikk, content=SAME_DAY_AS_TRADE_BOOK.encode(), name="tradebook.csv")
    assert answer.status_code == 303
    other = worlds.log_in(rikk.app, "other")
    _keep(engine, "other")
    rikk.app.state.fyers_transport = FakeFyers(SAME_DAY_AS_FYERS)
    other.get("/", follow_redirects=False)

    assert _trips(engine, "other") == _trips(engine, worlds.LOGIN_ID)
    assert _trips(engine, "other"), "the fetch made trips"


def _row(engine, login_id: str) -> m.BrokerConnection | None:
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader).where(m.Trader.login_id == login_id)).one()
        return sess.scalars(
            select(m.BrokerConnection).where(
                m.BrokerConnection.trader_id == trader.id,
                m.BrokerConnection.broker == "fyers",
            )
        ).first()


def _app(engine, login_id: str) -> m.BrokerApp | None:
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader).where(m.Trader.login_id == login_id)).one()
        return sess.scalars(
            select(m.BrokerApp).where(
                m.BrokerApp.trader_id == trader.id, m.BrokerApp.broker == "fyers"
            )
        ).first()


def _imported_name(engine, login_id: str) -> str | None:
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader).where(m.Trader.login_id == login_id)).one()
        latest = sess.scalars(
            select(m.Import).where(m.Import.trader_id == trader.id).order_by(m.Import.id.desc())
        ).first()
        return latest.adapter_id if latest is not None else None


# ---------- the visit ----------


def test_a_visit_fetches_the_days_trades_with_the_kept_key_and_app(client, engine):
    _keep(engine, RIKK)
    fake = FakeFyers(SAME_DAY_AS_FYERS)
    client.app.state.fyers_transport = fake
    client.get("/", follow_redirects=False)
    assert [(meth, url.removeprefix(BASE)) for meth, url, _, _ in fake.calls] == [
        ("GET", "/tradebook")
    ]
    assert _row(engine, RIKK).last_fetched_at is not None


def test_a_second_visit_soon_after_does_not_call_fyers_again(client, engine):
    _keep(engine, RIKK)
    fake = FakeFyers(SAME_DAY_AS_FYERS)
    client.app.state.fyers_transport = fake
    client.get("/", follow_redirects=False)
    sent = len(fake.calls)
    client.get("/", follow_redirects=False)
    assert len(fake.calls) == sent


def test_an_ended_key_asks_him_to_sign_in_again_and_keeps_the_app(client, engine):
    _keep(engine, RIKK)
    with make_session(engine) as sess:
        row = sess.get(m.BrokerConnection, _row(engine, RIKK).id)
        row.key_expires_at = datetime.now(UTC) - timedelta(minutes=1)
        sess.commit()
    fake = FakeFyers(SAME_DAY_AS_FYERS)
    client.app.state.fyers_transport = fake
    home = client.get("/", follow_redirects=False)
    assert home.status_code == 303 and home.headers["location"] == ff.RECONNECT
    assert fake.calls == [], "an ended key is never sent"
    assert _row(engine, RIKK) is None, "Scope's copy of the day's key is gone"
    assert _app(engine, RIKK) is not None, "the app's ID and secret stay"


def test_a_token_fyers_rejects_is_treated_as_ended(client, engine):
    _keep(engine, RIKK)
    client.app.state.fyers_transport = FakeFyers(status=401, error=TOKEN_EXPIRED)
    home = client.get("/", follow_redirects=False)
    assert home.status_code == 303 and home.headers["location"] == ff.RECONNECT
    assert _row(engine, RIKK) is None and _app(engine, RIKK) is not None


def test_a_failed_fetch_leaves_the_since_point_and_the_page_still_opens(client, engine):
    _keep(engine, RIKK)
    client.app.state.fyers_transport = FakeFyers(status=502, error={"s": "error", "code": -1})
    home = client.get("/", follow_redirects=False)
    assert home.status_code in (200, 303)
    assert home.headers.get("location") != ff.RECONNECT
    assert _row(engine, RIKK).last_fetched_at is None


def test_a_trader_without_a_kept_key_never_calls_fyers(client, engine):
    fake = FakeFyers(SAME_DAY_AS_FYERS)
    client.app.state.fyers_transport = fake
    client.get("/", follow_redirects=False)
    assert fake.calls == []


def test_no_credential_reaches_a_page_or_the_log(client, engine, caplog):
    _keep(engine, RIKK)
    client.app.state.fyers_transport = FakeFyers(SAME_DAY_AS_FYERS)
    with caplog.at_level(logging.DEBUG):
        page = client.get("/", follow_redirects=True)
        connect = client.get("/connect/fyers")
    for secret in (ACCESS_TOKEN, APP_ID, SECRET_ID, CLIENT_ID):
        assert secret not in page.text and secret not in connect.text, secret
        assert secret not in caplog.text, secret


# ---------- storage: the app is encrypted, and goes with disconnect and with his account ----------


def test_the_apps_id_and_secret_are_stored_encrypted(client, engine):
    _keep(engine, RIKK)
    app = _app(engine, RIKK)
    assert app is not None and app.client_id == CLIENT_ID
    assert APP_ID not in app.key_ciphertext and SECRET_ID not in app.secret_ciphertext
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader).where(m.Trader.login_id == RIKK)).one()
        kept = bc.app_for(sess, trader, "fyers", _file_key())
        assert kept is not None
        assert (kept.api_key, kept.api_secret, kept.client_id) == (APP_ID, SECRET_ID, CLIENT_ID)
        assert SECRET_ID not in repr(kept) and APP_ID not in repr(kept)
        key = bc.key_for_fetch(sess, trader, "fyers", _file_key())
        assert key == ACCESS_TOKEN
    row = _row(engine, RIKK)
    assert ACCESS_TOKEN not in row.token_ciphertext


def test_a_fyers_app_needs_a_grant_that_names_fyers(client, engine):
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader).where(m.Trader.login_id == RIKK)).one()
        trader.development_data = True
        with pytest.raises(bc.NoConsentInForce):
            bc.store_app(sess, trader, "fyers", CLIENT_ID, APP_ID, SECRET_ID, _file_key())
        _grant_on(sess, trader, "broker-3-draft")
        with pytest.raises(bc.NoConsentInForce):
            bc.store_app(sess, trader, "fyers", CLIENT_ID, APP_ID, SECRET_ID, _file_key())
        bc.grant(sess, trader)
        bc.store_app(sess, trader, "fyers", CLIENT_ID, APP_ID, SECRET_ID, _file_key())


def _grant_on(sess, trader: m.Trader, version: str) -> None:
    from services.shared.schemas import scope_v1 as s

    sess.add(
        m.ConsentEvent(
            trader_id=trader.id,
            purpose=s.ConsentPurpose.BROKER_PULL,
            scope="v1",
            terms_version=version,
            granted=True,
            at=datetime.now(UTC),
            method="web",
            wording_shown=f"[{version}] x",
        )
    )
    sess.flush()


def test_forgetting_fyers_leaves_another_brokers_connection(client, engine):
    _keep(engine, RIKK)
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader).where(m.Trader.login_id == RIKK)).one()
        bc.store_app(
            sess, trader, "zerodha", "ZZ0001", "madeupapikey01", "madeupsecret02", _file_key()
        )
        bc.forget_app(sess, trader, "fyers")
        sess.commit()
        assert bc.app_for(sess, trader, "zerodha", _file_key()) is not None
    assert _row(engine, RIKK) is None and _app(engine, RIKK) is None


def test_deleting_his_account_leaves_no_fyers_app_behind(client, engine, tmp_path):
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


# ---------- his uploaded Trade Book is carried; another broker's stops the fetch ----------

DHAN_CLEAN = Path("data/fixtures/duplicates/clean.csv")  # a made-up Dhan tradebook
DHAN_SHAPED = (
    "Date,Time,Name,Buy/Sell,Order,Exchange,Segment,Quantity/Lot,Trade Price,Trade Value,Status\n"
)


def test_a_trade_book_is_carried_and_another_brokers_file_is_not():
    assert ft.carries(SAME_DAY_AS_TRADE_BOOK)
    assert ft.carries(Path("data/fixtures/fyers_tradebook_sample.csv").read_text(encoding="utf-8"))
    assert ft.carries("")
    assert not ft.carries(DHAN_SHAPED)


def test_a_trader_who_uploaded_his_trade_book_still_fetches_and_keeps_its_days(engine):
    site = worlds.client_of(worlds.TWO_TRADERS, engine)
    other = worlds.log_in(site.app, "other")
    answer = upload(other, content=SAME_DAY_AS_TRADE_BOOK.encode(), name="tradebook.csv")
    assert answer.status_code == 303
    before = {str(t[0]) for t in _trips(engine, "other")}
    _keep(engine, "other")
    later = [
        fyers_trade(7, "12-Nov-2026 09:30:00", "NSE:NIFTY26N1724000CE", 1, 65, "101", "6565"),
        fyers_trade(8, "12-Nov-2026 10:30:00", "NSE:NIFTY26N1724000CE", -1, 65, "103", "6695"),
    ]
    fake = FakeFyers(later)
    site.app.state.fyers_transport = fake
    other.get("/", follow_redirects=False)

    assert [url.removeprefix(BASE) for _, url, _, _ in fake.calls] == ["/tradebook"]
    assert _row(engine, "other").last_fetched_at is not None
    assert _imported_name(engine, "other") == "fyers_tradebook_v1"
    after = {str(t[0]) for t in _trips(engine, "other")}
    assert before <= after, "the fetch dropped days his Trade Book gave"
    assert "2026-11-12" in after


def test_a_record_in_another_brokers_shape_stops_the_fetch_before_fyers_is_called(engine):
    site = worlds.client_of(worlds.TWO_TRADERS, engine)
    assert upload(site, DHAN_CLEAN).status_code == 303
    before = _trips(engine, worlds.LOGIN_ID)
    _keep(engine, worlds.LOGIN_ID)
    fake = FakeFyers(SAME_DAY_AS_FYERS)
    site.app.state.fyers_transport = fake
    site.get("/", follow_redirects=False)

    assert fake.calls == []
    assert _row(engine, worlds.LOGIN_ID).last_fetched_at is None
    assert _trips(engine, worlds.LOGIN_ID) == before
