"""The optional recovery email on Account, and a reset link that goes only to it.

The gate, from the ruling of 25 Dec 2026, on top of the reset by email already on main:

* A reset link works once and lasts 30 minutes. Scope keeps only the hash of its token, so a
  copy of the database can't be used to reset anyone's password.
* A newer link replaces an older one; changing or removing the email ends every live link.
* Removing the email deletes it at once; deleting the account takes the email and its links.
* The email is kept only for recovery: it is never in a log and never on any page but its own
  place on /account.
* The sign-up hint stays true and names the Account page; a new consent version names the
  optional recovery email, a draft until it is switched on.

Resend is faked through the helpers of the reset tests, so nothing here reaches Resend.
"""

from __future__ import annotations

import hashlib
import html
import json
import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from services.production.accounts import consent as cs
from services.production.accounts import deletion, recovery
from services.production.accounts.file_store import FileStore
from services.production.db import models as m
from services.production.db.session import make_session
from tests.helpers import worlds
from tests.helpers.password_reset import (
    EMAIL,
    NEW_PASSWORD,
    FakeResend,
    forgot,
    mail_on,
    open_reset_link,
    post,
    reset_token_of,
    visitor_on,
    with_recovery_email,
)

LINK_GONE = "That link has expired or was already used."
OTHER_EMAIL = "another.address@example.com"


def _reset_link(trader) -> tuple[str, str]:
    """Ask for a reset as a signed-out visitor; the link mailed, and its token."""
    visitor = visitor_on(trader)
    forgot(visitor, worlds.LOGIN_ID)
    link = trader.app.state.mail_transport.link(recovery.RESET_PATH)
    return link, reset_token_of(link)


def _tokens(engine) -> list[m.PasswordResetToken]:
    with make_session(engine) as sess:
        return list(sess.scalars(select(m.PasswordResetToken)))


def _age_links(engine, minutes: int) -> None:
    with make_session(engine) as sess:
        for row in sess.scalars(select(m.PasswordResetToken)):
            row.created_at = datetime.now(UTC) - timedelta(minutes=minutes)
        sess.commit()


# ---------- 30 minutes, once, kept only as a hash


def test_a_reset_link_lasts_thirty_minutes_and_says_so():
    assert recovery.RESET_SECONDS == 30 * 60
    assert "It works once, for 30 minutes:" in recovery.reset_text(
        "rikk", "https://x/link", "a-code"
    )


def test_the_forgot_page_says_thirty_minutes(engine):
    trader = with_recovery_email(engine)
    answer = forgot(visitor_on(trader), worlds.LOGIN_ID)
    assert (
        "If that account has a recovery email, we've sent a link to it. It works for 30 minutes."
        in html.unescape(answer.text)
    )


def test_only_the_hash_of_the_token_is_kept(engine):
    trader = with_recovery_email(engine)
    _, token = _reset_link(trader)
    rows = _tokens(engine)
    assert len(rows) == 1
    assert rows[0].token_hash == hashlib.sha256(token.encode()).hexdigest()
    kept = json.dumps(
        {c.name: str(getattr(rows[0], c.name)) for c in m.PasswordResetToken.__table__.columns}
    )
    assert token not in kept
    assert {c.name for c in m.PasswordResetToken.__table__.columns} == {
        "id",
        "trader_id",
        "token_hash",
        "created_at",
    }


def test_the_token_carries_nothing_about_the_account(engine):
    # The old link was a signed payload a reader could decode; the new one is random.
    trader = with_recovery_email(engine)
    _, token = _reset_link(trader)
    assert len(token) >= 43
    assert "." not in token


def test_a_link_29_minutes_old_works_and_31_minutes_old_is_refused(engine):
    trader = with_recovery_email(engine)
    link, _ = _reset_link(trader)
    visitor = visitor_on(trader)
    _age_links(engine, 29)
    assert open_reset_link(visitor, link).status_code == 200
    _age_links(engine, 31)
    refused = open_reset_link(visitor, link)
    assert refused.status_code == 400 and LINK_GONE in refused.text


def test_a_used_link_leaves_no_row_and_works_no_more(engine):
    trader = with_recovery_email(engine)
    link, token = _reset_link(trader)
    visitor = visitor_on(trader)
    assert post(visitor, recovery.RESET_PATH, token=token, password=NEW_PASSWORD).status_code == 303
    assert _tokens(engine) == []
    assert LINK_GONE in open_reset_link(visitor, link).text


def test_a_newer_link_replaces_an_older_one(engine):
    trader = with_recovery_email(engine)
    first, _ = _reset_link(trader)
    second, _ = _reset_link(trader)
    visitor = visitor_on(trader)
    assert LINK_GONE in open_reset_link(visitor, first).text
    assert open_reset_link(visitor, second).status_code == 200
    assert len(_tokens(engine)) == 1


# ---------- changed, removed, deleted


def test_changing_the_email_replaces_it_unconfirmed_and_ends_its_links(engine):
    trader = with_recovery_email(engine)
    link, _ = _reset_link(trader)
    changed = post(trader, "/account/recovery-email", email=OTHER_EMAIL)
    assert changed.status_code == 200
    with make_session(engine) as sess:
        rows = list(sess.scalars(select(m.RecoveryEmail)))
    assert [(r.email, r.confirmed_at) for r in rows] == [(OTHER_EMAIL, None)]
    assert _tokens(engine) == []
    assert LINK_GONE in open_reset_link(visitor_on(trader), link).text


def test_removing_the_email_deletes_it_and_its_links_at_once(engine):
    trader = with_recovery_email(engine)
    link, _ = _reset_link(trader)
    assert post(trader, "/account/recovery-email/remove").status_code == 200
    with make_session(engine) as sess:
        assert sess.scalars(select(m.RecoveryEmail)).first() is None
    assert _tokens(engine) == []
    assert LINK_GONE in open_reset_link(visitor_on(trader), link).text
    assert EMAIL not in trader.get("/account").text


def test_deleting_the_account_takes_its_email_and_its_links(engine):
    trader = with_recovery_email(engine)
    _, token = _reset_link(trader)
    settings = trader.app.state.settings
    store = FileStore(root=settings.file_store, key=settings.file_key)
    with make_session(engine) as sess:
        held = sess.scalars(select(m.Trader).where(m.Trader.login_id == worlds.LOGIN_ID)).one()
        trader_id = held.id
        record = deletion.delete_trader(sess, store, trader=held)
        sess.commit()
        assert deletion.nothing_remains(sess, store, trader_id) == []
        rows = json.loads(record.what_removed)["rows"]
        assert rows["recovery_email"] == 1 and rows["password_reset_token"] == 1
        assert token not in f"{record.what_removed} {record.what_retained}"
    assert _tokens(engine) == []


# ---------- never in a log, never on another page


def test_the_email_is_never_written_to_a_log(engine, caplog):
    caplog.set_level(logging.DEBUG)
    trader = with_recovery_email(engine)
    resend = trader.app.state.mail_transport
    link, token = _reset_link(trader)
    visitor = visitor_on(trader)
    open_reset_link(visitor, link)
    post(visitor, recovery.RESET_PATH, token=token, password=NEW_PASSWORD)
    # the ways that write to the log: Resend refusing, and the hourly cap on one account
    resend.status = 500
    post(trader, "/account/recovery-email", email=OTHER_EMAIL)
    for _ in range(4):
        forgot(visitor_on(trader), EMAIL)
    post(trader, "/account/recovery-email/remove")
    # the test client's own logger (httpx) writes each URL it asks for; the app never sees it
    app_lines = [r.getMessage() for r in caplog.records if not r.name.startswith("httpx")]
    assert any("reset email held" in line for line in app_lines), "the check must see the log"
    assert any("email not sent" in line for line in app_lines)
    logged = "\n".join(app_lines).lower()
    assert EMAIL not in logged and OTHER_EMAIL not in logged
    assert token not in logged


def test_the_email_is_on_no_page_but_its_place_on_account(engine):
    trader = with_recovery_email(engine)
    visitor = visitor_on(trader)
    seen = 0
    for path in (
        "/",
        "/journals",
        "/rules",
        "/budget",
        "/connect",
        "/upload",
        "/settings/consent",
        "/account/delete",
        "/numbers",
        "/mirror",
        "/replay",
    ):
        answer = trader.get(path)
        if answer.status_code == 200:
            seen += 1
            assert EMAIL not in answer.text.lower(), path
    for path in ("/login", "/signup", "/password/forgot"):
        assert EMAIL not in visitor.get(path).text.lower(), path
    assert seen >= 5
    assert f"Reset links go to {EMAIL}." in trader.get("/account").text


def test_the_reset_email_names_the_login_id_and_not_the_address(engine):
    trader = with_recovery_email(engine)
    _reset_link(trader)
    sent = trader.app.state.mail_transport.sent[-1]
    assert sent["to"] == [EMAIL]
    assert EMAIL not in sent["text"]


# ---------- the words: sign-up hint, sign-in, consent


SIGN_UP_HINT = (
    "At least 12 characters. We don't ask for your email or phone, so we can't call or message "
    "you. You can add a recovery email on your Account page later if you want a reset link."
)


def test_the_sign_up_hint_stays_true_and_names_the_account_page(engine):
    visitor = mail_on(worlds.signed_out())
    page = html.unescape(visitor.get("/signup").text)
    assert SIGN_UP_HINT in page
    assert 'name="email"' not in page


def test_with_no_recovery_email_the_forgot_page_points_to_the_team(engine):
    visitor = mail_on(worlds.signed_out(), FakeResend())
    page = visitor.get("/password/forgot").text
    assert "mailto:team@plusev.in" in page


def test_consent_version_3_names_the_optional_recovery_email_and_is_a_draft():
    draft = cs.CURRENT_V3
    assert draft.version == "3" and draft.reviewed is False
    assert cs.CURRENT.version == "2" and cs.CURRENT.reviewed is True
    assert cs.version_in_force(cs.s.ConsentPurpose.DIAGNOSIS) == "2"
    said = draft.what_we_store
    assert "A recovery email is optional, and nothing asks for it when you sign up." in said
    assert "Remove it on your Account page and it is deleted at once." in said
    assert "use it for nothing else" not in said
    for name in ("how_long", "who_can_access", "what_deletion_covers", "purposes"):
        assert getattr(draft, name) == getattr(cs.CURRENT, name), name


def test_of_two_posts_racing_with_one_link_only_one_sets_the_password(engine, monkeypatch):
    # The second post looked its link up before the first used it: it must still be refused.
    from services.production.accounts import auth
    from services.production.api import routes_password

    trader = with_recovery_email(engine)
    _, token = _reset_link(trader)
    with make_session(engine) as sess:
        held_id = sess.scalars(select(m.PasswordResetToken)).one().trader_id
        sess.execute(m.PasswordResetToken.__table__.delete())
        sess.commit()
    monkeypatch.setattr(
        routes_password, "_trader_for", lambda sess, token: sess.get(m.Trader, held_id)
    )
    visitor = visitor_on(trader)
    late = post(visitor, recovery.RESET_PATH, token=token, password=NEW_PASSWORD)
    assert late.status_code == 400 and LINK_GONE in late.text
    with make_session(engine) as sess:
        assert not auth.verify_password(sess.get(m.Trader, held_id).password_hash, NEW_PASSWORD)
