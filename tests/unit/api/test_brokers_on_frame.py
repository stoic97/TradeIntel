"""TICKET-1351: Zerodha, Upstox, Groww and Fyers connect through the one Connect frame.

Gate 1: each of the four pages renders through ``connect/_frame.html`` / ``connect/broker.html``
from the ``connect_guides`` registry, as Dhan's does, and their own templates are gone. Gate 2: no
tick anywhere; pressing Connect is the agreement, said in the reviewed text's words, and recorded
once per broker (``has_grant_in_force(..., broker)``). Gate 3: the redirect box, fields, helpers,
client-ID check and steps come from the registry, and the OAuth brokers go on to step 2's
Authorize card and step 3's Syncing page. Gate 5: Upstox stays closed until its map is verified.
Comment 18852 adds gate 6 (Fyers' Sync now and disconnect), 7 (the sign-in brokers' callbacks in
``connect_sync.FLOWS``) and 8 (the template carve-out goes, in test_connect_frame.py).

The agreement sentences are typed from the D9 request on 1333's epic ruling (18774, signed in
18775), with Fyers named in the OAuth one. The client-ID refusals are typed from 1340's signed
request; Fyers' is its connect page's own, signed on 1342. Every key, secret, token and client
ID is made up; fake transports stand in for the brokers.
"""

from __future__ import annotations

import html as html_lib
import re
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest
from sqlalchemy import select

from services.production.accounts import broker_connection as bc
from services.production.db import models as m
from services.production.db.session import make_session
from services.shared.schemas import scope_v1 as s
from tests.helpers import connect_frame as cf
from tests.helpers import fyers_fake as ff
from tests.helpers import kite_fake as kf
from tests.helpers import upstox_fake as uf
from tests.helpers import worlds
from tests.helpers.form_token import token_for
from tests.helpers.groww_fake import RELIANCE_ORDERS, RELIANCE_TRADES, UCC, FakeGroww

RIKK = worlds.LOGIN_ID
TEMPLATES = Path("services/production/api/templates")
FOUR = ("zerodha", "upstox", "groww", "fyers")
OAUTH = ("zerodha", "upstox", "fyers")
NAME = {"zerodha": "Zerodha", "upstox": "Upstox", "groww": "Groww", "fyers": "Fyers"}
LOGIN = {
    "zerodha": "https://kite.zerodha.com/connect/login",
    "upstox": "https://api.upstox.com/v2/login/authorization/dialog",
    "fyers": "https://api-t1.fyers.in/api/v3/generate-authcode",
}
GROWW_TOKEN = "madeupgrowwtoken0123456789"

# ---------- the words, typed from their signed sources (see the docstring) ----------

AGREEMENT = {
    "zerodha": "Pressing Continue to Zerodha is your agreement: Scope reads your Zerodha trades, "
    "read-only, and never places, changes or cancels an order. Your app's key and secret and each "
    "day's key are kept encrypted and used only to read your trades. You can disconnect at any "
    "time.",
    "upstox": "Pressing Continue to Upstox is your agreement: Scope reads your Upstox trades, "
    "read-only, and never places, changes or cancels an order. Your app's key and secret and each "
    "day's key are kept encrypted and used only to read your trades. You can disconnect at any "
    "time.",
    "fyers": "Pressing Continue to Fyers is your agreement: Scope reads your Fyers trades, "
    "read-only, and never places, changes or cancels an order. Your app's key and secret and each "
    "day's key are kept encrypted and used only to read your trades. You can disconnect at any "
    "time.",
    "groww": "Pressing Connect Groww is your agreement: Scope reads your Groww trades, read-only, "
    "and never places, changes or cancels an order. Your token is kept encrypted and used only "
    "to read your trades. You can disconnect at any time.",
}
BAD_ID = {
    "zerodha": "That isn't a Zerodha client ID. It's letters then digits, like AB1234, on your "
    "Kite profile.",
    "upstox": "That isn't an Upstox user ID. It's your UCC, the letters and digits on your "
    "Upstox profile.",
    "groww": "That isn't a Groww account ID. It's the letters and digits under Profile, then "
    "Trading preferences, on Groww.",
    "fyers": "That isn't a Fyers client ID. It's the code on your Fyers profile, letters then "
    "digits.",
}
FIELDS = {
    "zerodha": ["api_key", "api_secret", "client_id"],
    "upstox": ["api_key", "api_secret", "user_id"],
    "groww": ["client_id", "token"],
    "fyers": ["app_id", "secret_id", "client_id"],
}
GOOD_FORM = {
    "zerodha": {"client_id": kf.CLIENT_ID, "api_key": kf.API_KEY, "api_secret": kf.API_SECRET},
    "upstox": {"user_id": uf.USER_ID, "api_key": uf.API_KEY, "api_secret": uf.API_SECRET},
    "groww": {"client_id": UCC, "token": GROWW_TOKEN},
    "fyers": {"client_id": ff.CLIENT_ID, "app_id": ff.APP_ID, "secret_id": ff.SECRET_ID},
}
ID_FIELD = {"zerodha": "client_id", "upstox": "user_id", "groww": "client_id", "fyers": "client_id"}
SECRETS = (kf.API_SECRET, uf.API_SECRET, ff.SECRET_ID, GROWW_TOKEN)


def _text(html: str) -> str:
    return re.sub(r"\s+", " ", html_lib.unescape(re.sub(r"<[^>]+>", " ", html))).strip()


def _open_upstox(monkeypatch) -> None:
    uf.as_if_read(monkeypatch)


def _fakes(him) -> None:
    him.app.state.kite_transport = kf.FakeKite(kf.SAME_DAY_AS_KITE)
    him.app.state.upstox_transport = uf.FakeUpstox(uf.SAME_DAY_AS_UPSTOX)
    him.app.state.fyers_transport = ff.FakeFyers(ff.SAME_DAY_AS_FYERS)
    him.app.state.groww_transport = FakeGroww(RELIANCE_ORDERS, RELIANCE_TRADES)


def _press(him, key: str, **changed):
    """Press the page's button with the form filled, and nothing else: there is no tick."""
    data = {"csrf_token": token_for(him), **GOOD_FORM[key], **changed}
    return him.post(f"/connect/{key}", data=data, follow_redirects=False)


def _trader(sess) -> m.Trader:
    return sess.scalars(select(m.Trader).where(m.Trader.login_id == RIKK)).one()


def _grants(engine) -> list[tuple[bool, str, str]]:
    with make_session(engine) as sess:
        rows = sess.scalars(
            select(m.ConsentEvent)
            .where(
                m.ConsentEvent.trader_id == _trader(sess).id,
                m.ConsentEvent.purpose == s.ConsentPurpose.BROKER_PULL,
            )
            .order_by(m.ConsentEvent.id)
        ).all()
        return [(r.granted, r.scope, r.terms_version) for r in rows]


def _form(html: str) -> str:
    found = re.search(r'<form class="connect-frame__form".*?</form>', html, re.DOTALL)
    assert found, "the page carries the frame's form"
    return found.group(0)


def _go(page: str) -> str:
    """Where the Authorize card takes him by itself: the broker's sign-in page."""
    found = re.search(r'<meta http-equiv="refresh" content="1;url=([^"]+)">', page)
    assert found, "the Authorize card moves on to the broker's page"
    return html_lib.unescape(found.group(1))


# ---------- gate 1: one template, from the registry ----------


@pytest.mark.parametrize("key", FOUR)
def test_each_connect_page_renders_through_the_frame(client, monkeypatch, key):
    _open_upstox(monkeypatch)
    page = client.get(f"/connect/{key}")
    assert page.status_code == 200
    html = cf.main_of(page.text)
    assert 'class="connect-frame"' in html
    assert 'class="card card--white connect-frame__card"' in html
    assert '<aside class="guide connect-frame__panel"' in html
    assert f"How to connect {NAME[key]}" in cf.said(html)
    assert f"connect-{key}__" not in html and "connect-app__" not in html


@pytest.mark.parametrize("key", FOUR)
def test_each_brokers_own_template_is_gone(key):
    assert not (TEMPLATES / "connect" / f"{key}.html").exists(), key


def test_fyers_is_an_entry_in_the_connect_registry():
    assert "fyers" in cf.registry_keys()
    g = cf.connect_guides.BY_BROKER["fyers"]
    assert g.how == cf.connect_guides.OAUTH
    assert g.redirect_path == "/connect/fyers/callback"


# ---------- gate 2: no tick; pressing is the agreement, recorded per broker ----------


@pytest.mark.parametrize("key", FOUR)
def test_no_page_has_a_tick_and_each_states_what_pressing_agrees_to(client, monkeypatch, key):
    _open_upstox(monkeypatch)
    html = client.get(f"/connect/{key}").text
    assert 'type="checkbox"' not in html and 'name="agree"' not in html
    form = _form(html)
    statement = re.search(r'<p class="body-small connect-broker__agreement">(.*?)</p>', form)
    assert statement and cf.said(statement.group(1)) == AGREEMENT[key]
    assert "Tick the box" not in cf.said(html)


@pytest.mark.parametrize("key", FOUR)
def test_pressing_connect_without_a_tick_records_his_grant_on_the_text_in_force(
    client, engine, monkeypatch, key
):
    _open_upstox(monkeypatch)
    _fakes(client)
    answer = _press(client, key)
    assert answer.status_code == 303, _text(answer.text)[:300]
    assert _grants(engine) == [(True, "v1", "broker-3.1")]
    with make_session(engine) as sess:
        assert bc.has_grant_in_force(sess, _trader(sess), key)


@pytest.mark.parametrize("key", FOUR)
def test_a_grant_in_force_is_not_recorded_again(client, engine, monkeypatch, key):
    _open_upstox(monkeypatch)
    _fakes(client)
    with make_session(engine) as sess:
        bc.grant(sess, _trader(sess))
        sess.commit()
    assert _press(client, key).status_code == 303
    assert len(_grants(engine)) == 1


@pytest.mark.parametrize("key", FOUR)
def test_after_a_withdrawal_for_this_broker_alone_pressing_records_a_new_grant(
    client, engine, monkeypatch, key
):
    """Recorded per broker: a withdrawal for this broker alone means his next press agrees anew,
    while one for another broker leaves this broker's grant standing."""
    _open_upstox(monkeypatch)
    _fakes(client)
    with make_session(engine) as sess:
        trader = _trader(sess)
        bc.grant(sess, trader)
        for broker in (key, "dhan"):
            sess.add(
                m.ConsentEvent(
                    trader_id=trader.id,
                    purpose=s.ConsentPurpose.BROKER_PULL,
                    scope=bc.broker_scope(broker),
                    terms_version="broker-3.1",
                    granted=False,
                    at=datetime.now(UTC),
                    method="web",
                    wording_shown="[withdrawn] made up",
                )
            )
        sess.commit()
        assert not bc.has_grant_in_force(sess, trader, key)
    assert _press(client, key).status_code == 303
    assert _grants(engine)[-1] == (True, "v1", "broker-3.1")
    with make_session(engine) as sess:
        assert bc.has_grant_in_force(sess, _trader(sess), key)


# ---------- gate 3: the registry's fields, redirect box and client-ID check; steps 2 and 3 ----------


@pytest.mark.parametrize("key", FOUR)
def test_the_fields_and_the_redirect_box_are_the_registrys(client, monkeypatch, key):
    _open_upstox(monkeypatch)
    html = client.get(f"/connect/{key}").text
    assert list(cf.inputs(_form(html))) == FIELDS[key]
    redirect = re.search(r'<div class="connect-frame__redirect">(.*?)</div>', html, re.DOTALL)
    if key in OAUTH:
        assert redirect, key
        assert f"http://testserver/connect/{key}/callback" in cf.said(redirect.group(1))
    else:
        assert redirect is None and "/callback" not in html


@pytest.mark.parametrize("key", FOUR)
def test_a_client_id_that_is_not_one_is_refused_in_the_registrys_words(
    client, engine, monkeypatch, key
):
    _open_upstox(monkeypatch)
    _fakes(client)
    answer = _press(client, key, **{ID_FIELD[key]: "a b"})
    assert answer.status_code == 400
    assert BAD_ID[key] in _text(answer.text)
    assert _grants(engine) == [], "a refused press records no agreement"
    with make_session(engine) as sess:
        assert sess.scalars(select(m.BrokerApp)).first() is None


@pytest.mark.parametrize("key", OAUTH)
def test_a_sign_in_broker_goes_to_step_2_authorize_then_step_3_syncing(
    client, engine, monkeypatch, key
):
    _open_upstox(monkeypatch)
    _fakes(client)
    started = _press(client, key)
    assert started.headers["location"] == f"/connect/{key}/authorize"
    card = client.get(started.headers["location"])
    assert card.status_code == 200
    assert f"Sending you to {NAME[key]}" in cf.said(card.text)
    login = _go(card.text)
    assert login.startswith(LOGIN[key] + "?")
    for secret in SECRETS:
        assert secret not in login and secret not in card.text
    query = parse_qs(urlparse(login).query)
    if key == "zerodha":
        state = parse_qs(query["redirect_params"][0])["state"][0]
        params = {"request_token": "madeuprequesttoken", "status": "success", "state": state}
    elif key == "upstox":
        params = {"code": uf.CODE, "state": query["state"][0]}
    else:
        params = {"s": "ok", "code": "200", "auth_code": ff.AUTH_CODE, "state": query["state"][0]}
    back = client.get(f"/connect/{key}/callback", params=params, follow_redirects=False)
    assert back.status_code == 303 and back.headers["location"] == f"/connect/{key}/sync"
    with make_session(engine) as sess:
        assert bc.kept(sess, _trader(sess), key)


@pytest.mark.parametrize("key", OAUTH)
def test_a_sign_in_that_comes_back_with_another_state_is_lost_and_keeps_nothing(
    client, engine, monkeypatch, key
):
    _open_upstox(monkeypatch)
    _fakes(client)
    _press(client, key)
    params = {"state": "not-his", "code": uf.CODE, "auth_code": ff.AUTH_CODE, "status": "success"}
    params["request_token"] = "madeuprequesttoken"
    back = client.get(f"/connect/{key}/callback", params=params, follow_redirects=False)
    assert back.status_code == 400
    assert "This sign-in was lost" in cf.said(back.text)
    with make_session(engine) as sess:
        assert not bc.kept(sess, _trader(sess), key)


def test_a_groww_connect_goes_on_to_step_3_syncing(client, engine):
    _fakes(client)
    answer = _press(client, "groww")
    assert answer.status_code == 303 and answer.headers["location"] == "/connect/groww/sync"


# ---------- gate 5: Upstox stays closed until its map is verified ----------


def test_upstox_closed_says_so_with_no_form_and_refuses_a_press(client, engine):
    page = client.get("/connect/upstox")
    assert page.status_code == 200
    text = cf.said(page.text)
    assert "Connecting Upstox isn't open yet: Scope can't read Upstox's trades today." in text
    assert "connect-frame__form" not in page.text
    _fakes(client)
    assert _press(client, "upstox").status_code == 403
    assert _grants(engine) == []
    with make_session(engine) as sess:
        assert sess.scalars(select(m.BrokerApp)).first() is None


# ---------- gates 6 and 7: Fyers' Sync now and disconnect; the callbacks in FLOWS ----------


def test_fyers_has_the_shared_sync_now_and_disconnect_routes(client, engine):
    from services.production.api import routes_broker_account as ra

    assert "fyers" in ra.SYNC
    ask = client.get("/connect/fyers/disconnect")
    assert ask.status_code == 200
    assert "Disconnect Fyers? Your trades stay. Scope stops fetching." in cf.said(ask.text)
    assert 'action="/connect/fyers/disconnect"' in ask.text
    fetch = client.post(
        "/connect/fyers/fetch", data={"csrf_token": token_for(client)}, follow_redirects=False
    )
    assert fetch.status_code == 303, "Fetch now has a route"


@pytest.mark.parametrize("key", OAUTH)
def test_each_sign_in_broker_is_in_the_sync_registry_with_its_sign_in(key):
    from services.production.api import connect_sync

    assert key in connect_sync.FLOWS
    assert connect_sync.FLOWS[key].login_url is not None


def test_groww_is_in_the_sync_registry_without_a_sign_in():
    from services.production.api import connect_sync

    assert "groww" in connect_sync.FLOWS
    assert connect_sync.FLOWS["groww"].login_url is None


# ---------- negative space ----------


@pytest.mark.parametrize("key", FOUR)
def test_a_refused_page_never_carries_what_he_pasted(client, monkeypatch, key):
    _open_upstox(monkeypatch)
    _fakes(client)
    answer = _press(client, key, **{ID_FIELD[key]: "a b"})
    for secret in SECRETS:
        assert secret not in answer.text


def test_the_fyers_frame_says_nothing_of_another_broker():
    text = cf.said(cf.render_frame("fyers"))
    for other in cf.registry_keys():
        if other != "fyers":
            assert NAME.get(other, other.title()) not in text, other
