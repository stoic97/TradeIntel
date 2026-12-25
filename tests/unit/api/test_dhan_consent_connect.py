"""TICKET-1465: connect Dhan with his own API key, through Dhan's consent sign-in.

Gate 1: on Connect Dhan, a second way. He pastes his Dhan API key and secret once, with the
Redirect URL set to Scope's callback, which the guide gives him to copy. Scope calls Dhan's
``generate-consent`` and sends him to Dhan's consent login; Dhan's redirect back with
``tokenId`` is exchanged on Scope's server (``consumeApp-consent``) for the access token. He
never sees or pastes a token.
Gate 2: the key, the secret and the token are kept encrypted and never appear in a page, a log
or an error. A wrong key or secret, a refused consent and an expired ``tokenId`` each get their
own plain message.
Gate 3: when the 24-hour token ends, "Connect Dhan again" sends him to Dhan's consent login with
the kept key: one sign-in, no pasting.
Gate 4: the guide says Dhan's consent login asks for his TOTP, set up once under DhanHQ Trading
APIs, Set-up TOTP. The Access Token way stays the first one shown.

The consent in force (3.1) does not say Scope keeps Dhan's app key and secret, so the API key
way stays closed until version 3.2, which says so, is switched on. Tests that walk the way
switch it on for the test (``switched_on``), as the switch-on will.

Every key, secret, consent id, token id and token is made up. No live call is made: a fake
transport stands in for Dhan's auth host (tests/helpers/dhan_fake.py).
"""

from __future__ import annotations

import html as html_lib
import logging
import re
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlsplit

import pytest
from sqlalchemy import select

from services.production.accounts import broker_connection as bc
from services.production.accounts import consent as cs
from services.production.accounts import dhan_client as dc
from services.production.api import connect_guides
from services.production.db import models as m
from services.production.db.session import make_session
from tests.helpers import worlds
from tests.helpers.dhan_fake import (
    APP_KEY,
    APP_SECRET,
    AUTH_BASE,
    CONSENT_APP_ID,
    TOKEN_ID,
    FakeDhanAuth,
    made_up_token,
)
from tests.helpers.form_token import token_for

RIKK = worlds.LOGIN_ID
CLIENT_ID = "1000000001"
CALLBACK = "http://testserver/connect/dhan/callback"
CONSENT_LOGIN = f"{AUTH_BASE}/login/consentApp-login?consentAppId={CONSENT_APP_ID}"


@pytest.fixture()
def switched_on(monkeypatch):
    """Version 3.2, which says Scope keeps Dhan's app key and secret, made the text in force."""
    monkeypatch.setattr(cs, "BROKER_PULL", cs.BROKER_PULL_V3_2)


def _text(page: str) -> str:
    return re.sub(r"\s+", " ", html_lib.unescape(re.sub(r"<[^>]+>", " ", page))).strip()


def _auth(client, **script) -> FakeDhanAuth:
    fake = FakeDhanAuth(**script)
    client.app.state.dhan_auth_transport = fake
    return fake


def _start(him, *, client_id=CLIENT_ID, api_key=APP_KEY, api_secret=APP_SECRET):
    data = {
        "csrf_token": token_for(him),
        "client_id": client_id,
        "api_key": api_key,
        "api_secret": api_secret,
    }
    return him.post("/connect/dhan/api-key", data=data, follow_redirects=False)


def _back(him, **params):
    query = "&".join(f"{k}={v}" for k, v in params.items())
    return him.get(f"/connect/dhan/callback?{query}", follow_redirects=False)


def _app_row(engine) -> m.BrokerApp | None:
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader).where(m.Trader.login_id == RIKK)).one()
        return sess.scalars(
            select(m.BrokerApp).where(
                m.BrokerApp.trader_id == trader.id, m.BrokerApp.broker == "dhan"
            )
        ).first()


def _key_row(engine) -> m.BrokerConnection | None:
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader).where(m.Trader.login_id == RIKK)).one()
        return sess.scalars(
            select(m.BrokerConnection).where(
                m.BrokerConnection.trader_id == trader.id, m.BrokerConnection.broker == "dhan"
            )
        ).first()


# ---------- the client: Dhan's two consent calls, and nothing else on its auth host ----------


def test_generate_consent_posts_the_client_id_with_the_app_in_headers_only():
    fake = FakeDhanAuth()
    consent = dc.DhanConsent(APP_KEY, APP_SECRET, transport=fake)
    assert consent.generate(CLIENT_ID) == CONSENT_APP_ID
    ((method, url, headers),) = fake.calls
    assert method == "POST"
    assert url == f"{AUTH_BASE}/app/generate-consent?client_id={CLIENT_ID}"
    assert headers["app_id"] == APP_KEY and headers["app_secret"] == APP_SECRET
    assert APP_SECRET not in url and APP_KEY not in url


def test_the_consent_login_is_dhans_own_page_with_the_consent_id():
    assert dc.consent_login_url(CONSENT_APP_ID) == CONSENT_LOGIN


def test_consume_exchanges_the_token_id_for_the_days_token_and_its_account():
    # The token's own exp is later than Dhan's expiryTime: the earlier of the two is kept.
    token = made_up_token(CLIENT_ID, datetime(2026, 12, 27, 12, 0, tzinfo=UTC))
    fake = FakeDhanAuth(token=token, expiry="2026-12-26T18:00:00")
    got = dc.DhanConsent(APP_KEY, APP_SECRET, transport=fake).consume(TOKEN_ID)
    ((method, url, headers),) = fake.calls
    assert method == "GET"
    assert url == f"{AUTH_BASE}/app/consumeApp-consent?tokenId={TOKEN_ID}"
    assert headers["app_id"] == APP_KEY and headers["app_secret"] == APP_SECRET
    assert got.access_token == token and got.client_id == CLIENT_ID
    # Dhan's expiryTime carries no zone; it is India time, 18:00 IST is 12:30 UTC.
    assert got.expires_at == datetime(2026, 12, 26, 12, 30, tzinfo=UTC)


@pytest.mark.parametrize("status", [400, 401, 403])
def test_a_wrong_key_or_secret_is_its_own_refusal_and_carries_no_secret(status):
    fake = FakeDhanAuth(generate_status=status)
    with pytest.raises(dc.AppRejected) as refused:
        dc.DhanConsent(APP_KEY, APP_SECRET, transport=fake).generate(CLIENT_ID)
    for secret in (APP_KEY, APP_SECRET):
        assert secret not in str(refused.value) and secret not in repr(refused.value)


@pytest.mark.parametrize("status", [400, 401, 403, 404])
def test_an_expired_token_id_is_its_own_refusal(status):
    fake = FakeDhanAuth(consume_status=status)
    with pytest.raises(dc.ConsentExpired) as refused:
        dc.DhanConsent(APP_KEY, APP_SECRET, transport=fake).consume(TOKEN_ID)
    assert APP_SECRET not in str(refused.value) and TOKEN_ID not in str(refused.value)


@pytest.mark.parametrize("status", [500, 502, 429])
def test_any_other_answer_is_dhan_being_unavailable(status):
    fake = FakeDhanAuth(generate_status=status, consume_status=status)
    consent = dc.DhanConsent(APP_KEY, APP_SECRET, transport=fake)
    with pytest.raises(dc.DhanUnavailable):
        consent.generate(CLIENT_ID)
    with pytest.raises(dc.DhanUnavailable):
        consent.consume(TOKEN_ID)


def test_a_transport_that_breaks_is_dhan_being_unavailable_without_the_secret():
    def broken(method, url, headers, timeout):
        raise OSError(f"refused {headers}")

    with pytest.raises(dc.DhanUnavailable) as failed:
        dc.DhanConsent(APP_KEY, APP_SECRET, transport=broken).generate(CLIENT_ID)
    assert APP_SECRET not in str(failed.value)


@pytest.mark.parametrize(
    "method,path",
    [
        ("GET", "/app/generate-consent"),
        ("POST", "/app/consumeApp-consent"),
        ("POST", "/v2/orders"),
        ("POST", "/app/generate-consent/../orders"),
        ("DELETE", "/app/consumeApp-consent"),
    ],
)
def test_any_other_call_on_dhans_auth_host_is_refused_before_it_is_sent(method, path):
    fake = FakeDhanAuth()
    with pytest.raises(dc.NotAllowed):
        dc.DhanConsent(APP_KEY, APP_SECRET, transport=fake)._send(method, path, {})
    assert fake.calls == []


def test_the_consent_client_never_shows_its_key_or_secret():
    consent = dc.DhanConsent(APP_KEY, APP_SECRET, transport=FakeDhanAuth())
    for shown in (repr(consent), str(consent)):
        assert APP_KEY not in shown and APP_SECRET not in shown


# ---------- the consent: 3.2 names Dhan where Scope keeps an app's key and secret ----------


def test_version_3_2_names_dhan_in_the_app_sentence_and_waits_for_switch_on():
    v = cs.BROKER_PULL_V3_2
    assert v.reviewed is False
    assert cs.BROKER_PULL.version == "broker-3.1", "3.1 stays in force until switch-on"
    assert (
        "For Zerodha, Upstox and Fyers, and for Dhan when you connect it with your own API key, "
        "we also keep the key and secret of the app you make there" in v.what_we_fetch
    )
    assert v.keeps_app("dhan") and not cs.BROKER_PULL.keeps_app("dhan")
    assert cs.broker_text(v.version) is v


def test_version_3_2_changes_only_the_app_sentence_and_dhans_key_line():
    v, old = cs.BROKER_PULL_V3_2, cs.BROKER_PULL
    assert v.what_we_fetch == old.what_we_fetch.replace(
        "For Zerodha, Upstox and Fyers we",
        "For Zerodha, Upstox and Fyers, and for Dhan when you connect it with your own API key, we",
    )
    dhan = next(b for b in v.brokers if b.key == "dhan")
    assert dhan.key_life == (
        "Dhan: your key lasts until the time Dhan gives when you make it, about a day. When it "
        "ends, you make a new one on Dhan and paste it here, or, if you connected with your own "
        "API key, you sign in at Dhan again."
    )
    others = [b for b in v.brokers if b.key != "dhan"]
    assert others == [b for b in old.brokers if b.key != "dhan"]
    assert (v.promise, v.how_often, v.how_to_stop) == (old.promise, old.how_often, old.how_to_stop)


def test_no_dhan_app_is_kept_on_a_grant_whose_words_dont_say_so(client, engine):
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader).where(m.Trader.login_id == RIKK)).one()
        bc.grant(sess, trader)  # on 3.1, in force
        with pytest.raises(bc.NoConsentInForce):
            bc.store_app(
                sess, trader, "dhan", CLIENT_ID, APP_KEY, APP_SECRET,
                client.app.state.settings.file_key,
            )  # fmt: skip


# ---------- gate 4: the page, the guide, and the way closed until switch-on ----------


def test_the_access_token_way_stays_first_and_closed_api_key_way_points_to_the_upload(client):
    page = client.get("/connect/dhan")
    text = _text(page.text)
    assert 'name="token" type="password"' in page.text
    assert 'href="/connect/dhan/api-key"' not in page.text
    assert "Upload your Global Transactions file for now" in text


def test_the_api_key_page_says_it_is_not_open_before_switch_on(client):
    _auth(client)
    page = client.get("/connect/dhan/api-key")
    assert page.status_code == 200
    text = _text(page.text)
    assert "Connecting Dhan with your own API key isn't open yet." in text
    assert 'name="api_secret"' not in page.text


def test_a_start_before_switch_on_sends_nothing_and_keeps_nothing(client, engine):
    fake = _auth(client)
    answer = _start(client)
    assert answer.status_code == 403
    assert fake.calls == [] and _app_row(engine) is None


def test_switched_on_the_token_page_offers_the_api_key_way_second(client, switched_on):
    page = client.get("/connect/dhan")
    assert 'name="token" type="password"' in page.text
    at_token = page.text.index('name="token"')
    at_link = page.text.index('href="/connect/dhan/api-key"')
    assert at_token < at_link, "the Access Token way is the first one shown"
    assert "Made an API key on Dhan instead?" in _text(page.text)


def test_the_api_key_page_gives_the_callback_to_copy_and_asks_key_and_secret(client, switched_on):
    page = client.get("/connect/dhan/api-key")
    assert page.status_code == 200
    text = _text(page.text)
    assert CALLBACK in page.text
    assert "Redirect URL for your Dhan app" in text
    assert 'name="api_key"' in page.text
    assert 'name="api_secret" type="password"' in page.text
    assert 'name="client_id"' in page.text
    assert 'name="token"' not in page.text, "he never pastes a token on this way"
    assert "Continue to Dhan" in text


def test_the_api_key_guide_says_dhan_asks_for_his_totp_set_up_once():
    guide = connect_guides.DHAN_API_KEY
    words = " ".join(f"{s.title} {s.body}" for s in guide.steps)
    assert "Set-up TOTP" in words and "DhanHQ Trading APIs" in words
    assert "Dhan's sign-in asks for the TOTP code" in words
    labels = [b.label for s in guide.steps for b in s.boxed]
    assert "Redirect URL" in labels
    assert connect_guides.BY_BROKER["dhan"].how == connect_guides.TOKEN


# ---------- gate 1: the way end to end ----------


def test_a_start_checks_the_key_with_dhan_keeps_the_app_encrypted_and_sends_him_to_dhan(
    client, engine, switched_on
):
    fake = _auth(client)
    answer = _start(client)
    assert answer.status_code == 303
    assert answer.headers["location"] == CONSENT_LOGIN
    assert [c[0] for c in fake.calls] == ["POST"]
    row = _app_row(engine)
    assert row is not None and row.client_id == CLIENT_ID
    assert APP_KEY not in row.key_ciphertext and APP_SECRET not in row.secret_ciphertext


def test_back_from_dhan_the_token_id_becomes_the_kept_key_and_the_sync_starts(
    client, engine, switched_on
):
    exp = datetime.now(UTC).replace(microsecond=0) + timedelta(hours=23)
    token = made_up_token(CLIENT_ID, exp)
    fake = _auth(client, token=token)
    _start(client)
    answer = _back(client, tokenId=TOKEN_ID)
    assert answer.status_code == 303 and answer.headers["location"] == "/connect/dhan/sync"
    assert fake.calls[-1][1] == f"{AUTH_BASE}/app/consumeApp-consent?tokenId={TOKEN_ID}"
    row = _key_row(engine)
    assert row is not None and row.account == CLIENT_ID and row.key_expires_at == exp
    assert token not in row.token_ciphertext
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader).where(m.Trader.login_id == RIKK)).one()
        file_key = client.app.state.settings.file_key
        assert bc.key_for_fetch(sess, trader, "dhan", file_key) == token


def test_a_token_id_is_taken_once(client, engine, switched_on):
    fake = _auth(client)
    _start(client)
    _back(client, tokenId=TOKEN_ID)
    consumed = len(fake.calls)
    again = _back(client, tokenId=TOKEN_ID)
    assert again.status_code == 400 and len(fake.calls) == consumed


# ---------- CSRF: a return from Dhan counts only in the session that started it ----------


def test_a_return_no_sign_in_of_this_session_started_is_lost_and_nothing_is_asked(
    client, engine, switched_on
):
    fake = _auth(client)
    answer = _back(client, tokenId=TOKEN_ID)
    assert answer.status_code == 400
    assert "This sign-in was lost" in _text(answer.text)
    assert fake.calls == [] and _key_row(engine) is None


def test_a_sign_in_started_in_another_session_does_not_finish_in_this_one(
    client, engine, switched_on
):
    fake = _auth(client)
    _start(client)
    pending = {k: v for k, v in client.cookies.items() if k != "scope_session"}
    other = worlds.log_in(client.app, RIKK)
    for name, value in pending.items():
        other.cookies.set(name, value)
    consumed = len(fake.calls)
    answer = _back(other, tokenId=TOKEN_ID)
    assert answer.status_code == 400 and len(fake.calls) == consumed
    assert _key_row(engine) is None


# ---------- gate 2: each refusal its own words, and nothing secret anywhere ----------


def test_a_wrong_key_or_secret_says_so_and_keeps_nothing(client, engine, switched_on):
    _auth(client, generate_status=401)
    answer = _start(client)
    assert answer.status_code == 400
    text = _text(answer.text)
    assert "Dhan didn't accept that API key and secret." in text
    assert APP_KEY not in answer.text and APP_SECRET not in answer.text
    assert _app_row(engine) is None


def test_a_refused_consent_says_so(client, engine, switched_on):
    _auth(client)
    _start(client)
    answer = _back(client, status="denied")
    assert answer.status_code == 400
    assert "You didn't give Scope access on Dhan's page, so nothing was kept." in _text(answer.text)
    assert _key_row(engine) is None


def test_an_expired_token_id_says_so(client, engine, switched_on):
    _auth(client, consume_status=400)
    _start(client)
    answer = _back(client, tokenId=TOKEN_ID)
    assert answer.status_code == 400
    assert "That Dhan sign-in had already ended, so nothing was kept." in _text(answer.text)
    assert _key_row(engine) is None


def test_another_dhan_account_signing_in_keeps_nothing(client, engine, switched_on):
    _auth(client, signed="1000000999")
    _start(client)
    answer = _back(client, tokenId=TOKEN_ID)
    assert answer.status_code == 400
    assert "ending 0999" in _text(answer.text)
    assert _key_row(engine) is None and _app_row(engine) is None


def test_no_key_secret_or_token_reaches_a_page_or_a_log(client, engine, switched_on, caplog):
    token = made_up_token(CLIENT_ID)
    _auth(client, token=token)
    caplog.set_level(logging.DEBUG)
    pages = [client.get("/connect/dhan/api-key").text]
    started = _start(client)
    pages.append(started.text + started.headers.get("location", ""))
    pages.append(_back(client, tokenId=TOKEN_ID).text)
    pages.append(client.get("/connect/dhan").text)
    for secret in (APP_KEY, APP_SECRET, token):
        assert all(secret not in p for p in pages)
        assert secret not in caplog.text


# ---------- gate 3: connect again is one Dhan sign-in with the kept key ----------


def _connected_then_lapsed(client, engine):
    _auth(client)
    _start(client)
    _back(client, tokenId=TOKEN_ID)
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader).where(m.Trader.login_id == RIKK)).one()
        bc.lapse(sess, trader, "dhan")
        sess.commit()


def test_connect_dhan_again_is_one_button_to_dhans_sign_in(client, engine, switched_on):
    _connected_then_lapsed(client, engine)
    page = client.get("/connect/dhan?again=1")
    text = _text(page.text)
    assert "Sign in on Dhan again" in text
    assert 'action="/connect/dhan/sign-in"' in page.text
    assert 'name="token"' not in page.text and 'name="api_secret"' not in page.text


def test_signing_in_again_asks_dhan_with_the_kept_key_and_sends_him_there(
    client, engine, switched_on
):
    _connected_then_lapsed(client, engine)
    fake = _auth(client, consent_app_ids=("made-up-consent-app-0002",))
    answer = client.post(
        "/connect/dhan/sign-in", data={"csrf_token": token_for(client)}, follow_redirects=False
    )
    assert answer.status_code == 303
    location = answer.headers["location"]
    assert urlsplit(location).path == "/login/consentApp-login"
    assert parse_qs(urlsplit(location).query) == {"consentAppId": ["made-up-consent-app-0002"]}
    ((method, url, headers),) = fake.calls
    assert method == "POST" and headers["app_secret"] == APP_SECRET
    back = _back(client, tokenId=TOKEN_ID)
    assert back.headers["location"] == "/connect/dhan/sync"


def test_disconnect_deletes_the_kept_app_and_says_so(client, engine, switched_on):
    _auth(client)
    _start(client)
    _back(client, tokenId=TOKEN_ID)
    answer = client.post("/connect/dhan/disconnect", data={"csrf_token": token_for(client)})
    assert answer.status_code == 200
    assert _app_row(engine) is None and _key_row(engine) is None
    assert "your API key and secret" in _text(answer.text)
