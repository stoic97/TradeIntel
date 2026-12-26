"""TICKET-1416: the "Your day is in" email's off link only turns it off on a POST.

A mail scanner or a link preview opens every link in an email, so a GET of the footer's link
changes nothing: it shows one button, and the button (a POST carrying the same token) turns the
switch off. No sign-in and no form token: the off token is good for this one act only. A mail
app's one-click unsubscribe (List-Unsubscribe-Post) posts ``List-Unsubscribe=One-Click`` to the same link.

The new words below are typed from the ticket's D9 block, signed by rikk as founder: the page's
question "Turn off “Your day is in” emails?", its button "Turn off these emails", and once done
"These emails are off." The record is made up (tests.helpers.upload._two_days); Resend is faked.
"""

from __future__ import annotations

import dataclasses
import html as html_text
import re
from datetime import UTC, datetime

import pytest

from services.production.accounts import recovery
from services.production.db import models as m
from services.production.db.session import make_session
from services.production.notify import day_in
from tests.helpers.day_in import (
    PUBLIC,
    RECOVERY,
    FakeResend,
    give_recovery_email,
    mail_on,
    sent_days,
    switch_of,
    trader_row,
)
from tests.helpers.form_token import token_for
from tests.helpers.upload import _two_days, upload

ASK = "Turn off “Your day is in” emails?"
BUTTON = "Turn off these emails"
DONE = "These emails are off."
ONE_CLICK = "List-Unsubscribe=One-Click"


def tags(page: str, name: str) -> list[str]:
    """Every <name ...>...</name> on the page, whole."""
    return re.findall(rf"<{name}\b[^>]*>.*?</{name}>", page, re.S)


def words(fragment: str) -> str:
    return " ".join(html_text.unescape(re.sub(r"<[^>]+>", " ", fragment)).split())


def attr(tag: str, name: str) -> str:
    found = re.search(rf'\b{name}="([^"]*)"', tag.split(">", 1)[0])
    return html_text.unescape(found.group(1)) if found else ""


@pytest.fixture(autouse=True)
def send_inline(monkeypatch):
    monkeypatch.setattr(day_in, "DISPATCH", lambda work: work())


def turned_on(client, engine) -> FakeResend:
    resend = mail_on(client)
    give_recovery_email(engine)
    answer = client.post(
        "/account/day-in-email",
        data={"on": "on", "csrf_token": token_for(client)},
        follow_redirects=False,
    )
    assert answer.status_code == 303
    assert switch_of(engine)[0] is True, "control: the switch is on"
    return resend


def emailed_off_link(client, engine) -> tuple[FakeResend, str]:
    resend = turned_on(client, engine)
    upload(client, content=_two_days())
    assert len(resend.sent) == 1, "control: the upload sent one email"
    return resend, resend.link("/email/day-in/off")


def token_of(client, engine) -> str:
    with make_session(engine) as sess:
        trader_id = trader_row(sess).id
    return day_in.off_token(trader_id, client.app.state.settings.secret_key)


# ---------- gate 1: opening the link changes nothing; it shows one button


def test_opening_the_footer_link_changes_nothing(client, engine):
    _, off = emailed_off_link(client, engine)
    client.cookies.clear()
    for _ in range(3):  # a scanner, a preview, and the trader himself
        answer = client.get(off, follow_redirects=False)
        assert answer.status_code == 200
    assert switch_of(engine)[0] is True


def test_a_head_of_the_footer_link_changes_nothing(client, engine):
    _, off = emailed_off_link(client, engine)
    client.cookies.clear()
    client.head(off, follow_redirects=False)
    assert switch_of(engine)[0] is True


def test_the_page_has_its_question_and_one_button_that_posts_the_token(client, engine):
    _, off = emailed_off_link(client, engine)
    client.cookies.clear()
    html = client.get(off).text
    assert [words(h) for h in tags(html, "h1")] == [ASK]
    assert words(tags(html, "title")[0]).startswith(ASK)
    assert [words(b) for b in tags(html, "button")] == [BUTTON]
    (form,) = tags(html, "form")
    assert attr(form, "method").lower() == "post"
    assert attr(form, "action") == off, "the button posts to the link it was opened on"
    assert 'name="csrf_token"' not in form, "no form token: the link's own token"
    assert DONE not in html
    # nothing of his on a page anyone holding the link can open: no address, no login id
    assert RECOVERY not in html and "rikk" not in html.lower()


def test_a_signed_in_trader_sees_the_same_page_and_the_switch_stays_on(client, engine):
    _, off = emailed_off_link(client, engine)
    html = client.get(off).text
    assert BUTTON in html
    assert switch_of(engine)[0] is True


# ---------- gate 2: the button turns it off; a bad token answers 404


def test_the_button_turns_it_off_without_signing_in_or_a_form_token(client, engine):
    _, off = emailed_off_link(client, engine)
    client.cookies.clear()
    answer = client.post(off, follow_redirects=False)
    assert answer.status_code == 200
    assert switch_of(engine)[0] is False
    assert [words(h) for h in tags(answer.text, "h1")] == [DONE]
    assert tags(answer.text, "form") == [] and BUTTON not in answer.text
    # the off token opens nothing else: no session came with it
    assert client.get("/account", follow_redirects=False).headers["location"] == "/login"


def test_turning_off_keeps_the_record_of_when_it_was_turned_on(client, engine):
    _, off = emailed_off_link(client, engine)
    _, wording, at = switch_of(engine)
    client.post(off)
    assert switch_of(engine) == (False, wording, at)
    assert wording == day_in.WORDING_VERSION and at is not None


def test_posting_twice_is_still_off_and_still_answers(client, engine):
    _, off = emailed_off_link(client, engine)
    assert client.post(off).status_code == 200
    assert client.post(off).status_code == 200
    assert switch_of(engine)[0] is False


@pytest.mark.parametrize("method", ["get", "post"])
def test_a_bad_or_old_token_answers_404_and_changes_nothing(client, engine, method):
    turned_on(client, engine)
    secret = client.app.state.settings.secret_key
    with make_session(engine) as sess:
        trader_id = trader_row(sess).id
    reset = recovery.confirm_token(trader_id, "a@example.com", secret)  # another link's token
    other_key = day_in.off_token(trader_id, "another-secret-key")
    nobody = day_in.off_token(trader_id + 999, secret)  # an account no longer here
    client.cookies.clear()
    for bad in (reset, other_key, nobody, "", "nonsense"):
        answer = getattr(client, method)(f"/email/day-in/off?token={bad}")
        assert answer.status_code == 404, bad
    assert client.post("/email/day-in/off").status_code == 404  # no token at all
    assert switch_of(engine)[0] is True


@pytest.mark.parametrize("method", ["get", "post"])
def test_with_mail_off_the_link_is_404(client, engine, method):
    turned_on(client, engine)
    token = token_of(client, engine)
    state = client.app.state
    state.settings = dataclasses.replace(state.settings, resend_api_key="")
    answer = getattr(client, method)(f"/email/day-in/off?token={token}")
    assert answer.status_code == 404
    assert switch_of(engine)[0] is True


# ---------- gate 3: List-Unsubscribe and one-click POST


def test_every_email_carries_list_unsubscribe_naming_the_footer_link(client, engine):
    resend, off = emailed_off_link(client, engine)
    (email,) = resend.sent
    footer_link = email["text"].rstrip("\n").split("\n")[-1]
    assert footer_link == f"{PUBLIC}{off}"
    assert email["headers"] == {
        "List-Unsubscribe": f"<{footer_link}>",
        "List-Unsubscribe-Post": ONE_CLICK,
    }


def test_a_one_click_post_from_a_mail_app_turns_it_off(client, engine):
    _, off = emailed_off_link(client, engine)
    client.cookies.clear()
    answer = client.post(
        off,
        content=ONE_CLICK.encode(),
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        follow_redirects=False,
    )
    assert 200 <= answer.status_code < 300
    assert switch_of(engine)[0] is False


def test_a_one_click_post_with_a_bad_token_is_404(client, engine):
    turned_on(client, engine)
    client.cookies.clear()
    answer = client.post(
        "/email/day-in/off?token=nonsense",
        content=ONE_CLICK.encode(),
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    assert answer.status_code == 404
    assert switch_of(engine)[0] is True


def test_the_other_emails_carry_no_unsubscribe_header(client, engine):
    """The password reset and recovery emails are asked for, not subscribed to."""
    from services.production.accounts import mail

    sent = FakeResend()
    mail.send("key", "made.up@example.com", "Subject", "Words", transport=sent)
    assert "headers" not in sent.sent[0]


# ---------- gate 4: nothing else of 1406 changes


def test_after_turning_off_no_email_is_sent(client, engine):
    resend, off = emailed_off_link(client, engine)
    client.post(off)
    with make_session(engine) as sess:  # the day mailed is forgotten, so only the switch holds
        sess.query(m.DayInEmailSent).delete()
        sess.commit()
    upload(client, content=_two_days())
    assert len(resend.sent) == 1
    assert sent_days(engine) == []


def test_the_new_words_are_the_signed_ones():
    assert (day_in.OFF_ASK, day_in.OFF_BUTTON, day_in.OFF_DONE) == (ASK, BUTTON, DONE)
    assert day_in.WORDING_VERSION == "day-in-v1", "the switch's words did not change"


def test_is_on_still_accepts_any_words_version(client, engine):
    """Proposed on the ticket and kept: the version is the record of the words he saw."""
    with make_session(engine) as sess:
        trader = trader_row(sess)
        trader.day_in_email_on = True
        trader.day_in_email_wording = "day-in-v0"
        trader.day_in_email_on_at = datetime.now(UTC)
        assert day_in.is_on(trader) is True
