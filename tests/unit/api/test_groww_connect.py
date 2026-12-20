"""TICKET-1278: connect Groww by a pasted token, and each visit fetches the day's orders.

The founder's ruling of 18 Dec (epic comment 18500) makes Groww a pasted-token connect, like
Dhan's: his Groww client code (UCC) and an access token from Groww's API keys page. Groww's API
gives the day's orders only (Get Order List: "the history of orders executed for the day"), so a
fetch reads today's orders and their trades, writes them in the shape of Groww's order-history
download, and sends that through the upload's own intake; his earlier trades come from that file,
as the tab says before he connects. Consent version 3's promise ("Scope's connection to Groww
only ever asks for your trades") rests on the client sending GET requests to three read paths and
nothing else, which is pinned here.

The words are typed below from the D9 request on the ticket (comment 18538, signed by rikk in
comment 18539), not read back from the code. Every token is made up; no live call is made, and a
fake transport stands in for Groww. The API shapes come from Groww's own documentation
(https://groww.in/trade-api/docs/curl, read 18 Dec 2026), not from this code.
"""

from __future__ import annotations

import dataclasses
import html as html_lib
import importlib
import importlib.util
import logging
import re
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import select, update

from scripts import make_groww_fixture
from services.production.accounts import broker_connection as bc
from services.production.accounts import consent as cs
from services.production.api import broker_chip, brokers
from services.production.ctr.adapters import groww_orders
from services.production.ctr.intake import pipeline as pl
from services.production.db import models as m
from services.production.db.session import make_session
from services.shared.schemas import scope_v1 as s
from tests.helpers import worlds
from tests.helpers.dhan_fake import CLEAN_AS_API, FakeDhan, made_up_token
from tests.helpers.form_token import token_for
from tests.helpers.groww_fake import RELIANCE_ORDERS, RELIANCE_TRADES, UCC, FakeGroww, api_order
from tests.helpers.upload import upload


class _Built:
    """A module this ticket adds, imported when a test first reaches for it: before it exists, the
    test fails on an assertion that names it, not on an import error for the whole file."""

    def __init__(self, path: str) -> None:
        self._path = path

    def __getattr__(self, name: str):
        assert importlib.util.find_spec(self._path) is not None, f"{self._path} is not built yet"
        return getattr(importlib.import_module(self._path), name)


gc = _Built("services.production.accounts.groww_client")
gf = _Built("services.production.accounts.groww_fetched")
gw = _Built("services.production.api.groww_fetch")
rg = _Built("services.production.api.routes_connect_groww")

IST = ZoneInfo("Asia/Kolkata")
RIKK = worlds.LOGIN_ID
TOKEN = "made-up-groww-token-for-tests-0123456789"
BASE = "https://api.groww.in"

# --- the words, typed from comment 18538 (D9-signed by rikk, comment 18539); step 3 and the
# wrong-code line amended in comment 18612, signed there -----------------------------------------
INTRO = (
    "Paste a Groww access token and your Groww client code. Scope reads your trades with it and "
    "nothing else."
)
PAID = (
    "Groww's trading API needs Groww's paid Trading API plan. Without it, Groww won't make a token."
)
FROM_TODAY = (
    "Connecting fills your record from today on. Groww's API gives the day's orders only, so your "
    "earlier trades come from your Groww order history file, on the Upload a file tab."
)
STEPS_TITLE = "Make a token on Groww · 3 steps, about two minutes"
STEPS = (
    "Open Groww's API keys page and log in. If Groww asks you to turn on the Trade API first, "
    "accept it and come back to API keys.",
    "Generate an access token and name it Scope. Copy the token.",
    "Paste the token here with your Groww client code (your UCC, under Profile, then Trading "
    "preferences), then tap Connect Groww.",
)
FOOTER = (
    "Scope only reads your trades. It never places, changes or cancels an order. Groww's token "
    "ends at 6am each day; then you paste a fresh one here."
)
AGAIN_HOW = "Make a new token on Groww and paste it here."
BAD_CLIENT = (
    "That isn't a Groww client code. It's your UCC under Profile, then Trading preferences, "
    "letters and digits only."
)
NO_TOKEN = "Paste your Groww access token."
OTHER_ACCOUNT = "That token belongs to a different Groww account from this client code."
REJECTED = "Groww did not accept that token. Make a new one on Groww and paste it here."
UNREACHABLE = "We couldn't reach Groww just now, so nothing was kept. Try again in a minute."
NOT_OPEN = "Connecting Groww isn't open yet. Upload your order history in the meantime."
DISCONNECTED = (
    "Disconnected. Scope deleted its copy of your Groww key and will fetch nothing more. "
    "Your record and reports stay as they are."
)
CARD_LINE = "Connect · paste a Groww token each day"
# Consent version 3's sentence for Groww (TICKET-1275, comment 18501, signed in 18502).
KEY_LIFE = (
    "Groww: your key lasts until 6am the next morning. "
    "When it ends, you make a new one on Groww and paste it here."
)
# The chip's word for an ended pasted token (TICKET-1279, comment 18511, signed in 18512).
PASTE_AGAIN = "Paste a new Groww token"


def _text(html: str) -> str:
    return re.sub(r"\s+", " ", html_lib.unescape(re.sub(r"<[^>]+>", " ", html))).strip()


# ---------- the client sends GET, to three read paths, and nothing else ----------


def test_every_request_is_a_get_to_a_read_path_with_groww_headers():
    fake = FakeGroww(RELIANCE_ORDERS, RELIANCE_TRADES)
    client = gc.GrowwClient(TOKEN, transport=fake)
    client.profile()
    client.day_orders()
    client.order_trades("G2", "CASH")
    assert fake.calls, "nothing was sent"
    for method, url, headers in fake.calls:
        assert method == "GET"
        assert url.startswith(BASE + "/v1/")
        path = url.removeprefix(BASE).split("?")[0]
        assert path in ("/v1/user/detail", "/v1/order/list") or path.startswith("/v1/order/trades/")
        assert headers["Authorization"] == f"Bearer {TOKEN}"
        assert headers["X-API-VERSION"] == "1.0"
        assert TOKEN not in url


@pytest.mark.parametrize(
    "path",
    [
        "/v1/order/create",
        "/v1/order/modify",
        "/v1/order/cancel",
        "/v1/order/detail/G1",
        "/v1/order/status/G1",
        "/v1/positions/user",
        "/v1/holdings/user",
        "/v1/order/trades/../create",
        "/v2/order/list",
    ],
)
def test_an_order_or_any_other_path_is_refused_before_anything_is_sent(path):
    fake = FakeGroww()
    client = gc.GrowwClient(TOKEN, transport=fake)
    with pytest.raises(gc.NotAllowed):
        client._get(path, {})
    assert fake.calls == []


def test_the_client_has_no_way_to_send_anything_but_get():
    """Read the module itself: no other HTTP method is spelled anywhere in it."""
    source = Path(gc.__file__).read_text(encoding="utf-8")
    for method in ('"POST"', '"PUT"', '"DELETE"', '"PATCH"', "'POST'", "'PUT'", "'DELETE'"):
        assert method not in source, method
    assert "data=" not in source
    assert "/order/create" not in source and "/order/cancel" not in source


@pytest.mark.parametrize("status", [401, 403])
def test_an_unauthorised_answer_means_the_token_is_no_good(status):
    with pytest.raises(gc.TokenRejected):
        gc.GrowwClient(TOKEN, transport=FakeGroww(status=status)).profile()


@pytest.mark.parametrize("status", [404, 429, 500, 503])
def test_any_other_failure_is_groww_being_unavailable(status):
    with pytest.raises(gc.GrowwUnavailable):
        gc.GrowwClient(TOKEN, transport=FakeGroww(status=status)).profile()


def test_a_transport_that_breaks_is_groww_being_unavailable_without_the_token():
    def broken(method, url, headers, timeout):
        raise OSError(f"connection reset while sending {headers['Authorization']}")

    with pytest.raises(gc.GrowwUnavailable) as failed:
        gc.GrowwClient(TOKEN, transport=broken).profile()
    assert TOKEN not in str(failed.value) and TOKEN not in repr(failed.value)


def test_the_client_never_shows_its_token():
    client = gc.GrowwClient(TOKEN, transport=FakeGroww())
    assert TOKEN not in repr(client) and TOKEN not in str(client)


def test_the_days_orders_are_read_for_both_segments_page_by_page():
    orders = [api_order(f"C{i}", "RELIANCE", "BUY", 1) for i in range(150)]
    orders += [api_order("F1", "NSE-NIFTY-18Nov25-26000-CE", "BUY", 65, segment="FNO")]
    fake = FakeGroww(orders)
    found = gc.GrowwClient(TOKEN, transport=fake).day_orders()
    assert len(found) == 151
    asked = [url for _, url, _ in fake.calls]
    assert any("segment=CASH" in u and "page=1" in u for u in asked)
    assert any("segment=FNO" in u for u in asked)


def test_a_token_ends_at_six_the_next_morning_ist():
    at = datetime(2026, 12, 18, 21, 0, tzinfo=IST)
    assert gc.expires_at(at) == datetime(2026, 12, 19, 6, 0, tzinfo=IST)
    early = datetime(2026, 12, 18, 5, 0, tzinfo=IST)
    assert gc.expires_at(early) == datetime(2026, 12, 18, 6, 0, tzinfo=IST)


# ---------- fetched orders read as the same fills as Groww's own download ----------


def _fills(text: str):
    adapter = pl.oc.select_adapter(text)
    assert adapter is not None, "no reader for this text"
    result = adapter.parse(text.splitlines(), trader_id="t", raw_hash="0" * 64)
    return sorted(
        (f.side, f.quantity, f.price, f.trade_value, f.ts, f.exchange, f.segment, f.symbol)
        for f in result.fills
    )


def test_fetched_orders_read_as_the_same_fills_as_the_downloaded_file():
    uploaded = pl.text_of(make_groww_fixture.build(make_groww_fixture.ORDERS[:2]))
    fetched = gf.to_orders_file(RELIANCE_ORDERS, RELIANCE_TRADES)
    assert fetched.splitlines()[0].split(",") == list(groww_orders.HEADER)
    assert _fills(fetched) == _fills(uploaded)
    assert len(_fills(fetched)) == 2


def test_an_order_not_executed_is_not_written():
    orders = [*RELIANCE_ORDERS, api_order("G3", "INFY", "BUY", 5, status="REJECTED")]
    text = gf.to_orders_file(orders, {**RELIANCE_TRADES, "G3": []})
    assert "INFY" not in text
    assert len(text.splitlines()) == 3


def test_the_same_order_on_two_pages_is_one_row():
    orders = [*RELIANCE_ORDERS, RELIANCE_ORDERS[0]]
    assert len(gf.to_orders_file(orders, RELIANCE_TRADES).splitlines()) == 3


def test_the_record_keeps_earlier_days_and_replaces_the_fetched_day():
    """The file has 2 Nov (RELIANCE) and 3 Nov (INFY); a fetch of 3 Nov brings RELIANCE again.
    3 Nov then comes from the fetch alone, and 2 Nov stays as the file has it."""
    uploaded = pl.text_of(make_groww_fixture.build(make_groww_fixture.ORDERS[:4]))
    on_the_third = {
        order_id: [
            {**t, "trade_date_time": t["trade_date_time"].replace("11-02", "11-03")} for t in trades
        ]
        for order_id, trades in RELIANCE_TRADES.items()
    }
    fetched = gf.to_orders_file(RELIANCE_ORDERS, on_the_third)
    assert gf.days_in(fetched) == [date(2026, 11, 3), date(2026, 11, 3)]
    record = gf.record_text([uploaded], fetched, from_day=date(2026, 11, 3))
    days = gf.days_in(record)
    assert days.count(date(2026, 11, 2)) == 2
    assert days.count(date(2026, 11, 3)) == 2
    assert "INFY" not in record
    assert record.splitlines()[0].split(",") == list(groww_orders.HEADER)


# ---------- a visit: the same record as an upload, and an ended token ----------


def _keep_key(engine, login_id: str, *, expires_at: datetime | None = None) -> None:
    import os

    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader).where(m.Trader.login_id == login_id)).one()
        bc.grant(sess, trader)
        bc.store_key(
            sess,
            trader,
            "groww",
            TOKEN,
            os.environ["SCOPE_FILE_KEY"],
            expires_at=expires_at or datetime.now(UTC) + timedelta(hours=5),
            account=UCC,
        )
        sess.commit()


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
            )
            for t in trips
        )


def _row(engine, login_id: str, broker: str = "groww") -> m.BrokerConnection | None:
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader).where(m.Trader.login_id == login_id)).one()
        return sess.scalars(
            select(m.BrokerConnection).where(
                m.BrokerConnection.trader_id == trader.id, m.BrokerConnection.broker == broker
            )
        ).first()


def test_fetched_and_uploaded_orders_give_the_same_record(engine):
    """rikk uploads Groww's file; "other", on the same site, connects Groww and fetches the same."""
    rikk = worlds.client_of(worlds.TWO_TRADERS, engine)
    workbook = make_groww_fixture.build(make_groww_fixture.ORDERS[:2])
    assert upload(rikk, content=workbook, name="orders.xlsx").status_code == 303
    other = worlds.log_in(rikk.app, "other")
    _keep_key(engine, "other")
    rikk.app.state.groww_transport = FakeGroww(RELIANCE_ORDERS, RELIANCE_TRADES)
    other.get("/", follow_redirects=False)
    assert _trips(engine, "other") == _trips(engine, worlds.LOGIN_ID)
    assert _row(engine, "other").last_fetched_at is not None


def test_a_fetch_carries_his_uploaded_groww_file_and_adds_the_fetched_day(client, engine):
    """He uploaded Groww's file (early November), then connects: a fetch of 20 Nov adds to it."""
    workbook = make_groww_fixture.build(make_groww_fixture.ORDERS[:4])
    assert upload(client, content=workbook, name="orders.xlsx").status_code == 303
    before = _trips(engine, RIKK)
    _keep_key(engine, RIKK)
    on_the_twentieth = {
        order_id: [
            {**t, "trade_date_time": t["trade_date_time"].replace("11-02", "11-20")} for t in trades
        ]
        for order_id, trades in RELIANCE_TRADES.items()
    }
    client.app.state.groww_transport = FakeGroww(RELIANCE_ORDERS, on_the_twentieth)
    client.get("/", follow_redirects=False)
    after = _trips(engine, RIKK)
    assert set(before) < set(after)
    assert {t[0] for t in after} == {t[0] for t in before} | {"2026-11-20"}


def test_a_record_in_another_brokers_shape_is_never_shrunk_by_a_groww_fetch(client, engine):
    """His record is a Dhan file: a Groww fetch can't be one record with it, so it stops before
    calling Groww, and his record stays exactly as it was."""
    assert upload(client, Path("data/fixtures/duplicates/clean.csv")).status_code == 303
    before = _trips(engine, RIKK)
    _keep_key(engine, RIKK)
    client.app.state.groww_transport = fake = FakeGroww(RELIANCE_ORDERS, RELIANCE_TRADES)
    assert client.get("/", follow_redirects=False).status_code in (200, 303)
    assert _trips(engine, RIKK) == before
    assert fake.calls == []
    assert _row(engine, RIKK).last_fetched_at is None


def test_an_ended_key_sends_him_to_paste_a_new_one_and_scopes_copy_is_gone(client, engine):
    _keep_key(engine, RIKK)
    with make_session(engine) as sess:
        row = sess.get(m.BrokerConnection, _row(engine, RIKK).id)
        row.key_expires_at = datetime.now(UTC) - timedelta(minutes=1)
        sess.commit()
    client.app.state.groww_transport = fake = FakeGroww(RELIANCE_ORDERS, RELIANCE_TRADES)
    home = client.get("/", follow_redirects=False)
    assert home.status_code == 303 and home.headers["location"] == gw.RECONNECT
    assert gw.RECONNECT == "/connect/groww?again=1"
    # Changed by hand on merging 1337: Scope's copy of the key is gone; a pasted-token broker's
    # row stays, keyless, to remember which account needs reconnecting.
    left = _row(engine, RIKK)
    assert left is None or left.token_ciphertext == ""
    assert fake.calls == []


def test_a_token_groww_rejects_is_treated_as_ended(client, engine):
    _keep_key(engine, RIKK)
    client.app.state.groww_transport = FakeGroww(status=401)
    home = client.get("/", follow_redirects=False)
    assert home.status_code == 303 and home.headers["location"] == gw.RECONNECT
    assert _row(engine, RIKK) is None


def test_a_trader_without_a_kept_key_never_calls_groww(client, engine):
    client.app.state.groww_transport = fake = FakeGroww(RELIANCE_ORDERS, RELIANCE_TRADES)
    client.get("/", follow_redirects=False)
    assert fake.calls == []


# ---------- the connect tab ----------


def _real(engine) -> None:
    with make_session(engine) as sess:
        sess.execute(
            update(m.Trader).where(m.Trader.login_id == RIKK).values(development_data=False)
        )
        sess.commit()


def _connect(him, client_code: str = UCC, token: str = TOKEN, agree: bool = True):
    data = {"csrf_token": token_for(him), "client_id": client_code, "token": token}
    if agree:
        data["agree"] = "yes"
    return him.post("/connect/groww", data=data, follow_redirects=False)


def test_the_tab_shows_the_paid_plan_the_day_only_line_the_steps_and_the_consent(client):
    page = client.get("/connect/groww")
    assert page.status_code == 200
    text = _text(page.text)
    for words in (INTRO, PAID, FROM_TODAY, STEPS_TITLE, *STEPS, FOOTER, KEY_LIFE):
        assert words in text, words
    assert 'name="client_id"' in page.text and 'name="token"' in page.text
    assert 'type="password"' in page.text
    assert 'href="https://groww.in/trade-api/api-keys"' in page.text
    assert 'rel="noopener noreferrer"' in page.text
    assert "Groww client code" in text and "Connect Groww" in text


def test_a_connect_keeps_the_key_until_six_and_records_the_grant(client, engine):
    client.app.state.groww_transport = FakeGroww(RELIANCE_ORDERS, RELIANCE_TRADES)
    answer = _connect(client)
    assert answer.status_code == 303
    assert answer.headers["location"] == "/?connected=groww"
    row = _row(engine, RIKK)
    assert row is not None and row.account == UCC
    ends = row.key_expires_at.replace(tzinfo=UTC).astimezone(IST)
    assert (ends.hour, ends.minute) == (6, 0)
    assert timedelta(0) < ends - datetime.now(IST) <= timedelta(hours=24)
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader).where(m.Trader.login_id == RIKK)).one()
        grants = sess.scalars(
            select(m.ConsentEvent).where(
                m.ConsentEvent.trader_id == trader.id,
                m.ConsentEvent.purpose == s.ConsentPurpose.BROKER_PULL,
            )
        ).all()
    assert [g.granted for g in grants] == [True]


@pytest.mark.parametrize(
    ("fake", "code", "token", "sentence", "status"),
    [
        (FakeGroww(ucc="111111"), UCC, TOKEN, OTHER_ACCOUNT, 400),
        (FakeGroww(status=401), UCC, TOKEN, REJECTED, 400),
        (FakeGroww(status=500), UCC, TOKEN, UNREACHABLE, 503),
        (FakeGroww(), "not a code!", TOKEN, BAD_CLIENT, 400),
        (FakeGroww(), UCC, "", NO_TOKEN, 400),
    ],
)
def test_a_connect_that_cannot_be_trusted_keeps_nothing_and_says_why(
    client, engine, fake, code, token, sentence, status
):
    client.app.state.groww_transport = fake
    answer = _connect(client, client_code=code, token=token)
    assert answer.status_code == status
    assert sentence in _text(answer.text)
    assert _row(engine, RIKK) is None


def test_a_real_account_cannot_connect_while_the_consent_is_a_draft(client, engine, monkeypatch):
    # Changed by hand on merging 1334: consent version 3 is reviewed, so the refusal needs a draft.
    monkeypatch.setattr(cs, "BROKER_PULL", dataclasses.replace(cs.BROKER_PULL, reviewed=False))
    _real(engine)
    client.app.state.groww_transport = fake = FakeGroww(RELIANCE_ORDERS, RELIANCE_TRADES)
    page = client.get("/connect/groww")
    assert NOT_OPEN in _text(page.text)
    answer = _connect(client)
    assert answer.status_code == 403
    assert _row(engine, RIKK) is None
    assert fake.calls == []


def test_connect_again_says_how(client, engine):
    page = client.get("/connect/groww?again=1")
    text = _text(page.text)
    assert "Connect Groww again" in text and AGAIN_HOW in text


def test_disconnect_removes_groww_only_and_says_so(client, engine):
    client.app.state.groww_transport = FakeGroww(RELIANCE_ORDERS, RELIANCE_TRADES)
    client.app.state.dhan_transport = FakeDhan(CLEAN_AS_API)
    import os

    _connect(client)
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader).where(m.Trader.login_id == RIKK)).one()
        bc.store_key(
            sess,
            trader,
            "dhan",
            made_up_token(),
            os.environ["SCOPE_FILE_KEY"],
            expires_at=datetime.now(UTC) + timedelta(hours=5),
            account="1000000001",
        )
        sess.commit()
    ask = client.get("/connect/groww/disconnect")
    assert "Disconnect Groww? Your trades stay. Scope stops fetching." in _text(ask.text)
    answer = client.post("/connect/groww/disconnect", data={"csrf_token": token_for(client)})
    assert answer.status_code == 200
    assert DISCONNECTED in _text(answer.text)
    assert _row(engine, RIKK) is None
    assert _row(engine, RIKK, "dhan") is not None


def test_fetch_now_runs_the_groww_fetch(client, engine):
    _keep_key(engine, RIKK)
    client.app.state.groww_transport = fake = FakeGroww(RELIANCE_ORDERS, RELIANCE_TRADES)
    answer = client.post(
        "/connect/groww/fetch",
        data={"csrf_token": token_for(client), "back": "/"},
        follow_redirects=False,
    )
    assert answer.status_code == 303
    assert "broker=groww" in answer.headers["location"]
    assert fake.calls


# ---------- the chip and the registry ----------


def test_the_chip_knows_grows_page_and_says_paste_a_new_token_when_it_ends():
    assert broker_chip.WHERE["groww"] == "/connect/groww"
    assert "groww" in broker_chip.PASTED_TOKEN
    assert broker_chip.PASTE_AGAIN.format(broker="Groww") == PASTE_AGAIN


def test_the_registry_has_growws_connect_line():
    assert brokers.BY_KEY["groww"].connect_line == CARD_LINE


def test_the_page_words_are_the_signed_ones():
    assert rg.INTRO == INTRO
    assert rg.PAID == PAID
    assert rg.FROM_TODAY == FROM_TODAY
    assert rg.STEPS == STEPS
    assert rg.FOOTER == FOOTER
    assert rg.AGAIN_HOW == AGAIN_HOW
    assert (rg.BAD_CLIENT_ID, rg.NO_TOKEN, rg.OTHER_ACCOUNT) == (
        BAD_CLIENT,
        NO_TOKEN,
        OTHER_ACCOUNT,
    )
    assert (rg.REJECTED, rg.UNREACHABLE, rg.NOT_OPEN, rg.DISCONNECTED) == (
        REJECTED,
        UNREACHABLE,
        NOT_OPEN,
        DISCONNECTED,
    )


# ---------- negative space ----------


def test_the_token_and_full_client_code_are_never_on_a_page_or_in_the_log(client, engine, caplog):
    client.app.state.groww_transport = FakeGroww(RELIANCE_ORDERS, RELIANCE_TRADES)
    with caplog.at_level(logging.DEBUG):
        refused = _connect(client, client_code="111111")
        kept = _connect(client)
        pages = [
            refused.text,
            client.get("/connect/groww").text,
            client.get("/", follow_redirects=True).text,
            client.get("/mirror").text,
        ]
    assert kept.status_code == 303
    for text in [*pages, caplog.text]:
        assert TOKEN not in text
    assert UCC not in client.get("/", follow_redirects=True).text


def test_another_traders_groww_connection_is_not_his(engine):
    rikk = worlds.client_of(worlds.TWO_TRADERS, engine)
    _keep_key(engine, "other")
    rikk.app.state.groww_transport = fake = FakeGroww(RELIANCE_ORDERS, RELIANCE_TRADES)
    page = rikk.get("/connect/groww")
    assert "Connected to Groww" not in _text(page.text)
    rikk.get("/", follow_redirects=False)
    assert fake.calls == []


def test_signed_out_goes_to_sign_in(client):
    client.cookies.clear()
    assert client.get("/connect/groww", follow_redirects=False).headers["location"] == "/login"
