"""TICKET-1342: the Fyers connect tab, the sign-in round trip, signing in again, and Disconnect.

Gate 2's route lines: the callback's state check (an HMAC only his session can make), the app's
ID and secret kept encrypted in ``broker_app``, the day's key kept with its expiry, and the account
Fyers says he signed in with (``fy_id``) must be the client ID he typed, or nothing is kept.
Disconnect is Fyers alone (``forget_app``): another broker's connection and his agreement stay.
Consent version 3.1 names Fyers, the way version 3 names its brokers, and a grant on it is what
lets a Fyers key be kept.

The page words are typed below from the D9 request on this ticket, not read back from the route
module. Every App ID, secret, token and client ID is made up; a fake transport stands in for
Fyers, and no test signs in to Fyers.
"""

from __future__ import annotations

import dataclasses
import html as html_lib
import logging
import re
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlparse
from zoneinfo import ZoneInfo

from sqlalchemy import select, update

from services.production.accounts import broker_connection as bc
from services.production.accounts import consent as cs
from services.production.api import broker_chip, brokers, connect_guides
from services.production.api import fyers_fetch as ff
from services.production.api import routes_connect_fyers as rf
from services.production.db import models as m
from services.production.db.session import make_session
from services.shared.schemas import scope_v1 as s
from tests.helpers import worlds
from tests.helpers.connect_frame import through_authorize
from tests.helpers.form_token import token_for
from tests.helpers.fyers_fake import (
    ACCESS_TOKEN,
    APP_ID,
    AUTH_CODE,
    CLIENT_ID,
    SAME_DAY_AS_FYERS,
    SECRET_ID,
    FakeFyers,
    a_token,
    state_of,
)

RIKK = worlds.LOGIN_ID
FYERS_LOGIN = "https://api-t1.fyers.in/api/v3/generate-authcode"
IST = ZoneInfo("Asia/Kolkata")
TABS = 'aria-label="How to add your trades"'


def _text(html: str) -> str:
    return re.sub(r"\s+", " ", html_lib.unescape(re.sub(r"<[^>]+>", " ", html))).strip()


def _real(engine) -> None:
    with make_session(engine) as sess:
        sess.execute(
            update(m.Trader).where(m.Trader.login_id == RIKK).values(development_data=False)
        )
        sess.commit()


def _start(him, *, client_id=CLIENT_ID, app_id=APP_ID, secret_id=SECRET_ID, agree=True):
    data = {
        "csrf_token": token_for(him),
        "client_id": client_id,
        "app_id": app_id,
        "secret_id": secret_id,
    }
    if agree:
        data["agree"] = "yes"
    # Changed by hand for 1351: the press goes to step 2's Authorize card, which sends him on to
    # the broker's sign-in page; the helper reads that page off the card.
    return through_authorize(him, him.post("/connect/fyers", data=data, follow_redirects=False))


def _back(him, location: str, *, auth_code=AUTH_CODE, s="ok", state=None):
    params = {
        "s": s,
        "code": "200",
        "auth_code": auth_code,
        "state": state if state is not None else state_of(location),
    }
    return him.get("/connect/fyers/callback", params=params, follow_redirects=False)


def _connect(him, fake=None):
    him.app.state.fyers_transport = fake or FakeFyers(SAME_DAY_AS_FYERS)
    started = _start(him)
    assert started.status_code == 303, started.text[:300]
    return _back(him, started.headers["location"])


def _row(engine, login_id: str = RIKK, broker: str = "fyers") -> m.BrokerConnection | None:
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader).where(m.Trader.login_id == login_id)).one()
        return sess.scalars(
            select(m.BrokerConnection).where(
                m.BrokerConnection.trader_id == trader.id,
                m.BrokerConnection.broker == broker,
            )
        ).first()


def _app(engine, login_id: str = RIKK, broker: str = "fyers") -> m.BrokerApp | None:
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader).where(m.Trader.login_id == login_id)).one()
        return sess.scalars(
            select(m.BrokerApp).where(
                m.BrokerApp.trader_id == trader.id, m.BrokerApp.broker == broker
            )
        ).first()


def _grants(engine, login_id: str = RIKK) -> list[tuple[bool, str]]:
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader).where(m.Trader.login_id == login_id)).one()
        rows = sess.scalars(
            select(m.ConsentEvent)
            .where(
                m.ConsentEvent.trader_id == trader.id,
                m.ConsentEvent.purpose == s.ConsentPurpose.BROKER_PULL,
            )
            .order_by(m.ConsentEvent.id)
        ).all()
        return [(r.granted, r.terms_version) for r in rows]


# ---------- the tab ----------


def test_the_tab_shows_the_redirect_box_three_fields_the_steps_and_the_consent(client):
    page = client.get("/connect/fyers")
    assert page.status_code == 200
    text = _text(page.text)
    # Changed by hand for 1351: the tab is the one Connect frame, from Fyers' registry entry
    # (its steps are the signed ones below, set out as titled steps), and there is no tick.
    assert "Connect Fyers" in text and "How to connect Fyers" in text
    redirect = re.search(r'<div class="connect-frame__redirect">(.*?)</div>', page.text, re.S)
    assert redirect and "http://testserver/connect/fyers/callback" in redirect.group(1)
    for name in ("app_id", "secret_id", "client_id"):
        assert f'name="{name}"' in page.text, name
    assert re.search(
        r'type="password"[^>]*name="secret_id"|name="secret_id"[^>]*type="password"', page.text
    )
    assert 'href="https://fyers.in/web/api-dashboard/user-apps"' in page.text
    assert "Open Fyers API dashboard" in text
    fyers_terms = next(b for b in cs.BROKER_PULL.brokers if b.key == "fyers")
    assert cs.BROKER_PULL.what_we_fetch in text and fyers_terms.key_life in text
    assert 'name="agree"' not in page.text


def test_the_tab_says_before_he_connects_that_his_trade_book_fills_the_past(client):
    page = html_lib.unescape(client.get("/connect/fyers").text)
    assert page.index(rf.TODAY_ONLY) < page.index('action="/connect/fyers"')


def test_the_steps_carry_the_app_name_description_and_redirect_url(client):
    """D9's boxed values (the epic's 19 Dec ruling: app name "PlusEV Scope", description "Trade
    review with PlusEV Scope"), and the redirect URL is this server's /connect/fyers/callback.

    Changed by hand for 1351: the values are boxed in the frame's steps, each with Copy."""
    page = client.get("/connect/fyers").text
    copies = set(re.findall(r'data-copy="([^"]*)"', page))
    assert {"PlusEV Scope", "Trade review with PlusEV Scope"} <= copies
    assert "http://testserver/connect/fyers/callback" in copies
    assert rf.CALLBACK == "/connect/fyers/callback"


# ---------- start: Continue to Fyers ----------


def test_continue_grants_keeps_the_app_encrypted_and_sends_him_to_fyers_login(client, engine):
    started = _start(client)
    assert started.status_code == 303
    location = started.headers["location"]
    assert location.startswith(FYERS_LOGIN + "?")
    query = parse_qs(urlparse(location).query)
    assert query["client_id"] == [APP_ID] and query["response_type"] == ["code"]
    assert query["redirect_uri"] == ["http://testserver/connect/fyers/callback"]
    assert SECRET_ID not in location
    app = _app(engine)
    assert app is not None and app.client_id == CLIENT_ID
    assert APP_ID not in app.key_ciphertext and SECRET_ID not in app.secret_ciphertext
    assert _grants(engine) == [(True, cs.BROKER_PULL.version)]
    assert _row(engine) is None, "no day's key until he signs in"


# Changed by hand for 1351: there is no tick; pressing Continue is his agreement
# (test_brokers_on_frame.py), and the client-ID check is the registry's, in these same words.


def test_a_client_id_that_is_not_one_is_refused(client, engine):
    answer = _start(client, client_id="not an id!")
    assert answer.status_code == 400 and SIGNED["BAD_CLIENT_ID"] in _text(answer.text)
    assert _app(engine) is None and _grants(engine) == []


def test_a_missing_or_misshapen_app_id_or_secret_is_refused(client, engine):
    for app_id, secret_id in ((APP_ID, ""), ("", SECRET_ID), ("no hyphen", SECRET_ID)):
        answer = _start(client, app_id=app_id, secret_id=secret_id)
        assert answer.status_code == 400 and rf.NO_KEYS in _text(answer.text)
    assert _app(engine) is None


def test_a_real_account_connects_under_the_reviewed_version(client, engine):
    """Version 3.1 is reviewed (the 20 Dec switch-on ruling), so a real account connects."""
    _real(engine)
    assert _connect(client).headers["location"] == "/connect/fyers/sync"
    assert _grants(engine) == [(True, cs.BROKER_PULL.version)]
    assert _row(engine) is not None


def test_a_real_account_cannot_connect_while_the_consent_is_a_draft(client, engine, monkeypatch):
    monkeypatch.setattr(cs, "BROKER_PULL", dataclasses.replace(cs.BROKER_PULL, reviewed=False))
    _real(engine)
    client.app.state.fyers_transport = fake = FakeFyers()
    page = client.get("/connect/fyers")
    assert rf.NOT_OPEN in _text(page.text)
    assert 'action="/connect/fyers"' not in page.text
    answer = _start(client)
    assert answer.status_code == 403 and rf.NOT_OPEN in _text(answer.text)
    assert _app(engine) is None and _grants(engine) == [] and fake.calls == []


# ---------- the callback: the state check, the account check, the day's key and its expiry ----------


def test_the_round_trip_keeps_the_days_key_with_its_expiry_and_lands_home(client, engine):
    before = datetime.now(UTC)
    back = _connect(client)
    # Changed by hand for 1351: the kept key goes on to step 3's Syncing page.
    assert back.status_code == 303 and back.headers["location"] == "/connect/fyers/sync"
    row = _row(engine)
    assert row is not None and ACCESS_TOKEN not in row.token_ciphertext
    # Worked by hand: the next 06:30 in India after the sign-in (the made-up token has no exp).
    local = before.astimezone(IST)
    six_thirty = local.replace(hour=6, minute=30, second=0, microsecond=0)
    expected = six_thirty if local < six_thirty else six_thirty + timedelta(days=1)
    assert row.key_expires_at == expected
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader).where(m.Trader.login_id == RIKK)).one()
        assert bc.key_for_fetch(sess, trader, "fyers", _file_key()) == ACCESS_TOKEN


def test_a_token_with_an_earlier_end_is_kept_until_then(client, engine):
    soon = datetime.now(UTC).replace(microsecond=0) + timedelta(minutes=30)
    _connect(client, FakeFyers(SAME_DAY_AS_FYERS, token=a_token(int(soon.timestamp()))))
    assert _row(engine).key_expires_at == soon


def test_the_callback_exchanges_then_reads_the_profile_and_nothing_else(client, engine):
    fake = FakeFyers(SAME_DAY_AS_FYERS)
    _connect(client, fake)
    sent = [(method, urlparse(url).path) for method, url, _, _ in fake.calls]
    assert sent == [("POST", "/api/v3/validate-authcode"), ("GET", "/api/v3/profile")]


def test_a_state_his_session_did_not_make_is_refused_and_fyers_is_not_called(client, engine):
    client.app.state.fyers_transport = fake = FakeFyers()
    started = _start(client)
    answer = _back(client, started.headers["location"], state="0" * 32)
    assert answer.status_code == 400 and "This sign-in was lost" in _text(answer.text)
    assert fake.calls == [] and _row(engine) is None


def test_another_sessions_state_is_refused(engine):
    site = worlds.client_of(worlds.TWO_TRADERS, engine)
    other = worlds.log_in(site.app, "other")
    site.app.state.fyers_transport = fake = FakeFyers()
    with make_session(engine) as sess:
        for login in (RIKK, "other"):
            sess.execute(
                update(m.Trader).where(m.Trader.login_id == login).values(development_data=True)
            )
        sess.commit()
    started = _start(site)
    _start(other)
    answer = _back(other, started.headers["location"])
    assert answer.status_code == 400 and "This sign-in was lost" in _text(answer.text)
    assert fake.calls == []


def test_a_sign_in_fyers_did_not_finish_keeps_nothing(client, engine):
    client.app.state.fyers_transport = fake = FakeFyers()
    started = _start(client)
    answer = _back(client, started.headers["location"], s="error")
    # Changed by hand for 1351: step 3's card for a broker that said no (connect_sync).
    assert answer.status_code == 400 and "Fyers said no" in _text(answer.text)
    answer = _back(client, started.headers["location"], auth_code="")
    assert answer.status_code == 400 and rf.NOT_FINISHED in _text(answer.text)
    assert fake.calls == [] and _row(engine) is None


def test_the_callback_opened_by_hand_goes_to_the_tab(client):
    answer = client.get("/connect/fyers/callback", follow_redirects=False)
    assert answer.status_code == 303 and answer.headers["location"] == "/connect/fyers"


def test_another_account_is_refused_and_nothing_is_kept(client, engine):
    answer = _connect(client, FakeFyers(fy_id="YY12345"))
    assert answer.status_code == 400
    assert rf.OTHER_ACCOUNT.format(signed="2345", typed="0001") in _text(answer.text)
    assert _row(engine) is None and _app(engine) is None


def test_a_refused_sign_in_says_check_the_app_id_and_secret(client, engine):
    fake = FakeFyers(exchange_status=400, exchange_error={"s": "error", "code": -413})
    answer = _connect(client, fake)
    assert answer.status_code == 400 and rf.REJECTED in _text(answer.text)
    assert _row(engine) is None and _app(engine) is not None


def test_fyers_unreachable_keeps_nothing(client, engine):
    def broken(method, url, headers, body, timeout):
        raise OSError("down")

    client.app.state.fyers_transport = broken
    started = _start(client)
    answer = _back(client, started.headers["location"])
    assert answer.status_code == 503 and rf.UNREACHABLE in _text(answer.text)
    assert _row(engine) is None


def test_no_secret_reaches_a_page_or_the_log_on_any_answer(client, engine, caplog):
    with caplog.at_level(logging.DEBUG):
        # Changed by hand for 1351: the wrong account first, since a second Continue for the
        # account already connected is refused as already connected.
        pages = [_connect(client, FakeFyers(fy_id="YY12345")).text]
        pages += [_connect(client).text, client.get("/connect/fyers").text]
    for secret in (APP_ID, SECRET_ID, ACCESS_TOKEN, AUTH_CODE, CLIENT_ID):
        for text in pages:
            assert secret not in text, secret
        # Scope's own log only: the test client's httpx line prints the URL it was asked to get.
        ours = "\n".join(r.getMessage() for r in caplog.records if not r.name.startswith("httpx"))
        assert secret not in ours, secret


# ---------- connected, signing in again, and Disconnect (Fyers alone) ----------


def test_connected_the_tab_shows_the_account_by_its_last_four_and_disconnect(client, engine):
    _connect(client)
    page = client.get("/connect/fyers")
    text = _text(page.text)
    assert "Connected to Fyers" in text and rf.CONNECTED_LINE in text
    assert "ending 0001" in text and CLIENT_ID not in text
    assert 'action="/connect/fyers/disconnect"' in page.text


def test_an_ended_key_lands_on_sign_in_again_with_one_button_and_keeps_the_app(client, engine):
    _connect(client)
    with make_session(engine) as sess:
        row = sess.get(m.BrokerConnection, _row(engine).id)
        row.key_expires_at = datetime.now(UTC) - timedelta(minutes=1)
        sess.commit()
    home = client.get("/", follow_redirects=False)
    assert home.headers["location"] == ff.RECONNECT
    page = client.get(ff.RECONNECT)
    text = _text(page.text)
    assert "Sign in on Fyers again" in text and rf.AGAIN in text
    assert 'action="/connect/fyers/sign-in"' in page.text and 'name="secret_id"' not in page.text
    again = client.post(
        "/connect/fyers/sign-in", data={"csrf_token": token_for(client)}, follow_redirects=False
    )
    again = through_authorize(client, again)
    assert again.status_code == 303 and again.headers["location"].startswith(FYERS_LOGIN)
    back = _back(client, again.headers["location"])
    assert back.headers["location"] == "/connect/fyers/sync" and _row(engine) is not None


def test_disconnect_forgets_fyers_alone(client, engine):
    _connect(client)
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader).where(m.Trader.login_id == RIKK)).one()
        bc.store_app(
            sess, trader, "zerodha", "ZZ0001", "madeupapikey01", "madeupsecret02", _file_key()
        )
        bc.store_key(
            sess,
            trader,
            "zerodha",
            "madeupzerodhatoken",
            _file_key(),
            expires_at=datetime.now(UTC) + timedelta(hours=5),
        )
        sess.commit()
    page = client.post("/connect/fyers/disconnect", data={"csrf_token": token_for(client)})
    assert page.status_code == 200 and rf.DISCONNECTED in _text(page.text)
    assert _row(engine) is None and _app(engine) is None
    assert _row(engine, broker="zerodha") is not None and _app(engine, broker="zerodha") is not None
    # Changed by hand for 1351: Disconnect writes the withdrawal for Fyers alone, as Zerodha's
    # does, so his agreement for Zerodha stays in force.
    assert _grants(engine) == [(True, cs.BROKER_PULL.version), (False, cs.BROKER_PULL.version)]
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader).where(m.Trader.login_id == RIKK)).one()
        assert bc.has_grant_in_force(sess, trader, "zerodha")
        assert not bc.has_grant_in_force(sess, trader, "fyers")


# ---------- the shared lists and the consent ----------


def test_fyers_is_in_the_shared_lists():
    assert broker_chip.WHERE["fyers"] == "/connect/fyers"
    assert broker_chip.ADAPTER_BROKER["fyers_tradebook_v1"] == "fyers"
    # Changed by hand on merging 1334: the connect registry is brokers.CONNECT_PAGES.
    assert brokers.CONNECT_PAGES["fyers"] == "/connect/fyers"


def test_fyers_upload_tab_has_a_connect_tab_beside_it(client):
    # Changed by hand on merging 1334: the shared strip's words, and mode=upload names the tab.
    page = client.get("/upload?broker=fyers&mode=upload")
    assert TABS in page.text
    assert '<a class="broker-tabs__tab" href="/connect/fyers">Connect broker</a>' in page.text
    tab = client.get("/connect/fyers")
    assert (
        '<a class="broker-tabs__tab" href="/upload?broker=fyers&amp;mode=upload">'
        "Upload tradebook</a>"
    ) in tab.text


def test_a_visit_fetches_fyers_from_home(client, engine):
    _connect(client)
    fake = FakeFyers(SAME_DAY_AS_FYERS)
    client.app.state.fyers_transport = fake
    client.get("/", follow_redirects=False)
    assert [urlparse(url).path for _, url, _, _ in fake.calls] == ["/api/v3/tradebook"]


def test_the_consent_in_force_names_fyers_and_a_grant_on_it_keeps_a_fyers_key():
    assert cs.BROKER_PULL.names("fyers")
    assert not cs.broker_text("broker-3-draft").names("fyers")


def _file_key() -> str:
    import os

    return os.environ["SCOPE_FILE_KEY"]


# ---------- the words, typed from the D9 request on this ticket ----------

SIGNED = {
    "TODAY_ONLY": "Fyers lets an app read only today's trades. So connecting fills your record "
    "from today on, and your Fyers Trade Book fills the days before: upload it once.",
    "FOOTER": "Fyers ends this access each morning around 6:30am. Fyers gives Scope only the "
    "trades of the day you sign in. Sign in on each day you trade, or upload your Fyers Trade "
    "Book for the days you missed.",
    "MISSED": "Scope has no fetch for {days}. Upload your Fyers Trade Book to fill {them}.",
    "AGAIN": "Sign in on Fyers again to fetch your latest trades.",
    "CONNECTED_LINE": "Scope fetches today's trades each time you open it.",
    "NOT_OPEN": "Connecting Fyers isn't open yet. Upload your tradebook in the meantime.",
    "BAD_CLIENT_ID": "That isn't a Fyers client ID. It's the code on your Fyers profile, letters "
    "then digits.",
    "NO_KEYS": "Paste your app's App ID and Secret ID.",
    "OTHER_ACCOUNT": "You signed in to Fyers with the account ending {signed}, not the one "
    "ending {typed}. Nothing was kept. Sign in with that account, or change the client ID here.",
    "REJECTED": "Fyers did not accept that sign-in. Check the App ID and Secret ID, then try "
    "again.",
    "UNREACHABLE": "We couldn't reach Fyers just now, so nothing was kept. Try again in a minute.",
    "NOT_FINISHED": "Fyers didn't finish the sign-in, so nothing was kept. Try again.",
    "DISCONNECTED": "Disconnected. Scope deleted its copy of your Fyers key and your app's ID and "
    "secret, and will fetch nothing more. Your record and reports stay as they are.",
}
SIGNED_LABELS = (
    "App ID",
    "Secret ID",
    "Fyers client ID",
    "Continue to Fyers",
    "Open Fyers API dashboard",
    "Redirect URL for your Fyers app",
)


def test_the_page_words_are_the_requested_ones():
    for name, words in SIGNED.items():
        if name == "BAD_CLIENT_ID":  # the registry's check says it now (1351)
            assert connect_guides.BY_BROKER["fyers"].client_id.refusal == words
            continue
        assert getattr(rf, name) == words, name


def test_the_labels_on_the_page_are_the_requested_ones(client):
    first = _text(client.get("/connect/fyers").text)
    for label in SIGNED_LABELS:
        assert label in first, label


def test_no_other_brokers_app_or_place_is_on_the_fyers_tab(client):
    """The consent names every broker; the steps, labels and links are Fyers' alone."""
    page = client.get("/connect/fyers").text
    assert "Kite" not in _text(page) and "kite.trade" not in page and "zerodha.com" not in page
