"""TICKET-1384: a password reset by email. A trader with a password adds a recovery email on
/account; once he has opened the link it sends, "Forgot your password?" on sign-in sends a reset
link there that works once, for one hour.

Resend is faked: the app's ``mail_transport`` keeps every email it is asked to send, and a test
reads the link out of it. Nothing here reaches Resend.

Rules from the ticket's gate (rikk, 22 Dec 2026):

* Off unless the key is set: no section, no link, and /password/* is a 404.
* Mail goes only to an email he has confirmed, and only for an account that has a password.
* The forgot page answers the same words whatever was typed, so it never says who has an account.
* A reset link dies when the password changes: once used, it can't be used again, and every
  session from before the reset is signed out.
"""

from __future__ import annotations

import dataclasses
import html
import json
import re
import urllib.parse

from sqlalchemy import select

from services.production.accounts import deletion
from services.production.accounts.file_store import FileStore
from services.production.db import models as m
from services.production.db.session import make_session
from tests.helpers import worlds
from tests.helpers.form_token import token_for

KEY = "re_test_key_never_shown"
PUBLIC = "https://scope.example.test"
EMAIL = "recover.me@example.com"
SAME_ANSWER = "If that account has a recovery email, we've sent a link to it."
NEW_PASSWORD = "a-brand-new-password"


class FakeResend:
    """Resend's send endpoint: keeps each email, answers as Resend does."""

    def __init__(self) -> None:
        self.sent: list[dict] = []
        self.headers: list[dict] = []
        self.status = 200

    def __call__(self, method, url, headers, body, timeout):
        assert method == "POST" and url == "https://api.resend.com/emails"
        self.headers.append(headers)
        self.sent.append(json.loads(body))
        return self.status, b'{"id": "an-email-id"}'

    def link(self, path: str) -> str:
        text = self.sent[-1]["text"]
        found = re.search(r"https?://[^\s]+" + re.escape(path) + r"[^\s]*", text)
        assert found, text
        where = urllib.parse.urlsplit(found.group(0))
        return f"{where.path}?{where.query}" if where.query else where.path


def mail_on(client, resend: FakeResend | None = None):
    state = client.app.state
    state.settings = dataclasses.replace(state.settings, resend_api_key=KEY, public_url=PUBLIC)
    state.mail_transport = resend or FakeResend()
    return client


def post(client, path: str, **data):
    return client.post(path, data={**data, "csrf_token": token_for(client)}, follow_redirects=False)


def with_recovery_email(engine, email: str = EMAIL):
    """The seeded trader (login id rikk, with a password), his recovery email added and opened."""
    trader = mail_on(worlds.client_of(worlds.TRADER, engine))
    added = post(trader, "/account/recovery-email", email=email)
    assert added.status_code == 200, added.text
    opened = trader.get(trader.app.state.mail_transport.link("/account/recovery-email/confirm"))
    assert opened.status_code in (200, 303)
    return trader


def forgot(visitor, typed: str):
    return post(visitor, "/password/forgot", who=typed)


def visitor_on(trader):
    """A signed-out visitor on the same app as ``trader``, so both see one fake Resend."""
    visitor = worlds.quiet(trader)
    visitor.cookies.clear()
    return visitor


def recovery_row(engine):
    with make_session(engine) as sess:
        return sess.scalars(select(m.RecoveryEmail)).first()


# ---------- off unless the key is set


def test_without_the_key_there_is_no_reset_and_the_sign_in_page_keeps_its_line(engine):
    trader = worlds.client_of(worlds.TRADER, engine)
    assert "Password reset" not in trader.get("/account").text
    visitor = worlds.signed_out()
    page = visitor.get("/login").text
    assert "/password/forgot" not in page
    assert "team@plusev.in" in page
    for path in ("/password/forgot", "/password/reset?token=x"):
        assert visitor.get(path).status_code == 404


def test_with_the_key_sign_in_offers_forgot_your_password(engine):
    visitor = mail_on(worlds.signed_out())
    page = visitor.get("/login").text
    assert '<a class="link" href="/password/forgot">Forgot your password?</a>' in page
    assert visitor.get("/password/forgot").status_code == 200


# ---------- the recovery email: added, confirmed by its link, removable


def test_a_recovery_email_counts_only_once_its_link_is_opened(engine):
    trader = mail_on(worlds.client_of(worlds.TRADER, engine))
    page = trader.get("/account").text
    assert "Password reset" in page and 'action="/account/recovery-email"' in page

    added = post(trader, "/account/recovery-email", email=EMAIL)
    assert f"We've sent a link to {EMAIL}. Open it to confirm this email." in html.unescape(
        added.text
    )
    resend = trader.app.state.mail_transport
    assert resend.sent[-1]["to"] == [EMAIL]
    assert resend.sent[-1]["from"] == "Scope by PlusEV <no-reply@plusev.in>"
    assert resend.sent[-1]["reply_to"] == "team@plusev.in"
    assert resend.headers[-1]["Authorization"] == f"Bearer {KEY}"
    assert recovery_row(engine).confirmed_at is None

    trader.get(resend.link("/account/recovery-email/confirm"))
    assert recovery_row(engine).confirmed_at is not None
    assert f"Reset links go to {EMAIL}." in trader.get("/account").text


def test_a_recovery_email_can_be_removed(engine):
    trader = with_recovery_email(engine)
    removed = post(trader, "/account/recovery-email/remove")
    assert removed.status_code == 200
    assert recovery_row(engine) is None
    assert "Reset links go to" not in removed.text


def test_an_email_that_isnt_one_is_refused(engine):
    trader = mail_on(worlds.client_of(worlds.TRADER, engine))
    refused = post(trader, "/account/recovery-email", email="not an email")
    assert refused.status_code == 400
    assert "That doesn't look like an email address." in html.unescape(refused.text)
    assert trader.app.state.mail_transport.sent == []


# ---------- forgot: the same answer always; a link only to a confirmed email


def test_forgot_with_the_login_id_sends_a_link_to_the_confirmed_email(engine):
    trader = with_recovery_email(engine)
    resend = trader.app.state.mail_transport
    before = len(resend.sent)
    answer = forgot(visitor_on(trader), worlds.LOGIN_ID)
    assert answer.status_code == 200 and SAME_ANSWER in html.unescape(answer.text)
    assert len(resend.sent) == before + 1
    assert resend.sent[-1]["to"] == [EMAIL]
    assert "/password/reset?token=" in resend.sent[-1]["text"]


def test_forgot_with_the_recovery_email_itself_works_in_any_case(engine):
    trader = with_recovery_email(engine)
    resend = trader.app.state.mail_transport
    before = len(resend.sent)
    forgot(visitor_on(trader), EMAIL.upper())
    assert len(resend.sent) == before + 1


def test_forgot_answers_the_same_for_an_account_that_doesnt_exist_and_sends_nothing(engine):
    trader = with_recovery_email(engine)
    resend = trader.app.state.mail_transport
    before = len(resend.sent)
    known = forgot(visitor_on(trader), worlds.LOGIN_ID).text
    unknown = forgot(visitor_on(trader), "nobody-has-this-id").text
    assert len(resend.sent) == before + 1
    strip = re.compile(r'name="csrf_token" value="[^"]*"')
    assert strip.sub("", known) == strip.sub("", unknown)


def test_an_unconfirmed_email_gets_no_reset_link(engine):
    trader = mail_on(worlds.client_of(worlds.TRADER, engine))
    post(trader, "/account/recovery-email", email=EMAIL)
    resend = trader.app.state.mail_transport
    before = len(resend.sent)
    answer = forgot(visitor_on(trader), worlds.LOGIN_ID)
    assert SAME_ANSWER in html.unescape(answer.text)
    assert len(resend.sent) == before


def test_forgot_is_capped_per_connection(engine):
    visitor = mail_on(worlds.signed_out())
    answers = [forgot(visitor, f"someone-{n}").status_code for n in range(12)]
    assert 429 in answers
    assert answers[0] == 200


def test_one_account_is_mailed_at_most_three_times_an_hour_and_the_page_never_says_so(engine):
    # Review on #539: the connection cap alone lets many connections mail one person. Four asks
    # for the same account: three emails, four identical answers (a different answer at the cap
    # would say the account exists).
    trader = with_recovery_email(engine)
    resend = trader.app.state.mail_transport
    before = len(resend.sent)
    answers = [forgot(visitor_on(trader), worlds.LOGIN_ID) for _ in range(4)]
    assert len(resend.sent) == before + 3
    assert {a.status_code for a in answers} == {200}
    assert all(SAME_ANSWER in html.unescape(a.text) for a in answers)


# ---------- links are built on the configured address, never the Host the request named


def test_a_forgot_request_naming_another_host_still_mails_a_link_on_the_configured_address(
    engine,
):
    # Review on #539: a link built from the Host header lets anyone who can reach the app with
    # a Host of their own get a trader a genuine email that sends his token to them.
    trader = with_recovery_email(engine)
    resend = trader.app.state.mail_transport
    visitor = visitor_on(trader)
    visitor.post(
        "/password/forgot",
        data={"who": worlds.LOGIN_ID, "csrf_token": token_for(visitor)},
        headers={"host": "attacker.example"},
        follow_redirects=False,
    )
    text = resend.sent[-1]["text"]
    assert f"{PUBLIC}/password/reset?token=" in text
    assert "attacker.example" not in text


def test_the_confirm_link_is_on_the_configured_address_too(engine):
    trader = mail_on(worlds.client_of(worlds.TRADER, engine))
    trader.post(
        "/account/recovery-email",
        data={"email": EMAIL, "csrf_token": token_for(trader)},
        headers={"host": "attacker.example"},
        follow_redirects=False,
    )
    text = trader.app.state.mail_transport.sent[-1]["text"]
    assert f"{PUBLIC}/account/recovery-email/confirm?token=" in text
    assert "attacker.example" not in text


# ---------- the reset link: once, for an hour, and it signs out every older session


def test_the_reset_link_sets_a_new_password_signs_him_in_and_works_once(engine):
    trader = with_recovery_email(engine)
    resend = trader.app.state.mail_transport
    visitor = visitor_on(trader)
    forgot(visitor, worlds.LOGIN_ID)
    link = resend.link("/password/reset")
    token = link.split("token=", 1)[1]

    form = visitor.get(link)
    assert form.status_code == 200 and "Choose a new password" in form.text
    done = post(visitor, "/password/reset", token=token, password=NEW_PASSWORD)
    assert done.status_code == 303
    assert "signed in as rikk</p>" in visitor.get("/account").text

    again = visitor.get(link)
    assert "That link has expired or was already used." in again.text
    assert (
        post(visitor, "/password/reset", token=token, password="another-new-password").status_code
        == 400
    )

    assert trader.get("/account", follow_redirects=False).headers["location"] == "/login"
    with make_session(engine) as sess:
        held = sess.scalars(select(m.Trader).where(m.Trader.login_id == worlds.LOGIN_ID)).one()
        from services.production.accounts import auth

        assert auth.verify_password(held.password_hash, NEW_PASSWORD)


def test_a_short_new_password_is_refused_and_the_link_still_works(engine):
    trader = with_recovery_email(engine)
    visitor = visitor_on(trader)
    forgot(visitor, worlds.LOGIN_ID)
    token = trader.app.state.mail_transport.link("/password/reset").split("token=", 1)[1]
    short = post(visitor, "/password/reset", token=token, password="short")
    assert short.status_code == 400 and "at least 12 characters" in short.text
    assert post(visitor, "/password/reset", token=token, password=NEW_PASSWORD).status_code == 303


def test_a_link_older_than_an_hour_is_refused(engine, monkeypatch):
    from services.production.accounts import recovery

    trader = with_recovery_email(engine)
    visitor = visitor_on(trader)
    forgot(visitor, worlds.LOGIN_ID)
    link = trader.app.state.mail_transport.link("/password/reset")
    monkeypatch.setattr(recovery, "RESET_SECONDS", -1)
    assert "That link has expired or was already used." in visitor.get(link).text


def test_a_made_up_token_is_refused(engine):
    visitor = mail_on(worlds.signed_out())
    page = visitor.get("/password/reset?token=made-up")
    assert "That link has expired or was already used." in page.text


# ---------- a Google-only account has no password to reset


def test_a_google_only_account_gets_no_section_and_no_link(engine):
    trader = mail_on(worlds.client_of(worlds.TRADER, engine))
    from services.production.accounts import auth

    with make_session(engine) as sess:
        held = sess.scalars(select(m.Trader).where(m.Trader.login_id == worlds.LOGIN_ID)).one()
        held.password_hash = auth.no_password()
        sess.add(
            m.RecoveryEmail(
                trader_id=held.id,
                email=EMAIL,
                created_at=held.created_at,
                confirmed_at=held.created_at,
            )
        )
        sess.commit()
    visitor = visitor_on(trader)
    forgot(visitor, worlds.LOGIN_ID)
    assert trader.app.state.mail_transport.sent == []


# ---------- kept: the email and when it was confirmed; deletion takes it; the key stays out


def test_deleting_the_account_takes_its_recovery_email(engine):
    trader = with_recovery_email(engine)
    settings = trader.app.state.settings
    store = FileStore(root=settings.file_store, key=settings.file_key)
    with make_session(engine) as sess:
        held = sess.scalars(select(m.Trader).where(m.Trader.login_id == worlds.LOGIN_ID)).one()
        trader_id = held.id
        record = deletion.delete_trader(sess, store, trader=held)
        sess.commit()
        assert deletion.nothing_remains(sess, store, trader_id) == []
        assert json.loads(record.what_removed)["rows"]["recovery_email"] == 1
        assert EMAIL not in f"{record.what_removed} {record.what_retained}"


def test_the_row_holds_the_email_and_when_it_was_confirmed_and_nothing_else():
    columns = {column.name for column in m.RecoveryEmail.__table__.columns}
    assert columns == {"id", "trader_id", "email", "created_at", "confirmed_at"}


def test_the_key_is_read_from_the_environment_only(monkeypatch):
    from services.production.api.settings import Settings

    monkeypatch.setenv("SCOPE_SECRET_KEY", "k")
    monkeypatch.setenv("SCOPE_FILE_KEY", "f")
    monkeypatch.delenv("SCOPE_RESEND_API_KEY", raising=False)
    assert Settings.from_env().mail_on is False
    monkeypatch.setenv("SCOPE_RESEND_API_KEY", KEY)
    monkeypatch.setenv("SCOPE_PUBLIC_URL", PUBLIC + "/")
    on = Settings.from_env()
    assert on.mail_on and on.resend_api_key == KEY
    assert on.public_url == PUBLIC
    assert KEY not in repr(on)


def test_the_key_without_the_public_address_stops_the_app_from_starting(monkeypatch):
    # Every link in an email is built on SCOPE_PUBLIC_URL, so mail without it can't run.
    import pytest

    from services.production.api.settings import Settings

    monkeypatch.setenv("SCOPE_SECRET_KEY", "k")
    monkeypatch.setenv("SCOPE_FILE_KEY", "f")
    monkeypatch.setenv("SCOPE_RESEND_API_KEY", KEY)
    for missing in ("", "scope.plusev.in", "ftp://scope.plusev.in"):
        monkeypatch.setenv("SCOPE_PUBLIC_URL", missing)
        with pytest.raises(RuntimeError, match="SCOPE_PUBLIC_URL"):
            Settings.from_env()


def test_no_page_or_email_carries_the_key(engine):
    trader = with_recovery_email(engine)
    resend = trader.app.state.mail_transport
    forgot(visitor_on(trader), worlds.LOGIN_ID)
    assert KEY not in json.dumps(resend.sent)
    for path in ("/account", "/login", "/password/forgot"):
        assert KEY not in trader.get(path).text
