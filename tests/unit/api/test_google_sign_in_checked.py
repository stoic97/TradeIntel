"""Continue with Google, per the ruling on 1343 of 25 Dec 2026: optional, beside the login id.

* The login-id path stays first on sign-up and sign-in; Google's button comes after it.
* The ID token's RS256 signature is checked against Google's own key set (JWKS), as well as its
  issuer, audience, expiry and nonce. A token Google didn't sign signs no one in.
* A trader who signs up with Google has no password and is never asked for one. His Google
  email is his recovery email, confirmed, with no email sent to confirm it.
* Disconnecting Google is refused until he has set a password; the account page lets a
  Google-only account set one, and then Google can go.
* The client id and secret come from the environment only, never reach a page or a log line.
* A new consent version names what Google learns and what Scope keeps, a draft until switch-on.

Google is faked (``tests.helpers.google_sign_in``): nothing here reaches Google.
"""

from __future__ import annotations

import dataclasses
import html
import logging

import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from sqlalchemy import select

from services.production.accounts import auth
from services.production.accounts import consent as cs
from services.production.accounts import google_sign_in as gs
from services.production.db import models as m
from services.production.db.session import make_session
from tests.helpers import worlds
from tests.helpers.form_token import token_for
from tests.helpers.google_sign_in import (
    CLIENT_ID,
    CLIENT_SECRET,
    EMAIL,
    KEYS_URL,
    FakeGoogle,
    come_back,
    google_on,
    jwk,
)
from tests.helpers.password_reset import FakeResend, mail_on

NEW_PASSWORD = "a-long-enough-password"


def _sign_up(visitor, login_id: str = "gtrader"):
    assert come_back(visitor).headers["location"] == "/auth/google/login-id"
    made = visitor.post(
        "/auth/google/login-id",
        data={"login_id": login_id, "csrf_token": token_for(visitor)},
        follow_redirects=False,
    )
    assert made.status_code == 303, made.text
    return visitor


def _trader(engine, login_id: str = "gtrader") -> m.Trader:
    with make_session(engine) as sess:
        return sess.scalars(select(m.Trader).where(m.Trader.login_id == login_id)).one()


def _recovery(engine, trader_id: int) -> m.RecoveryEmail | None:
    with make_session(engine) as sess:
        return sess.scalars(
            select(m.RecoveryEmail).where(m.RecoveryEmail.trader_id == trader_id)
        ).first()


def _links(engine) -> int:
    with make_session(engine) as sess:
        return len(sess.scalars(select(m.GoogleSignIn)).all())


# ---------- 1. the login-id path stays first


@pytest.mark.parametrize(
    ("path", "form"),
    [("/login", '<form method="post" action="/login">'), ("/signup", 'action="/signup"')],
)
def test_the_login_id_form_comes_before_the_google_button(engine, path, form):
    page = google_on(worlds.signed_out()).get(path).text
    assert form in page and "Continue with Google" in page
    assert page.index(form) < page.index("Continue with Google")


def test_sign_up_says_what_google_learns_beside_the_button(engine):
    page = google_on(worlds.signed_out()).get("/signup").text
    assert (
        "Or sign up with Google. Google learns that you use Scope; Scope keeps your Google "
        "email and nothing else from Google." in page
    )


# ---------- 2. the ID token's signature, against Google's key set


def test_a_token_signed_by_googles_key_signs_in_and_the_keys_come_from_google(engine):
    google = FakeGoogle()
    visitor = google_on(worlds.signed_out(), google)
    assert come_back(visitor).headers["location"] == "/auth/google/login-id"
    assert google.key_fetches == 1


def test_a_token_signed_by_another_key_signs_no_one_in(engine):
    google = FakeGoogle()
    google.signed_with = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    visitor = google_on(worlds.signed_out(), google)
    back = come_back(visitor)
    assert back.status_code == 400 and "Google sign-in didn't finish." in html.unescape(back.text)
    assert _links(engine) == 0


@pytest.mark.parametrize("alg", ["none", "HS256"])
def test_a_token_not_signed_rs256_signs_no_one_in(engine, alg):
    google = FakeGoogle()
    google.alg = alg
    back = come_back(google_on(worlds.signed_out(), google))
    assert back.status_code == 400


def test_a_token_with_a_key_id_google_never_published_signs_no_one_in(engine):
    google = FakeGoogle()
    google.kid = "a-kid-google-never-published"
    back = come_back(google_on(worlds.signed_out(), google))
    assert back.status_code == 400


def test_a_token_whose_claims_were_changed_after_signing_signs_no_one_in():
    from tests.helpers.google_sign_in import id_token

    good = id_token({"sub": "1", "aud": CLIENT_ID})
    head, _, signature = good.split(".")
    forged = id_token({"sub": "2", "aud": CLIENT_ID}).split(".")[1]
    keys = gs.GoogleKeys()
    with pytest.raises(gs.SignInRefused):
        keys.verify(f"{head}.{forged}.{signature}", transport=FakeGoogle())


def test_the_key_set_is_kept_between_sign_ins(engine):
    google = FakeGoogle()
    visitor = google_on(worlds.signed_out(), google)
    come_back(visitor)
    visitor.cookies.clear()
    come_back(visitor)
    assert google.key_fetches == 1


def test_a_new_key_google_rotated_in_is_fetched_once(engine):
    google = FakeGoogle()
    visitor = google_on(worlds.signed_out(), google)
    come_back(visitor)
    rotated = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    google.keys = [jwk(), jwk(rotated, "rotated-key")]
    google.signed_with, google.kid = rotated, "rotated-key"
    visitor.cookies.clear()
    assert come_back(visitor).status_code == 303
    assert google.key_fetches == 2


def test_google_keys_unreachable_signs_no_one_in(engine):
    google = FakeGoogle()
    google.keys_status = 503
    back = come_back(google_on(worlds.signed_out(), google))
    assert back.status_code == 400
    assert _links(engine) == 0


def test_the_keys_address_is_googles():
    assert gs.KEYS == KEYS_URL


# ---------- 3. no password, the Google email is the recovery email, and never locked out


def test_a_google_sign_up_has_the_google_email_as_its_recovery_email_with_no_email_sent(engine):
    resend = FakeResend()
    visitor = _sign_up(google_on(mail_on(worlds.signed_out(), resend)))
    trader = _trader(engine)
    assert not auth.has_password(trader.password_hash)
    row = _recovery(engine, trader.id)
    assert row is not None and row.email == EMAIL and row.confirmed_at is not None
    assert resend.sent == []
    page = visitor.get("/account").text
    assert 'name="email"' not in page  # nothing asks him for an email


def test_connecting_google_gives_its_email_as_recovery_only_when_there_is_none(engine):
    trader = google_on(worlds.client_of(worlds.TRADER, engine))
    come_back(trader, intent="connect")
    me = _trader(engine, worlds.LOGIN_ID)
    row = _recovery(engine, me.id)
    assert row is not None and row.email == EMAIL and row.confirmed_at is not None


def test_connecting_google_keeps_a_recovery_email_he_already_has(engine):
    trader = google_on(worlds.client_of(worlds.TRADER, engine))
    me = _trader(engine, worlds.LOGIN_ID)
    with make_session(engine) as sess:
        sess.add(
            m.RecoveryEmail(trader_id=me.id, email="mine@example.com", created_at=me.created_at)
        )
        sess.commit()
    come_back(trader, intent="connect")
    assert _recovery(engine, me.id).email == "mine@example.com"


def test_a_google_only_account_is_told_to_set_a_password_before_disconnecting(engine):
    visitor = _sign_up(google_on(worlds.signed_out()))
    page = visitor.get("/account").text
    assert "/account/google/disconnect" not in page
    assert 'action="/account/google/password"' in page
    tried = visitor.post("/account/google/disconnect", data={"csrf_token": token_for(visitor)})
    assert tried.status_code == 400
    assert "Set a password first, so you can still sign in without Google." in tried.text
    assert _links(engine) == 1


def test_a_google_only_account_sets_a_password_stays_signed_in_and_can_then_disconnect(engine):
    visitor = _sign_up(google_on(worlds.signed_out()))
    done = visitor.post(
        "/account/google/password",
        data={"password": NEW_PASSWORD, "csrf_token": token_for(visitor)},
        follow_redirects=False,
    )
    assert done.status_code == 303 and done.headers["location"] == "/account#google"
    assert auth.verify_password(_trader(engine).password_hash, NEW_PASSWORD)
    page = visitor.get("/account").text
    assert "signed in as gtrader</p>" in page
    assert "/account/google/disconnect" in page

    gone = visitor.post("/account/google/disconnect", data={"csrf_token": token_for(visitor)})
    assert gone.status_code == 200 and _links(engine) == 0

    again = worlds.signed_out()
    again.app = visitor.app
    signed = again.post(
        "/login",
        data={"login_id": "gtrader", "password": NEW_PASSWORD, "csrf_token": token_for(again)},
        follow_redirects=False,
    )
    assert signed.status_code == 303


def test_setting_a_password_refuses_a_short_one(engine):
    visitor = _sign_up(google_on(worlds.signed_out()))
    short = visitor.post(
        "/account/google/password",
        data={"password": "short", "csrf_token": token_for(visitor)},
        follow_redirects=False,
    )
    assert short.status_code == 400 and "at least 12 characters" in short.text
    assert not auth.has_password(_trader(engine).password_hash)


def test_setting_a_password_needs_the_form_token(engine):
    visitor = _sign_up(google_on(worlds.signed_out()))
    tried = visitor.post(
        "/account/google/password", data={"password": NEW_PASSWORD}, follow_redirects=False
    )
    assert tried.status_code == 403
    assert not auth.has_password(_trader(engine).password_hash)


def test_an_account_with_a_password_cannot_use_the_set_a_password_form(engine):
    trader = google_on(worlds.client_of(worlds.TRADER, engine))
    before = _trader(engine, worlds.LOGIN_ID).password_hash
    tried = trader.post(
        "/account/google/password",
        data={"password": NEW_PASSWORD, "csrf_token": token_for(trader)},
        follow_redirects=False,
    )
    assert tried.status_code == 400
    assert _trader(engine, worlds.LOGIN_ID).password_hash == before


def test_setting_a_password_is_off_without_the_google_client(engine):
    visitor = worlds.client_of(worlds.TRADER, engine)
    tried = visitor.post(
        "/account/google/password",
        data={"password": NEW_PASSWORD, "csrf_token": token_for(visitor)},
        follow_redirects=False,
    )
    assert tried.status_code == 404


# ---------- 4. the client's id and secret: environment only, never on a page or in the log


def test_with_the_client_missing_no_page_shows_google(engine):
    trader = worlds.client_of(worlds.TRADER, engine)
    assert 'id="google"' not in trader.get("/account").text
    visitor = worlds.signed_out()
    visitor.app.state.settings = dataclasses.replace(
        visitor.app.state.settings, google_client_secret=CLIENT_SECRET
    )
    for path in ("/login", "/signup"):
        assert "Continue with Google" not in visitor.get(path).text


def test_a_whole_google_sign_up_writes_no_secret_or_token_to_the_log(engine, caplog):
    google = FakeGoogle()
    caplog.set_level(logging.DEBUG)
    visitor = _sign_up(google_on(worlds.signed_out(), google))
    visitor.cookies.clear()
    google.signed_with = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    come_back(visitor)  # a refused one too, whose cause is logged
    # httpx's own lines are the test's browser, not the server.
    logged = "\n".join(
        record.getMessage() for record in caplog.records if not record.name.startswith("httpx")
    )
    assert "google sign-in refused" in logged
    assert CLIENT_SECRET not in logged
    assert "a-code" not in logged and EMAIL not in logged


# ---------- 5. a new consent version, a draft


def test_consent_version_4_says_what_google_learns_and_what_scope_keeps():
    draft = cs.CURRENT_V4
    assert draft.version == "4" and draft.reviewed is False
    assert (
        "If you sign in with Google, Google learns that you use Scope. We keep your Google "
        "account's id and email, for signing in and for recovery only, and nothing else from "
        "Google. If you sign up with Google, its email is your recovery email. "
    ) in draft.what_we_store
    assert "to know it's you" not in draft.what_we_store
    assert cs.version_in_force(cs.s.ConsentPurpose.DIAGNOSIS) == "2"


def test_consent_version_4_changes_only_the_google_sentence():
    v3, v4 = cs.CURRENT_V3, cs.CURRENT_V4
    for name in (
        "how_long",
        "who_can_access",
        "what_deletion_covers",
        "what_deletion_cannot_undo",
        "purposes",
    ):
        assert getattr(v4, name) == getattr(v3, name), name
    google_v3 = (
        "If you sign in with Google, we keep your Google account's id and email, to know it's "
        "you, and nothing else from Google. "
    )
    assert google_v3 in v3.what_we_store
    head, tail = v3.what_we_store.split(google_v3)
    assert v4.what_we_store.startswith(head) and v4.what_we_store.endswith(tail)


def test_a_real_account_is_refused_the_draft():
    with pytest.raises(cs.UnreviewedConsentText):
        cs.require_reviewed(cs.CURRENT_V4, development_data=False)


def test_uvicorn_writes_googles_callback_without_its_code_and_state():
    from services.production.api import request_log

    record = logging.LogRecord(
        "uvicorn.access",
        logging.INFO,
        __file__,
        0,
        '%s - "%s %s HTTP/%s" %d',
        ("127.0.0.1:5000", "GET", "/auth/google/callback?code=a-code&state=s", "1.1", 303),
        None,
    )
    assert request_log.DropSecretQueries().filter(record)
    assert record.getMessage() == '127.0.0.1:5000 - "GET /auth/google/callback HTTP/1.1" 303'
