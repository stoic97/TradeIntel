"""TICKET-1383: Continue with Google. A trader may sign up or sign in with his Google account
instead of a login id and password; the login id path stays as it is.

Google is faked here: its token endpoint is the app's ``google_transport``, answering with an ID
token built from the claims a test chooses. Nothing in this file reaches Google.

The rules the tests pin, from the ticket's gate and rikk's ruling on 1343 (22 Dec 2026):

* Off unless both the client id and the secret are set: no button, and /auth/google/* is a 404.
* An account is found by Google's account id (``sub``), never by the email.
* A Google account Scope doesn't know chooses a login id, once; the account has no password.
* Scope keeps Google's account id and email and nothing else of Google's; deletion takes them.
"""

from __future__ import annotations

import base64
import dataclasses
import json
import time
import urllib.parse

import pytest
from sqlalchemy import func, select

from services.production.accounts import auth, deletion
from services.production.accounts.file_store import FileStore
from services.production.db import models as m
from services.production.db.session import make_session
from tests.helpers import worlds
from tests.helpers.form_token import token_for

CLIENT_ID = "test-client.apps.googleusercontent.com"
CLIENT_SECRET = "test-secret-never-shown"
SUB = "109876543210987654321"
EMAIL = "a.trader@example.com"


class FakeGoogle:
    """Google's token endpoint: answers the code exchange with an ID token of these claims."""

    def __init__(self, **claims) -> None:
        self.claims = claims
        self.status = 200
        self.asked: list[dict[str, str]] = []

    def __call__(self, method, url, headers, body, timeout):
        assert method == "POST" and url == "https://oauth2.googleapis.com/token"
        self.asked.append(dict(urllib.parse.parse_qsl(body.decode())))
        if self.status != 200:
            return self.status, b'{"error": "invalid_grant"}'
        return 200, json.dumps({"id_token": id_token(self.claims), "access_token": "x"}).encode()


def id_token(claims: dict) -> str:
    def part(data: dict) -> str:
        return base64.urlsafe_b64encode(json.dumps(data).encode()).rstrip(b"=").decode()

    return f"{part({'alg': 'RS256'})}.{part(claims)}.c2lnbmF0dXJl"


def google_on(client, google: FakeGoogle | None = None):
    """The client's app with the Google client set, and Google faked."""
    state = client.app.state
    state.settings = dataclasses.replace(
        state.settings, google_client_id=CLIENT_ID, google_client_secret=CLIENT_SECRET
    )
    state.google_transport = google or FakeGoogle()
    return client


def go_to_google(client, intent: str = "sign-in") -> dict[str, str]:
    """A tap on Continue with Google: Scope's redirect to Google, read back as its query."""
    sent = client.get(f"/auth/google/start?intent={intent}", follow_redirects=False)
    assert sent.status_code == 303
    where = urllib.parse.urlsplit(sent.headers["location"])
    assert f"{where.scheme}://{where.netloc}{where.path}" == (
        "https://accounts.google.com/o/oauth2/v2/auth"
    )
    return dict(urllib.parse.parse_qsl(where.query))


def come_back(client, *, sub: str = SUB, email: str = EMAIL, verified: bool = True, **changed):
    """Google's answer for this sign-in: the callback, with the state and nonce Scope sent."""
    asked = go_to_google(client, changed.pop("intent", "sign-in"))
    claims = {
        "iss": "https://accounts.google.com",
        "aud": CLIENT_ID,
        "sub": sub,
        "email": email,
        "email_verified": verified,
        "nonce": asked["nonce"],
        "exp": int(time.time()) + 3600,
        "iat": int(time.time()),
    }
    claims.update(changed.pop("claims", {}))
    client.app.state.google_transport.claims = claims
    state = changed.pop("state", asked["state"])
    return client.get(f"/auth/google/callback?code=a-code&state={state}", follow_redirects=False)


def choose_login_id(client, login_id: str):
    return client.post(
        "/auth/google/login-id",
        data={"login_id": login_id, "csrf_token": token_for(client)},
        follow_redirects=False,
    )


def traders(engine) -> int:
    with make_session(engine) as sess:
        return sess.scalar(select(func.count()).select_from(m.Trader))


def links(engine) -> list[tuple[int, str, str]]:
    with make_session(engine) as sess:
        return [
            (row.trader_id, row.google_sub, row.email)
            for row in sess.scalars(select(m.GoogleSignIn)).all()
        ]


def a_google_account(engine, login_id: str = "gtrader"):
    """A visitor who signs up with Google and chooses ``login_id``; signed in."""
    visitor = google_on(worlds.signed_out())
    assert come_back(visitor).headers["location"] == "/auth/google/login-id"
    made = choose_login_id(visitor, login_id)
    assert made.status_code == 303, made.text
    return visitor


# ---------- 1. off unless both values are set


def test_without_the_google_client_neither_page_offers_it_and_its_routes_are_not_there(engine):
    visitor = worlds.signed_out()
    for path in ("/login", "/signup"):
        page = visitor.get(path)
        assert page.status_code == 200
        assert "Continue with Google" not in page.text
    for path in ("/auth/google/start", "/auth/google/callback", "/auth/google/login-id"):
        assert visitor.get(path, follow_redirects=False).status_code == 404


def test_with_only_the_id_set_it_stays_off(engine):
    visitor = worlds.signed_out()
    visitor.app.state.settings = dataclasses.replace(
        visitor.app.state.settings, google_client_id=CLIENT_ID
    )
    assert "Continue with Google" not in visitor.get("/login").text
    assert visitor.get("/auth/google/start", follow_redirects=False).status_code == 404


def test_with_the_client_set_sign_in_and_sign_up_offer_it(engine):
    visitor = google_on(worlds.signed_out())
    for path in ("/login", "/signup"):
        page = visitor.get(path).text
        assert "Continue with Google" in page
        assert 'href="/auth/google/start?intent=sign-in"' in page


def test_the_way_to_google_asks_for_the_account_id_and_email_only(engine):
    asked = go_to_google(google_on(worlds.signed_out()))
    assert asked["client_id"] == CLIENT_ID
    assert asked["redirect_uri"].endswith("/auth/google/callback")
    assert asked["scope"] == "openid email"
    assert asked["response_type"] == "code"
    assert asked["code_challenge_method"] == "S256"
    assert asked["state"] and asked["nonce"] and asked["code_challenge"]
    assert CLIENT_SECRET not in json.dumps(asked)


# ---------- 2. a new Google account: one step, a login id; then the same account every time


def test_a_new_google_account_chooses_a_login_id_and_is_signed_in_with_no_password(engine):
    before = traders(engine)
    visitor = google_on(worlds.signed_out())
    back = come_back(visitor)
    assert back.headers["location"] == "/auth/google/login-id"
    step = visitor.get("/auth/google/login-id")
    assert step.status_code == 200
    assert "Choose a login id" in step.text and EMAIL in step.text

    made = choose_login_id(visitor, "gtrader")
    assert made.status_code == 303
    assert traders(engine) == before + 1
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader).where(m.Trader.login_id == "gtrader")).one()
        assert not auth.has_password(trader.password_hash)
        assert links(engine) == [(trader.id, SUB, EMAIL)]
    assert "signed in as gtrader</p>" in visitor.get("/account").text


def test_the_next_continue_with_google_opens_the_same_account(engine):
    visitor = a_google_account(engine)
    counted = traders(engine)
    visitor.cookies.clear()
    back = come_back(visitor)
    assert back.status_code == 303
    assert back.headers["location"] != "/auth/google/login-id"
    assert traders(engine) == counted
    assert "signed in as gtrader</p>" in visitor.get("/account").text


def test_an_account_is_found_by_googles_account_id_never_by_the_email(engine):
    a_google_account(engine)
    stranger = google_on(worlds.signed_out())
    back = come_back(stranger, sub="another-google-account", email=EMAIL)
    assert back.headers["location"] == "/auth/google/login-id"
    assert "signed in as gtrader</p>" not in stranger.get("/account", follow_redirects=True).text


def test_the_login_id_step_keeps_the_sign_up_rules(engine):
    a_google_account(engine, "gtrader")
    visitor = google_on(worlds.signed_out())
    come_back(visitor, sub="a-second-google-account", email="second@example.com")
    taken = choose_login_id(visitor, "gtrader")
    assert taken.status_code == 400 and "That login id is taken." in taken.text
    assert choose_login_id(visitor, "").status_code == 400
    assert choose_login_id(visitor, "x" * 101).status_code == 400
    assert len(links(engine)) == 1


def test_the_login_id_step_needs_a_google_sign_in_first(engine):
    visitor = google_on(worlds.signed_out())
    asked = visitor.get("/auth/google/login-id", follow_redirects=False)
    assert asked.headers["location"] == "/login"
    posted = choose_login_id(visitor, "sneaky")
    assert posted.status_code == 303 and posted.headers["location"] == "/login"
    assert "sneaky" not in _login_ids(engine)


def _login_ids(engine) -> set[str]:
    with make_session(engine) as sess:
        return set(sess.scalars(select(m.Trader.login_id)).all())


def test_a_google_account_refuses_a_login_id_sign_in_cleanly(engine):
    a_google_account(engine)
    visitor = worlds.signed_out()
    tried = visitor.post(
        "/login",
        data={
            "login_id": "gtrader",
            "password": "any-password-at-all",
            "csrf_token": token_for(visitor),
        },
    )
    assert tried.status_code == 400
    assert "That login id and password do not match an account." in tried.text


# ---------- 2b. a return Scope didn't start, or can't trust, is refused


@pytest.mark.parametrize(
    "changed",
    [
        {"state": "not-the-state-scope-set"},
        {"verified": False},
        {"claims": {"aud": "someone-elses-client"}},
        {"claims": {"iss": "https://evil.example"}},
        {"claims": {"nonce": "not-the-nonce"}},
        {"claims": {"exp": int(time.time()) - 60}},
        {"claims": {"sub": ""}},
    ],
)
def test_a_return_scope_cannot_trust_signs_no_one_in(engine, changed):
    visitor = google_on(worlds.signed_out())
    back = come_back(visitor, **changed)
    assert back.status_code == 400
    assert "Continue with Google" in back.text
    assert links(engine) == []
    assert visitor.get("/auth/google/login-id", follow_redirects=False).status_code == 303


def test_google_refusing_the_code_signs_no_one_in(engine):
    google = FakeGoogle()
    google.status = 400
    visitor = google_on(worlds.signed_out(), google)
    assert come_back(visitor).status_code == 400
    assert links(engine) == []


def test_a_return_with_no_sign_in_of_scopes_signs_no_one_in(engine):
    visitor = google_on(worlds.signed_out())
    back = visitor.get("/auth/google/callback?code=a-code&state=s", follow_redirects=False)
    assert back.status_code == 400


def test_the_code_exchange_sends_the_pkce_verifier_and_no_secret_reaches_a_page(engine):
    google = FakeGoogle()
    visitor = google_on(worlds.signed_out(), google)
    back = come_back(visitor)
    asked = google.asked[-1]
    assert asked["code"] == "a-code" and asked["grant_type"] == "authorization_code"
    assert asked["client_id"] == CLIENT_ID and asked["client_secret"] == CLIENT_SECRET
    assert asked["code_verifier"]
    step = visitor.get(back.headers["location"])
    for page in (back, step, visitor.get("/login"), visitor.get("/signup")):
        assert CLIENT_SECRET not in page.text


# ---------- 3. the account page: connect, disconnect, and one Google account per Scope account


def test_a_trader_with_a_password_connects_google_and_disconnects_it(engine):
    trader = google_on(worlds.client_of(worlds.TRADER, engine))
    page = trader.get("/account").text
    assert "Connect Google" in page and 'href="/auth/google/start?intent=connect"' in page

    back = come_back(trader, intent="connect")
    assert back.headers["location"] == "/account"
    assert [(sub, email) for _, sub, email in links(engine)] == [(SUB, EMAIL)]
    page = trader.get("/account").text
    assert f"You can also sign in with Google as {EMAIL}." in page

    gone = trader.post("/account/google/disconnect", data={"csrf_token": token_for(trader)})
    assert gone.status_code == 200
    assert links(engine) == []
    assert "Connect Google" in gone.text


def test_a_google_account_already_on_another_scope_account_is_refused(engine):
    trader = google_on(worlds.client_of(worlds.TRADER, engine))
    a_google_account(engine)
    back = come_back(trader, intent="connect")
    assert back.status_code == 400
    assert "That Google account is already used by another Scope account." in back.text
    assert len(links(engine)) == 1


def test_connecting_needs_a_signed_in_trader(engine):
    visitor = google_on(worlds.signed_out())
    sent = visitor.get("/auth/google/start?intent=connect", follow_redirects=False)
    assert sent.headers["location"] == "/login"


def test_an_account_with_no_password_cannot_disconnect_its_only_way_in(engine):
    visitor = a_google_account(engine)
    page = visitor.get("/account").text
    assert "You sign in with Google as" in page
    assert "/account/google/disconnect" not in page
    tried = visitor.post("/account/google/disconnect", data={"csrf_token": token_for(visitor)})
    assert tried.status_code == 400
    assert len(links(engine)) == 1


# ---------- 4. kept: the account id and email only, and deletion takes them


def test_deleting_the_account_takes_its_google_sign_in_with_it(engine):
    visitor = a_google_account(engine)
    settings = visitor.app.state.settings
    store = FileStore(root=settings.file_store, key=settings.file_key)
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader).where(m.Trader.login_id == "gtrader")).one()
        trader_id = trader.id
        record = deletion.delete_trader(sess, store, trader=trader)
        sess.commit()
        assert deletion.nothing_remains(sess, store, trader_id) == []
        assert json.loads(record.what_removed)["rows"]["google_sign_in"] == 1
        assert EMAIL not in f"{record.what_removed} {record.what_retained}"
    assert links(engine) == []


def test_the_row_holds_googles_account_id_and_email_and_nothing_else():
    columns = {column.name for column in m.GoogleSignIn.__table__.columns}
    assert columns == {"id", "trader_id", "google_sub", "email", "created_at"}


def test_the_secret_is_read_from_the_environment_only(monkeypatch):
    from services.production.api.settings import Settings

    monkeypatch.setenv("SCOPE_SECRET_KEY", "k")
    monkeypatch.setenv("SCOPE_FILE_KEY", "f")
    monkeypatch.delenv("SCOPE_GOOGLE_CLIENT_ID", raising=False)
    monkeypatch.delenv("SCOPE_GOOGLE_CLIENT_SECRET", raising=False)
    off = Settings.from_env()
    assert (off.google_client_id, off.google_client_secret, off.google_on) == ("", "", False)
    monkeypatch.setenv("SCOPE_GOOGLE_CLIENT_ID", CLIENT_ID)
    monkeypatch.setenv("SCOPE_GOOGLE_CLIENT_SECRET", CLIENT_SECRET)
    on = Settings.from_env()
    assert on.google_on and on.google_client_secret == CLIENT_SECRET
    assert CLIENT_SECRET not in repr(on)


# ---------- 5. consent version 2 names Google and the recovery email, in the words rikk signed


SIGNED_STORE = (
    "If you sign in with Google, we keep your Google account's id and email, to know it's you, "
    "and nothing else from Google. If you add a recovery email, we keep it to send you a "
    "password reset link and use it for nothing else. Nothing else about you."
)
SIGNED_ACCESS = (
    "there is no analytics and no error reporting. Two services see a little of you, and only "
    "if you choose them: Google, when you sign in with it, and Resend, which sends the "
    "confirming and reset emails to the email you add. Neither receives anything of your "
    "trades. If that ever changes, this page names the service before it does."
)


def test_consent_version_2_carries_the_words_signed_on_the_ticket():
    """Typed from the ticket's comment of 22 Dec 2026 (rikk's signed wording), not read back
    from the module, so a change to either shows here."""
    from services.production.accounts import consent as cs

    assert cs.CURRENT.version == "2" and cs.CURRENT.reviewed
    assert cs.CURRENT.what_we_store.endswith(SIGNED_STORE)
    assert cs.CURRENT.who_can_access.endswith(SIGNED_ACCESS)
    assert "no email in this product" not in cs.CURRENT.who_can_access
