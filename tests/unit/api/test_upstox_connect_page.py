"""TICKET-1277: the Upstox connect tab, the sign-in round trip, signing in again, and Disconnect.

Gate 1: Scope's redirect address with Copy, three fields (API key, API secret and Upstox user ID),
"Continue to Upstox" to Upstox's own sign-in, the callback exchanges the code, and the user id
Upstox returns must be the one he typed, or nothing is kept and the page says which account he
signed in with. Gate 2's sentence: an app gets today's trades with their times and earlier trades
without them, so connecting fills from today and his trade report fills the past. Gate 4: when
the day's access ends, the next visit says "Sign in on Upstox again to fetch your latest trades"
with one button, and the app's key and secret stay.

The broker chip (step 3) shows his Upstox connection, its Fetch now runs Upstox's fetch, and its
Disconnect asks first, then removes Upstox alone: another broker's connection stays.

The page words are typed below from the D9 request on this ticket (comment 18525, signed by rikk
in comment 18526), not read back from the route module. Every key, secret, token, code and user
id is made up; a fake transport stands in for Upstox.
"""

from __future__ import annotations

import dataclasses
import html as html_lib
import importlib
import logging
import re
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlparse

import pytest
from sqlalchemy import select, update

from services.production.accounts import broker_connection as bc
from services.production.accounts import consent as cs
from services.production.db import models as m
from services.production.db.session import make_session
from services.shared.schemas import scope_v1 as s
from tests.helpers import worlds
from tests.helpers.form_token import token_for
from tests.helpers.upstox_fake import (
    ACCESS_TOKEN,
    API_KEY,
    API_SECRET,
    CODE,
    SAME_DAY_AS_UPSTOX,
    USER_ID,
    FakeUpstox,
    as_if_read,
)


@pytest.fixture(autouse=True)
def _upstox_read(monkeypatch):
    """Changed by hand: connect is offered only while Scope reads Upstox's trades (ruling of
    19 Dec), so these tests of the connection run as once it does."""
    as_if_read(monkeypatch)


RIKK = worlds.LOGIN_ID
UPSTOX_LOGIN = "https://api.upstox.com/v2/login/authorization/dialog"


def _mod(name: str):
    try:
        return importlib.import_module(name)
    except ModuleNotFoundError as missing:
        raise AssertionError(f"{name} is not built yet") from missing


def ru():
    return _mod("services.production.api.routes_connect_upstox")


def upf():
    return _mod("services.production.api.upstox_fetch")


def _text(html: str) -> str:
    return re.sub(r"\s+", " ", html_lib.unescape(re.sub(r"<[^>]+>", " ", html))).strip()


def _real(engine) -> None:
    with make_session(engine) as sess:
        sess.execute(
            update(m.Trader).where(m.Trader.login_id == RIKK).values(development_data=False)
        )
        sess.commit()


def _start(him, *, user_id=USER_ID, api_key=API_KEY, api_secret=API_SECRET, agree=True):
    data = {
        "csrf_token": token_for(him),
        "user_id": user_id,
        "api_key": api_key,
        "api_secret": api_secret,
    }
    if agree:
        data["agree"] = "yes"
    return him.post("/connect/upstox", data=data, follow_redirects=False)


def _state_of(location: str) -> str:
    return parse_qs(urlparse(location).query)["state"][0]


def _back(him, location: str, *, code=CODE, state=None):
    params = {"code": code, "state": state if state is not None else _state_of(location)}
    return him.get("/connect/upstox/callback", params=params, follow_redirects=False)


def _connect(him, fake=None):
    him.app.state.upstox_transport = fake or FakeUpstox(SAME_DAY_AS_UPSTOX)
    started = _start(him)
    assert started.status_code == 303, started.text[:300]
    return _back(him, started.headers["location"])


def _row(engine, login_id: str = RIKK, broker: str = "upstox") -> m.BrokerConnection | None:
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader).where(m.Trader.login_id == login_id)).one()
        return sess.scalars(
            select(m.BrokerConnection).where(
                m.BrokerConnection.trader_id == trader.id, m.BrokerConnection.broker == broker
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


def _end_the_days_token(engine) -> None:
    with make_session(engine) as sess:
        row = sess.get(m.BrokerConnection, _row(engine).id)
        row.key_expires_at = datetime.now(UTC) - timedelta(minutes=1)
        sess.commit()


# ---------- gate 1: the tab ----------


def test_the_tab_shows_the_redirect_box_three_fields_the_guide_and_the_consent(client):
    page = client.get("/connect/upstox")
    assert page.status_code == 200
    text = _text(page.text)
    assert "Connect Upstox" in text
    redirect = re.search(r'id="upstox-redirect"[^>]*value="([^"]+)"', page.text)
    assert redirect is not None and redirect.group(1).endswith("/connect/upstox/callback")
    assert "readonly" in page.text and "Copy" in text
    for name in ("api_key", "api_secret", "user_id"):
        assert f'name="{name}"' in page.text, name
    assert 'name="api_secret" type="password"' in page.text
    for step in SIGNED_STEPS:
        assert step in text
    for key in ("INTRO", "TODAY_ONLY", "FOOTER", "STEPS_TITLE"):
        assert SIGNED[key] in text, key
    assert "Open Upstox developer apps" in text and "Upstox user ID" in text
    assert cs.BROKER_PULL.what_we_fetch in text and 'name="agree"' in page.text
    upstox_terms = next(b for b in cs.BROKER_PULL.brokers if b.key == "upstox")
    assert upstox_terms.key_life in text


def test_the_guide_opens_upstoxs_developer_apps_in_a_new_tab(client):
    page = client.get("/connect/upstox")
    link = re.search(r'<a[^>]*href="https://account.upstox.com/developer/apps"[^>]*>', page.text)
    assert link is not None
    assert 'target="_blank"' in link.group(0) and 'rel="noopener noreferrer"' in link.group(0)


def test_the_redirect_box_comes_before_the_steps_that_say_copy_above(client):
    page = client.get("/connect/upstox").text
    assert page.index('id="upstox-redirect"') < page.index("Fill in the form.")


def test_continue_keeps_his_app_and_sends_him_to_upstoxs_sign_in(client, engine):
    fake = FakeUpstox()
    client.app.state.upstox_transport = fake
    started = _start(client)
    assert started.status_code == 303
    location = started.headers["location"]
    assert location.startswith(UPSTOX_LOGIN + "?")
    query = parse_qs(urlparse(location).query)
    assert query["response_type"] == ["code"] and query["client_id"] == [API_KEY]
    assert query["redirect_uri"][0].endswith("/connect/upstox/callback")
    assert API_SECRET not in location
    assert _app(engine) is not None and _row(engine) is None
    assert fake.calls == [], "nothing is asked of Upstox until he comes back"
    assert _grants(engine) == [(True, cs.BROKER_PULL.version)]


def test_coming_back_keeps_the_days_token_with_upstoxs_expiry(client, engine):
    answer = _connect(client)
    assert answer.status_code == 303 and answer.headers["location"] == "/"
    row = _row(engine)
    assert row is not None and row.account == USER_ID
    ends = row.key_expires_at.astimezone(upf().uc.IST)
    assert (ends.hour, ends.minute) == (3, 30)
    assert timedelta(0) < row.key_expires_at - datetime.now(UTC) <= timedelta(hours=24)


def test_the_exchange_sends_the_same_redirect_address_he_was_sent_with(client, engine):
    fake = FakeUpstox()
    client.app.state.upstox_transport = fake
    started = _start(client)
    sent_with = parse_qs(urlparse(started.headers["location"]).query)["redirect_uri"][0]
    _back(client, started.headers["location"])
    ((method, _, _, body),) = fake.calls
    assert method == "POST" and parse_qs(body.decode())["redirect_uri"] == [sent_with]


def test_a_sign_in_to_another_account_keeps_nothing_and_says_which(client, engine):
    answer = _connect(client, FakeUpstox(user_id="ZZ9876"))
    assert answer.status_code == 400
    text = _text(answer.text)
    assert SIGNED["OTHER_ACCOUNT"].format(signed="9876", typed="9001") in text
    assert "ZZ9876" not in answer.text and USER_ID not in answer.text
    assert _row(engine) is None and _app(engine) is None


def test_a_callback_without_his_state_keeps_nothing(client, engine):
    fake = FakeUpstox()
    client.app.state.upstox_transport = fake
    started = _start(client)
    answer = _back(client, started.headers["location"], state="not-his")
    assert answer.status_code == 400 and SIGNED["STALE_LINK"] in _text(answer.text)
    assert fake.calls == [] and _row(engine) is None


def test_a_sign_in_he_did_not_finish_keeps_nothing(client, engine):
    fake = FakeUpstox()
    client.app.state.upstox_transport = fake
    started = _start(client)
    answer = _back(client, started.headers["location"], code="")
    assert answer.status_code == 400 and SIGNED["NOT_FINISHED"] in _text(answer.text)
    assert fake.calls == [] and _row(engine) is None


def test_a_key_and_secret_upstox_refuses_keep_nothing(client, engine):
    answer = _connect(client, FakeUpstox(token_status=401))
    assert answer.status_code == 400 and SIGNED["REJECTED"] in _text(answer.text)
    assert _row(engine) is None


def test_upstox_unreachable_keeps_nothing_and_says_so(client, engine):
    answer = _connect(client, FakeUpstox(token_status=502))
    assert answer.status_code == 503 and SIGNED["UNREACHABLE"] in _text(answer.text)
    assert _row(engine) is None


def test_without_his_tick_nothing_is_granted_or_kept(client, engine):
    answer = _start(client, agree=False)
    assert answer.status_code == 400 and SIGNED["NEED_AGREE"] in _text(answer.text)
    assert _app(engine) is None and _grants(engine) == []


def test_a_user_id_that_is_not_one_is_refused(client, engine):
    answer = _start(client, user_id="not an id!")
    assert answer.status_code == 400 and SIGNED["BAD_USER_ID"] in _text(answer.text)
    assert _app(engine) is None


def test_a_missing_key_or_secret_is_refused(client, engine):
    answer = _start(client, api_secret="")
    assert answer.status_code == 400 and SIGNED["NO_KEYS"] in _text(answer.text)
    assert _app(engine) is None


def test_a_real_account_cannot_connect_while_the_consent_is_a_draft(client, engine, monkeypatch):
    # Changed by hand on merging 1334: consent version 3 is reviewed, so the refusal needs a draft.
    monkeypatch.setattr(cs, "BROKER_PULL", dataclasses.replace(cs.BROKER_PULL, reviewed=False))
    _real(engine)
    fake = FakeUpstox()
    client.app.state.upstox_transport = fake
    page = client.get("/connect/upstox")
    assert SIGNED["NOT_OPEN"] in _text(page.text)
    assert 'action="/connect/upstox"' not in page.text
    answer = _start(client)
    assert answer.status_code == 403 and SIGNED["NOT_OPEN"] in _text(answer.text)
    assert _app(engine) is None and _grants(engine) == [] and fake.calls == []


# ---------- gate 2: what a connection fills ----------


def test_the_tab_says_before_he_connects_that_his_report_fills_the_past(client):
    page = client.get("/connect/upstox").text
    assert SIGNED["TODAY_ONLY"] in _text(page)
    assert page.index("So connecting fills your record from today on") < page.index(
        'action="/connect/upstox"'
    )


# ---------- gate 4: signing in again ----------


def test_an_ended_token_lands_on_sign_in_again_with_one_button_and_keeps_the_app(client, engine):
    _connect(client)
    _end_the_days_token(engine)
    fake = FakeUpstox(SAME_DAY_AS_UPSTOX)
    client.app.state.upstox_transport = fake
    home = client.get("/", follow_redirects=False)
    assert home.headers["location"] == upf().RECONNECT
    again = client.get(home.headers["location"])
    text = _text(again.text)
    assert SIGNED["AGAIN"] in text and "Sign in on Upstox again" in text
    assert re.findall(r'action="([^"]+)"', again.text).count("/connect/upstox/sign-in") == 1
    assert 'name="api_secret"' not in again.text, "he does not repeat the app steps"
    assert _app(engine) is not None

    signing = client.post(
        "/connect/upstox/sign-in", data={"csrf_token": token_for(client)}, follow_redirects=False
    )
    assert signing.status_code == 303 and signing.headers["location"].startswith(UPSTOX_LOGIN)
    back = _back(client, signing.headers["location"])
    assert back.status_code == 303 and _row(engine) is not None


# ---------- connected, and Disconnect ----------


def test_connected_shows_the_masked_account_and_a_disconnect_button(client, engine):
    _connect(client)
    page = client.get("/connect/upstox")
    text = _text(page.text)
    assert "Connected to Upstox" in text and SIGNED["CONNECTED_LINE"] in text
    assert "ending 9001" in text and USER_ID not in page.text
    assert 'action="/connect/upstox/disconnect"' in page.text
    assert "Disconnect Upstox" in text


def test_disconnect_deletes_the_token_and_the_app_and_says_so(client, engine):
    _connect(client)
    answer = client.post("/connect/upstox/disconnect", data={"csrf_token": token_for(client)})
    assert answer.status_code == 200 and SIGNED["DISCONNECTED"] in _text(answer.text)
    assert _row(engine) is None and _app(engine) is None


def test_disconnecting_upstox_leaves_his_other_brokers_connections_and_his_agreement(
    client, engine
):
    _connect(client)
    import os

    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader).where(m.Trader.login_id == RIKK)).one()
        bc.store_key(
            sess,
            trader,
            "dhan",
            "madeupdhantoken",
            os.environ["SCOPE_FILE_KEY"],
            expires_at=datetime.now(UTC) + timedelta(hours=5),
        )
        bc.store_app(
            sess, trader, "zerodha", "ZZ0001", "madeupapikey01", "madeupsecret01",
            os.environ["SCOPE_FILE_KEY"],
        )  # fmt: skip
        sess.commit()
    client.post("/connect/upstox/disconnect", data={"csrf_token": token_for(client)})
    with make_session(engine) as sess:
        kept = sorted(sess.scalars(select(m.BrokerConnection.broker)).all())
        apps = sorted(sess.scalars(select(m.BrokerApp.broker)).all())
    assert kept == ["dhan"] and apps == ["zerodha"]
    assert _grants(engine) == [(True, cs.BROKER_PULL.version)]


# ---------- the chip (step 3) knows Upstox ----------


def test_the_chip_shows_his_upstox_account_masked_with_fetch_now_and_disconnect(client, engine):
    _connect(client)
    client.app.state.upstox_transport = FakeUpstox([])
    page = client.get("/journals")
    text = _text(page.text)
    assert "Upstox" in text and "••••9001" in text and USER_ID not in page.text
    assert 'action="/connect/upstox/fetch"' in page.text
    assert 'href="/connect/upstox/disconnect"' in page.text


def test_fetch_now_runs_upstoxs_fetch_and_says_so(client, engine):
    _connect(client)
    fake = FakeUpstox(SAME_DAY_AS_UPSTOX)
    client.app.state.upstox_transport = fake
    answer = client.post(
        "/connect/upstox/fetch",
        data={"csrf_token": token_for(client), "back": "/journals"},
        follow_redirects=False,
    )
    assert answer.status_code == 303
    assert answer.headers["location"].startswith("/journals?")
    assert parse_qs(urlparse(answer.headers["location"]).query) == {
        "fetch": ["done"],
        "broker": ["upstox"],
    }
    assert [url.rsplit("/", 1)[-1] for _, url, _, _ in fake.calls] == ["get-trades-for-day"]


def test_fetch_now_with_an_ended_token_sends_him_to_sign_in_again(client, engine):
    _connect(client)
    _end_the_days_token(engine)
    answer = client.post(
        "/connect/upstox/fetch", data={"csrf_token": token_for(client)}, follow_redirects=False
    )
    assert answer.headers["location"] == upf().RECONNECT


def test_the_chips_disconnect_asks_once_on_a_page_then_posts_upstoxs_own(client, engine):
    _connect(client)
    ask = client.get("/connect/upstox/disconnect")
    assert ask.status_code == 200
    assert "Disconnect Upstox? Your trades stay. Scope stops fetching." in _text(ask.text)
    assert 'action="/connect/upstox/disconnect"' in ask.text
    assert "confirm(" not in ask.text


# ---------- what must never appear ----------


def test_no_credential_is_ever_on_a_page_or_in_the_log(client, engine, caplog):
    with caplog.at_level(logging.DEBUG):
        _connect(client)
        pages = [
            client.get("/connect/upstox").text,
            client.get("/").text,
            client.get("/journals").text,
        ]
        _end_the_days_token(engine)
        pages.append(client.get("/connect/upstox?again=1").text)
    for html in pages:
        for secret in (ACCESS_TOKEN, API_KEY, API_SECRET, CODE, USER_ID):
            assert secret not in html, secret
    # Scope's own log lines: the test client's HTTP library logs the URLs it calls, which is
    # the test's own record, not the app's.
    scope_log = "\n".join(
        r.getMessage() for r in caplog.records if not r.name.startswith(("httpx", "httpcore"))
    )
    for secret in (ACCESS_TOKEN, API_KEY, API_SECRET, CODE):
        assert secret not in scope_log, secret
    for secret in (ACCESS_TOKEN, API_KEY, API_SECRET):
        assert secret not in caplog.text, secret


def test_another_traders_connection_is_not_his(engine):
    rikk = worlds.client_of(worlds.TWO_TRADERS, engine)
    _connect(rikk)
    other = worlds.log_in(rikk.app, "other")
    assert "Connected to Upstox" not in _text(other.get("/connect/upstox").text)
    signing = other.post(
        "/connect/upstox/sign-in", data={"csrf_token": token_for(other)}, follow_redirects=False
    )
    assert API_KEY not in signing.headers.get("location", "")
    other.post("/connect/upstox/disconnect", data={"csrf_token": token_for(other)})
    assert _row(engine) is not None and _app(engine) is not None


def test_his_state_cannot_finish_another_traders_sign_in(engine):
    rikk = worlds.client_of(worlds.TWO_TRADERS, engine)
    rikk.app.state.upstox_transport = FakeUpstox()
    started = _start(rikk)
    other = worlds.log_in(rikk.app, "other")
    answer = _back(other, started.headers["location"])
    assert answer.status_code == 400
    assert _row(engine, "other") is None and _row(engine) is None


def test_signed_out_goes_to_sign_in(client):
    client.cookies.clear()
    for path in ("/connect/upstox", "/connect/upstox/callback", "/connect/upstox/disconnect"):
        assert client.get(path, follow_redirects=False).headers["location"] == "/login"


def test_the_page_offers_no_other_brokers_connection(client):
    page = client.get("/connect/upstox").text
    actions = re.findall(r'action="([^"]+)"', page)
    assert actions and all(a.startswith("/connect/upstox") for a in actions)
    for other in ("/connect/zerodha", "/connect/dhan"):
        assert other not in page


# Changed by hand on merging 1334: the tabs are the shared strip ("Upload tradebook" /
# "Connect broker"), and the Upload tab says mode=upload, since the broker alone opens Connect.


def test_upstoxs_upload_tab_has_a_connect_tab_beside_it(client):
    page = client.get("/upload?broker=upstox&mode=upload")
    assert '<a class="broker-tabs__tab" href="/connect/upstox">Connect broker</a>' in page.text


def test_the_connect_page_has_the_upload_tab(client):
    page = client.get("/connect/upstox")
    assert (
        '<a class="broker-tabs__tab" href="/upload?broker=upstox&amp;mode=upload">'
        "Upload tradebook</a>"
    ) in page.text


# ---------- the words, typed from comment 18525 (D9-signed by rikk in 18526) ----------

SIGNED = {
    "INTRO": "Connect your own free Upstox developer app. Scope reads your trades with it and "
    "nothing else.",
    "TODAY_ONLY": "Upstox gives an app today's trades with their times, and earlier trades without "
    "them. So connecting fills your record from today on, and your Upstox trade report fills the "
    "days before: upload it once.",
    "STEPS_TITLE": "Make your app on Upstox · 5 steps, about two minutes",
    # Changed by hand: the founder's ruling of 19 Dec on Vishal's review replaced the footer, which
    # promised a gap the day's trades can't fill (test_upstox_connect_closed.py holds the words).
    "FOOTER": "Upstox ends this access each night around 3:30am. Upstox gives Scope only the "
    "trades of the day you sign in. Sign in on each day you trade, or upload your Upstox trade "
    "report for the days you missed.",
    "AGAIN": "Sign in on Upstox again to fetch your latest trades.",
    "CONNECTED_LINE": "Scope fetches today's trades each time you open it.",
    "NOT_OPEN": "Connecting Upstox isn't open yet. Upload your trade report in the meantime.",
    "NEED_AGREE": "Tick the box to agree before you connect.",
    "BAD_USER_ID": "That isn't an Upstox user ID. It's the short code (UCC) on your Upstox "
    "profile.",
    "NO_KEYS": "Paste your app's API key and API secret.",
    "OTHER_ACCOUNT": "You signed in to Upstox with the account ending {signed}, not the one ending "
    "{typed}. Nothing was kept. Sign in with that account, or change the user ID here.",
    "REJECTED": "Upstox did not accept that sign-in. Check the API key and secret, then try again.",
    "UNREACHABLE": "We couldn't reach Upstox just now, so nothing was kept. Try again in a minute.",
    "NOT_FINISHED": "Upstox didn't finish the sign-in, so nothing was kept. Try again.",
    "STALE_LINK": "That sign-in has expired. Tap Continue to Upstox again.",
    "DISCONNECTED": "Disconnected. Scope deleted its copy of your Upstox key and your app's key and "
    "secret, and will fetch nothing more. Your record and reports stay as they are.",
}
SIGNED_STEPS = (
    "Sign in to Upstox developer apps with your usual Upstox account. Developer apps are free.",
    "Create a new app. Tap Create New App.",
    "Fill in the form. App name: Scope. Redirect URL: tap Copy above and paste it exactly (Upstox "
    "rejects even one extra slash). Postback URL: leave it empty. Description: Trade review with "
    "Scope.",
    "Copy your API key and secret. Accept the terms, tap Done and open the app. Copy the API Key, "
    "then reveal and copy the API Secret.",
    "Connect. Enter your Upstox user ID (UCC, on your Upstox profile), paste the key and secret, "
    "tap Continue to Upstox, and sign in. You come back here and your trades start loading.",
)


def _tokens(text: str) -> list[str]:
    return re.findall(r"\w+|[^\w\s]", text)


def test_the_route_module_says_the_signed_words_token_by_token():
    for name, words in SIGNED.items():
        assert _tokens(getattr(ru(), name)) == _tokens(words), name
    assert [_tokens(step) for step in ru().STEPS] == [_tokens(step) for step in SIGNED_STEPS]


def test_the_callback_with_nothing_from_upstox_is_the_tab(client, engine):
    answer = client.get("/connect/upstox/callback", follow_redirects=False)
    assert answer.status_code == 303 and answer.headers["location"] == "/connect/upstox"
    assert _row(engine) is None
