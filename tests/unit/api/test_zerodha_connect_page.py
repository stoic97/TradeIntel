"""TICKET-1276: the Zerodha connect tab, the sign-in round trip, signing in again, and Disconnect.

Gate 1: Scope's redirect address with Copy, three fields, "Continue to Zerodha" to Kite's login,
the callback exchanges the request token, and the client id Kite returns must be the one he typed,
or nothing is kept and the page says which account he signed in with. Gate 2's sentence: Kite
gives an app today's trades only, so connecting fills from today and his file fills the past.
Gate 4: when the day's access ends, the next visit says "Sign in on Zerodha again to fetch your
latest trades" with one button, and the app's key and secret stay.

The page words are typed below from the D9 request on this ticket (comment 18516, signed by rikk
in comment 18517), not read back from the route module. Every key, secret, token and client id
is made up; a fake transport stands in for Kite.
"""

from __future__ import annotations

import dataclasses
import html as html_lib
import logging
import re
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlparse

from sqlalchemy import select, update

from services.production.accounts import consent as cs
from services.production.api import routes_connect_zerodha as rz
from services.production.api import zerodha_fetch as zf
from services.production.db import models as m
from services.production.db.session import make_session
from services.shared.schemas import scope_v1 as s
from tests.helpers import worlds
from tests.helpers.form_token import token_for
from tests.helpers.kite_fake import (
    ACCESS_TOKEN,
    API_KEY,
    API_SECRET,
    CLIENT_ID,
    SAME_DAY_AS_KITE,
    FakeKite,
)

RIKK = worlds.LOGIN_ID
KITE_LOGIN = "https://kite.zerodha.com/connect/login"


def _text(html: str) -> str:
    return re.sub(r"\s+", " ", html_lib.unescape(re.sub(r"<[^>]+>", " ", html))).strip()


def _real(engine) -> None:
    with make_session(engine) as sess:
        sess.execute(
            update(m.Trader).where(m.Trader.login_id == RIKK).values(development_data=False)
        )
        sess.commit()


def _start(him, *, client_id=CLIENT_ID, api_key=API_KEY, api_secret=API_SECRET, agree=True):
    data = {
        "csrf_token": token_for(him),
        "client_id": client_id,
        "api_key": api_key,
        "api_secret": api_secret,
    }
    if agree:
        data["agree"] = "yes"
    return him.post("/connect/zerodha", data=data, follow_redirects=False)


def _state_of(location: str) -> str:
    query = parse_qs(urlparse(location).query)
    return parse_qs(query["redirect_params"][0])["state"][0]


def _back(him, location: str, *, request_token="madeuprequesttoken", status="success", state=None):
    params = {
        "request_token": request_token,
        "action": "login",
        "type": "login",
        "status": status,
        "state": state if state is not None else _state_of(location),
    }
    return him.get("/connect/zerodha/callback", params=params, follow_redirects=False)


def _connect(him, fake=None):
    him.app.state.kite_transport = fake or FakeKite(SAME_DAY_AS_KITE)
    started = _start(him)
    assert started.status_code == 303, started.text[:300]
    return _back(him, started.headers["location"])


def _row(engine, login_id: str = RIKK) -> m.BrokerConnection | None:
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader).where(m.Trader.login_id == login_id)).one()
        return sess.scalars(
            select(m.BrokerConnection).where(
                m.BrokerConnection.trader_id == trader.id,
                m.BrokerConnection.broker == "zerodha",
            )
        ).first()


def _app(engine, login_id: str = RIKK) -> m.BrokerApp | None:
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader).where(m.Trader.login_id == login_id)).one()
        return sess.scalars(select(m.BrokerApp).where(m.BrokerApp.trader_id == trader.id)).first()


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


# ---------- gate 1: the tab ----------


def test_the_tab_shows_the_redirect_box_three_fields_the_guide_and_the_consent(client):
    page = client.get("/connect/zerodha")
    assert page.status_code == 200
    text = _text(page.text)
    assert "Connect Zerodha" in text
    redirect = re.search(r'id="kite-redirect"[^>]*value="([^"]+)"', page.text)
    assert redirect is not None and redirect.group(1).endswith("/connect/zerodha/callback")
    assert "readonly" in page.text and "Copy" in text
    for name in ("api_key", "api_secret", "client_id"):
        assert f'name="{name}"' in page.text, name
    assert 'name="api_secret" type="password"' in page.text
    for step in rz.STEPS:
        assert step in text
    assert rz.INTRO in text and rz.TODAY_ONLY in text and rz.FOOTER in text
    assert cs.BROKER_PULL.what_we_fetch in text and 'name="agree"' in page.text
    assert (
        '<a class="btn btn--secondary" href="https://developers.kite.trade/apps" '
        'target="_blank" rel="noopener noreferrer">Open Kite developer console</a>'
    ) in page.text


def test_the_redirect_box_comes_before_the_steps_that_say_copy_above(client):
    page = client.get("/connect/zerodha").text
    assert page.index('id="kite-redirect"') < page.index(rz.STEPS[2].split(".")[0])


def test_continue_keeps_his_app_and_sends_him_to_kites_login(client, engine):
    client.app.state.kite_transport = fake = FakeKite()
    started = _start(client)
    assert started.status_code == 303
    location = started.headers["location"]
    assert location.startswith(KITE_LOGIN + "?")
    query = parse_qs(urlparse(location).query)
    assert query["v"] == ["3"] and query["api_key"] == [API_KEY]
    assert API_SECRET not in location
    assert _app(engine) is not None and _row(engine) is None
    assert fake.calls == [], "nothing is asked of Kite until he comes back"
    assert _grants(engine) == [(True, cs.BROKER_PULL.version)]


def test_coming_back_keeps_the_days_key_with_kites_expiry(client, engine):
    answer = _connect(client)
    assert answer.status_code == 303 and answer.headers["location"] == "/"
    row = _row(engine)
    assert row is not None
    ends = row.key_expires_at.astimezone(rz.IST)
    assert (ends.hour, ends.minute) == (6, 0)
    assert timedelta(0) < row.key_expires_at - datetime.now(UTC) <= timedelta(hours=24)


def test_a_sign_in_to_another_account_keeps_nothing_and_says_which(client, engine):
    client.app.state.kite_transport = FakeKite(user_id="ZZ9876")
    started = _start(client)
    answer = _back(client, started.headers["location"])
    assert answer.status_code == 400
    text = _text(answer.text)
    assert rz.OTHER_ACCOUNT.format(signed="9876", typed="0001") in text
    assert "ZZ9876" not in answer.text and CLIENT_ID not in answer.text
    assert _row(engine) is None and _app(engine) is None


def test_a_callback_without_his_state_keeps_nothing(client, engine):
    client.app.state.kite_transport = fake = FakeKite()
    started = _start(client)
    answer = _back(client, started.headers["location"], state="not-his")
    assert answer.status_code == 400 and rz.STALE_LINK in _text(answer.text)
    assert fake.calls == [] and _row(engine) is None


def test_a_sign_in_he_did_not_finish_keeps_nothing(client, engine):
    client.app.state.kite_transport = fake = FakeKite()
    started = _start(client)
    answer = _back(client, started.headers["location"], status="cancelled")
    assert answer.status_code == 400 and rz.NOT_FINISHED in _text(answer.text)
    assert fake.calls == [] and _row(engine) is None


def test_a_key_and_secret_kite_refuses_keep_nothing(client, engine):
    client.app.state.kite_transport = FakeKite(token_status=403)
    started = _start(client)
    answer = _back(client, started.headers["location"])
    assert answer.status_code == 400 and rz.REJECTED in _text(answer.text)
    assert _row(engine) is None


def test_kite_unreachable_keeps_nothing_and_says_so(client, engine):
    client.app.state.kite_transport = FakeKite(token_status=502)
    started = _start(client)
    answer = _back(client, started.headers["location"])
    assert answer.status_code == 503 and rz.UNREACHABLE in _text(answer.text)
    assert _row(engine) is None


def test_without_his_tick_nothing_is_granted_or_kept(client, engine):
    answer = _start(client, agree=False)
    assert answer.status_code == 400 and rz.NEED_AGREE in _text(answer.text)
    assert _app(engine) is None and _grants(engine) == []


def test_a_client_id_that_is_not_one_is_refused(client, engine):
    answer = _start(client, client_id="not an id!")
    assert answer.status_code == 400 and rz.BAD_CLIENT_ID in _text(answer.text)
    assert _app(engine) is None


def test_a_missing_key_or_secret_is_refused(client, engine):
    answer = _start(client, api_secret="")
    assert answer.status_code == 400 and rz.NO_KEYS in _text(answer.text)
    assert _app(engine) is None


def test_a_real_account_cannot_connect_while_the_consent_is_a_draft(client, engine, monkeypatch):
    # Changed by hand for 1342: the consent in force (3.1) is reviewed (18773), so the refusal
    # is checked on a draft copy of it.
    monkeypatch.setattr(cs, "BROKER_PULL", dataclasses.replace(cs.BROKER_PULL, reviewed=False))
    _real(engine)
    client.app.state.kite_transport = fake = FakeKite()
    page = client.get("/connect/zerodha")
    assert rz.NOT_OPEN in _text(page.text)
    assert 'action="/connect/zerodha"' not in page.text
    answer = _start(client)
    assert answer.status_code == 403 and rz.NOT_OPEN in _text(answer.text)
    assert _app(engine) is None and _grants(engine) == [] and fake.calls == []


# ---------- gate 2: today on, and the file for the past ----------


def test_the_tab_says_before_he_connects_that_his_file_fills_the_past(client):
    page = html_lib.unescape(client.get("/connect/zerodha").text)
    assert page.index(rz.TODAY_ONLY) < page.index('action="/connect/zerodha"')


# ---------- gate 4: the day's access has ended ----------


def test_an_ended_key_lands_on_sign_in_again_with_one_button_and_keeps_the_app(client, engine):
    _connect(client)
    with make_session(engine) as sess:
        row = sess.get(m.BrokerConnection, _row(engine).id)
        row.key_expires_at = datetime.now(UTC) - timedelta(minutes=1)
        sess.commit()
    home = client.get("/", follow_redirects=False)
    assert home.headers["location"] == zf.RECONNECT
    again = client.get(home.headers["location"])
    text = _text(again.text)
    assert rz.AGAIN in text
    assert re.findall(r'action="([^"]+)"', again.text).count("/connect/zerodha/sign-in") == 1
    assert 'name="api_secret"' not in again.text, "he does not repeat the app steps"
    assert _app(engine) is not None

    client.app.state.kite_transport = FakeKite(SAME_DAY_AS_KITE)
    signing = client.post(
        "/connect/zerodha/sign-in", data={"csrf_token": token_for(client)}, follow_redirects=False
    )
    assert signing.status_code == 303 and signing.headers["location"].startswith(KITE_LOGIN)
    back = _back(client, signing.headers["location"])
    assert back.status_code == 303 and _row(engine) is not None


# ---------- connected, and Disconnect ----------


def test_connected_shows_the_masked_account_and_a_disconnect_button(client, engine):
    _connect(client)
    page = client.get("/connect/zerodha")
    text = _text(page.text)
    assert "Connected to Zerodha" in text and rz.CONNECTED_LINE in text
    assert "ending 0001" in text and CLIENT_ID not in page.text
    assert 'action="/connect/zerodha/disconnect"' in page.text
    assert "Disconnect Zerodha" in text


def test_disconnect_deletes_the_key_and_the_app_and_says_so(client, engine):
    _connect(client)
    answer = client.post("/connect/zerodha/disconnect", data={"csrf_token": token_for(client)})
    assert answer.status_code == 200 and rz.DISCONNECTED in _text(answer.text)
    assert _row(engine) is None and _app(engine) is None


def test_disconnecting_zerodha_leaves_his_dhan_connection_and_his_agreement(client, engine):
    """Zerodha's Disconnect removes Zerodha's day key and app only: the Dhan key he also keeps,
    and his grant on the broker text, stay."""
    from services.production.accounts import broker_connection as bc

    _connect(client)
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader).where(m.Trader.login_id == RIKK)).one()
        bc.store_key(
            sess,
            trader,
            "dhan",
            "made-up-dhan-key",
            client.app.state.settings.file_key,
            expires_at=datetime.now(UTC) + timedelta(hours=10),
        )
        sess.commit()
    client.post("/connect/zerodha/disconnect", data={"csrf_token": token_for(client)})
    with make_session(engine) as sess:
        brokers_kept = sess.scalars(select(m.BrokerConnection.broker)).all()
    assert brokers_kept == ["dhan"]
    assert _app(engine) is None
    # Changed by hand for TICKET-1337: Disconnect now writes the withdrawal for the broker it
    # disconnects. Here that is Zerodha alone, so his agreement for Dhan stays in force.
    assert _grants(engine) == [(True, cs.BROKER_PULL.version), (False, cs.BROKER_PULL.version)]
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader).where(m.Trader.login_id == RIKK)).one()
        assert bc.has_grant_in_force(sess, trader, "dhan")
        assert not bc.has_grant_in_force(sess, trader, "zerodha")


# ---------- negative space ----------


def test_no_credential_is_ever_on_a_page_or_in_the_log(client, engine, caplog):
    with caplog.at_level(logging.DEBUG):
        client.app.state.kite_transport = FakeKite(user_id="ZZ9876")
        wrong = _back(client, _start(client).headers["location"])
        client.app.state.kite_transport = FakeKite(SAME_DAY_AS_KITE)
        _connect(client)
        pages = [
            wrong.text,
            client.get("/connect/zerodha").text,
            client.get("/", follow_redirects=True).text,
            client.get("/upload?broker=zerodha").text,
        ]
    for html in pages:
        for secret in (API_KEY, API_SECRET, ACCESS_TOKEN, CLIENT_ID):
            assert secret not in html, secret
    for secret in (API_KEY, API_SECRET, ACCESS_TOKEN, CLIENT_ID):
        assert secret not in caplog.text, secret


def test_another_traders_connection_is_not_his(engine):
    rikk = worlds.client_of(worlds.TWO_TRADERS, engine)
    with make_session(engine) as sess:
        sess.execute(update(m.Trader).values(development_data=True))
        sess.commit()
    _connect(rikk)
    other = worlds.log_in(rikk.app, "other")
    assert "Connected to Zerodha" not in _text(other.get("/connect/zerodha").text)
    other.post("/connect/zerodha/disconnect", data={"csrf_token": token_for(other)})
    signing = other.post(
        "/connect/zerodha/sign-in", data={"csrf_token": token_for(other)}, follow_redirects=False
    )
    assert API_KEY not in signing.headers.get("location", "")
    assert _row(engine) is not None and _app(engine) is not None


def test_his_state_cannot_finish_another_traders_sign_in(engine):
    rikk = worlds.client_of(worlds.TWO_TRADERS, engine)
    with make_session(engine) as sess:
        sess.execute(update(m.Trader).values(development_data=True))
        sess.commit()
    rikk.app.state.kite_transport = FakeKite()
    started = _start(rikk)
    other = worlds.log_in(rikk.app, "other")
    answer = _back(other, started.headers["location"])
    assert answer.status_code == 400
    assert _row(engine, "other") is None and _row(engine) is None


def test_signed_out_goes_to_sign_in(client):
    client.cookies.clear()
    for path in ("/connect/zerodha", "/connect/zerodha/callback"):
        assert client.get(path, follow_redirects=False).headers["location"] == "/login"


def test_the_page_offers_no_other_brokers_connection(client):
    page = client.get("/connect/zerodha")
    actions = re.findall(r'action="([^"]+)"', page.text)
    assert actions and all(a.startswith("/connect/zerodha") for a in actions)
    for other in ("Connect Dhan", "Connect Upstox", "Connect Groww"):
        assert other not in page.text


# ---------- the connect tab beside the upload tab ----------

TABS = 'aria-label="How to add your trades"'


# Changed by hand on merging 1334: the tabs are the shared strip ("Upload tradebook" /
# "Connect broker"), and the Upload tab says mode=upload, since the broker alone opens Connect.


def test_zerodhas_upload_tab_has_a_connect_tab_beside_it(client):
    page = client.get("/upload?broker=zerodha&mode=upload")
    assert TABS in page.text
    assert '<a class="broker-tabs__tab" href="/connect/zerodha">Connect broker</a>' in page.text


def test_the_connect_page_has_the_upload_tab(client):
    page = client.get("/connect/zerodha")
    assert (
        '<a class="broker-tabs__tab" href="/upload?broker=zerodha&amp;mode=upload">'
        "Upload tradebook</a>"
    ) in page.text


def test_the_registry_says_scope_reads_zerodhas_file():
    from services.production.api import brokers

    assert brokers.BY_KEY["zerodha"].reader is True


# ---------- the words, typed from comment 18516 (D9-signed by rikk in 18517) ----------

SIGNED = {
    "INTRO": "Connect your own free Kite Connect app. Scope reads your trades with it and "
    "nothing else.",
    "TODAY_ONLY": "Zerodha lets an app read only today's trades. So connecting fills your record "
    "from today on, and your Console tradebook fills the days before: upload it once.",
    "STEPS_TITLE": "Make your app on Zerodha · 5 steps, about two minutes",
    # Changed by hand: the founder's ruling of 19 Dec on Vishal's review replaced the footer, which
    # promised a gap Kite can't fill (test_zerodha_fetch_gaps.py holds the ruling's words).
    "FOOTER": "Zerodha ends this access each morning around 6am. Kite gives Scope only the trades "
    "of the day you sign in. Sign in on each day you trade, or upload your Zerodha tradebook for "
    "the days you missed.",
    "AGAIN": "Sign in on Zerodha again to fetch your latest trades.",
    "CONNECTED_LINE": "Scope fetches today's trades each time you open it.",
    "NOT_OPEN": "Connecting Zerodha isn't open yet. Upload your tradebook in the meantime.",
    "NEED_AGREE": "Tick the box to agree before you connect.",
    "BAD_CLIENT_ID": "That isn't a Zerodha client ID. It's the short code on your Kite profile, "
    "letters then digits.",
    "NO_KEYS": "Paste your app's API key and API secret.",
    "OTHER_ACCOUNT": "You signed in to Zerodha with the account ending {signed}, not the one "
    "ending {typed}. Nothing was kept. Sign in with that account, or change the client ID here.",
    "REJECTED": "Zerodha did not accept that sign-in. Check the API key and secret, then try "
    "again.",
    "UNREACHABLE": "We couldn't reach Zerodha just now, so nothing was kept. Try again in a "
    "minute.",
    "NOT_FINISHED": "Zerodha didn't finish the sign-in, so nothing was kept. Try again.",
    "STALE_LINK": "That sign-in has expired. Tap Continue to Zerodha again.",
    "DISCONNECTED": "Disconnected. Scope deleted its copy of your Zerodha key and your app's key "
    "and secret, and will fetch nothing more. Your record and reports stay as they are.",
}
SIGNED_STEPS = (
    "Sign in to the Kite developer console. It is a separate account from your Kite login: sign "
    "up with the email on your Zerodha account, or log in if you have one.",
    "Create a free Personal app. On My Apps, tap Create new app and choose Kite Connect Personal. "
    "It's free; you don't need the paid plan.",
    "Fill in the form. App name: Scope. Zerodha client ID: yours, from your Kite profile; enter it "
    "here too. Redirect URL: tap Copy above and paste it exactly (Kite rejects even one extra "
    "slash). Postback URL: leave it empty. Description: Trade review with Scope.",
    "Copy your API key and secret. Accept the terms, tap Create and open the app. Copy the API "
    "key, then tap Show API secret and copy it. If the secret isn't there yet, wait a minute and "
    "reload.",
    "Connect. Paste both here, tap Continue to Zerodha, and sign in with your password and 2FA. "
    "You come back here and your trades start loading.",
)
SIGNED_LABELS = (
    "API key",
    "API secret",
    "Zerodha client ID",
    "Continue to Zerodha",
    "Sign in on Zerodha",
    "Disconnect Zerodha",
    "Open Kite developer console",
    "Your redirect URL",
)


def test_the_page_words_are_the_signed_ones():
    for name, words in SIGNED.items():
        assert getattr(rz, name) == words, name
    assert rz.STEPS == SIGNED_STEPS


def test_the_labels_on_the_page_are_the_signed_ones(client, engine):
    first = _text(client.get("/connect/zerodha").text)
    for label in ("API key", "API secret", "Zerodha client ID", "Continue to Zerodha"):
        assert label in first, label
    assert "Open Kite developer console" in first and "Your redirect URL" in first
    assert rz.STEPS_TITLE in first
