"""TICKET-1406: the opt-in "Your day is in" email, off by default, one switch on /account.

rikk's ruling as founder, 22 Dec 2026 (on decision 1392, recorded on the ticket and in its comment
of 22 Dec): a per-switch consent record (the words' version and the time, on the switch; no new
consent version); sent the moment an upload or broker fetch brings a day with no answer, at any
hour, at most one a day; to his recovery email, else his Google sign-in email.

Every expected word below is typed from the ticket's D9 block, signed by rikk as written:
switch "Email me when my day is in" · line "One email when your file brings a day you haven't
looked back at. Nothing about your results is in it. Turn it off here or from any email." ·
"Add a recovery email first ›" · subject "Your day is in" · body "Your {weekday} {date} is in.
3 taps to look back at it." · button "Look back ›" · footer "You get this because you turned it
on in Scope. Turn these emails off ›".

The record is made up: data/fixtures/duplicates/clean.csv (2026-10-14, a Wednesday) plus the
rows of tests.helpers.upload._two_days on 2026-10-15. The upload writes a day Journal for
2026-10-14 only: a day is complete when the file holds a later one. Resend is faked.
"""

from __future__ import annotations

import logging
import re
import threading
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import select

from services.production.accounts import recovery
from services.production.db import models as m
from services.production.db.session import make_session
from services.production.journal import remember
from services.production.notify import day_in
from tests.helpers import worlds
from tests.helpers.day_in import (
    GOOGLE,
    GOOGLE_SUB,
    PUBLIC,
    RECOVERY,
    FakeResend,
    give_google,
    give_recovery_email,
    mail_on,
    sent_days,
    switch_of,
    trader_row,
)
from tests.helpers.dhan_fake import CLEAN_AS_API, FakeDhan, made_up_token
from tests.helpers.form_token import token_for
from tests.helpers.google_sign_in import come_back, google_on
from tests.helpers.upload import DUPES, _two_days, upload

SWITCH = "Email me when my day is in"
LINE = (
    "One email when your file brings a day you haven't looked back at. Nothing about your "
    "results is in it. Turn it off here or from any email."
)
ADD_FIRST = "Add a recovery email first ›"
SUBJECT = "Your day is in"
LEAD = "Your Wednesday 14 Oct 2026 is in. 3 taps to look back at it."
BUTTON = "Look back ›"
FOOTER = "You get this because you turned it on in Scope. Turn these emails off ›"
DAY = "2026-10-14"
IST = ZoneInfo("Asia/Kolkata")


@pytest.fixture(autouse=True)
def send_inline(monkeypatch):
    """The send runs where it is called, so a test reads the fake right after the upload. One
    test below puts the thread back and shows the upload does not wait for it."""
    monkeypatch.setattr(day_in, "DISPATCH", lambda work: work())


def post(client, path: str, **data):
    return client.post(path, data={**data, "csrf_token": token_for(client)}, follow_redirects=False)


def turned_on(client, engine, *, google: bool = False) -> FakeResend:
    """Mail on, an address, and the switch turned on by its own form."""
    resend = mail_on(client)
    if google:
        give_google(engine)
    else:
        give_recovery_email(engine)
    assert post(client, "/account/day-in-email", on="on").status_code == 303
    return resend


def journal_of(engine, day: str = DAY) -> m.Journal:
    with make_session(engine) as sess:
        return sess.scalars(
            select(m.Journal)
            .where(m.Journal.period_start == day, m.Journal.period_end == day)
            .order_by(m.Journal.version_no.desc())
        ).first()


# ---------- gate 1: off by default, one switch, a record of the words and the time


def test_off_for_a_trader_and_a_new_one(client, engine):
    assert switch_of(engine) == (False, None, None)
    with make_session(engine) as sess:  # a trader written with nothing said about the switch
        sess.add(m.Trader(display_name="New", login_id="new-one", password_hash="x"))
        sess.commit()
    assert switch_of(engine, "new-one") == (False, None, None)


def test_the_migration_writes_off_for_every_existing_trader():
    text = open("migrations/versions/0052_day_in_email.py", encoding="utf-8").read()
    assert 'down_revision = "0051"' in text
    assert re.search(r'"day_in_email_on".*nullable=False.*server_default=sa\.false\(\)', text, re.S)


def test_account_carries_one_switch_with_its_signed_words(client, engine):
    mail_on(client)
    give_recovery_email(engine)
    page = client.get("/account").text
    assert page.count('role="switch"') == 1
    assert SWITCH in page
    assert LINE.replace("'", "&#39;") in page or LINE in page
    assert ADD_FIRST not in page
    assert 'aria-checked="false"' in page


def test_one_tap_turns_it_on_keeping_the_words_version_and_the_time(client, engine):
    mail_on(client)
    give_recovery_email(engine)
    before = datetime.now(UTC)
    answer = post(client, "/account/day-in-email", on="on")
    assert answer.status_code == 303 and answer.headers["location"] == "/account#day-in-email"
    on, wording, at = switch_of(engine)
    assert on is True and wording == day_in.WORDING_VERSION and at is not None
    assert at >= before - timedelta(seconds=1)
    assert 'aria-checked="true"' in client.get("/account").text
    post(client, "/account/day-in-email", on="off")
    assert switch_of(engine)[0] is False


def test_the_words_version_names_the_signed_words():
    """The version kept on the switch stands for these words; a change to them changes it."""
    assert day_in.WORDING_VERSION == "day-in-v1"
    assert (day_in.SWITCH, day_in.LINE, day_in.ADD_FIRST) == (SWITCH, LINE, ADD_FIRST)
    assert (day_in.SUBJECT, day_in.BUTTON, day_in.FOOTER) == (SUBJECT, BUTTON, FOOTER)


def test_the_switch_needs_its_form_token(client, engine):
    mail_on(client)
    give_recovery_email(engine)
    refused = client.post("/account/day-in-email", data={"on": "on"}, follow_redirects=False)
    assert refused.status_code == 403
    assert switch_of(engine) == (False, None, None)


def test_with_no_address_it_cannot_be_turned_on_and_says_where_to_add_one(client, engine):
    mail_on(client)
    give_recovery_email(engine, confirmed=False)  # not confirmed: not his address yet
    page = client.get("/account").text
    assert ADD_FIRST.replace("›", "&rsaquo;") in page or ADD_FIRST in page
    assert re.search(r'role="switch"[^>]*disabled', page)
    post(client, "/account/day-in-email", on="on")
    assert switch_of(engine) == (False, None, None)


def test_without_the_key_there_is_no_switch(client, engine):
    give_recovery_email(engine)
    assert SWITCH not in client.get("/account").text
    assert post(client, "/account/day-in-email", on="on").status_code == 404
    assert switch_of(engine) == (False, None, None)


# ---------- gate 2: right after an upload or a fetch, one a day, never twice, never answered


def test_an_upload_that_brings_an_unanswered_day_sends_one_email(client, engine):
    resend = turned_on(client, engine)
    assert upload(client, content=_two_days()).status_code == 303
    assert len(resend.sent) == 1
    assert resend.sent[0]["to"] == [RECOVERY]
    assert sent_days(engine) == [DAY]


def test_at_any_hour(client, engine):
    """No quiet hours: a day is due at two in the morning as at noon."""
    turned_on(client, engine)
    upload(client, content=_two_days())
    with make_session(engine) as sess:
        sess.query(m.DayInEmailSent).delete()
        sess.commit()
        trader = trader_row(sess)
        journal = sess.get(m.Journal, journal_of(engine).id)
        for hour in (2, 12, 23):
            at = datetime(2026, 12, 23, hour, tzinfo=IST)
            assert day_in.due(sess, trader, [journal], at) is journal


def test_at_most_one_email_a_day(client, engine):
    resend = turned_on(client, engine)
    upload(client, DUPES / "clean.csv")  # one day: no day Journal yet, no email
    assert resend.sent == []
    upload(client, content=_two_days())
    assert len(resend.sent) == 1
    with make_session(engine) as sess:  # a later day written the same day
        trader = trader_row(sess)
        later = m.Journal(
            trader_id=trader.id,
            import_id=journal_of(engine).import_id,
            unit=journal_of(engine).unit,
            period_start="2026-10-15",
            period_end="2026-10-15",
            version_no=1,
            generated_at=datetime.now(UTC),
            trip_ids="[]",
            sections="{}",
        )
        sess.add(later)
        sess.commit()
        day_in.after_import(client.app, sess, trader, [later])
    assert len(resend.sent) == 1


def test_never_twice_for_one_day(client, engine):
    resend = turned_on(client, engine)
    with make_session(engine) as sess:
        sess.add(
            m.DayInEmailSent(
                trader_id=trader_row(sess).id,
                trading_day=DAY,
                journal_id=1,
                sent_at=datetime.now(UTC) - timedelta(days=2),
            )
        )
        sess.commit()
    upload(client, content=_two_days())
    assert resend.sent == []


def test_never_for_a_day_he_has_answered(client, engine):
    resend = mail_on(client)
    give_recovery_email(engine)
    upload(client, content=_two_days())  # switch off: nothing
    assert resend.sent == []
    post(client, "/account/day-in-email", on="on")
    with make_session(engine) as sess:
        trader = trader_row(sess)
        journal = sess.get(m.Journal, journal_of(engine).id)
        remember.record(
            sess, trader=trader, journal=journal, answer=remember.NO, on=datetime.now(UTC).date()
        )
        sess.commit()
        day_in.after_import(client.app, sess, trader, [journal])
    assert resend.sent == []


def test_only_while_the_switch_is_on(client, engine):
    resend = turned_on(client, engine)
    post(client, "/account/day-in-email", on="off")
    upload(client, content=_two_days())
    assert resend.sent == []


def test_nothing_is_sent_without_the_record_of_the_words(client, engine):
    resend = mail_on(client)
    give_recovery_email(engine)
    with make_session(engine) as sess:  # on, but with no record of what he saw or when
        trader_row(sess).day_in_email_on = True
        sess.commit()
    upload(client, content=_two_days())
    assert resend.sent == []


def test_a_broker_fetch_that_brings_a_day_sends_it(client, engine):
    from services.production.accounts import broker_connection as bc

    resend = turned_on(client, engine)
    with make_session(engine) as sess:
        trader = trader_row(sess)
        bc.grant(sess, trader)
        bc.store_key(
            sess,
            trader,
            "dhan",
            made_up_token(),
            __import__("os").environ["SCOPE_FILE_KEY"],
            expires_at=datetime.now(UTC) + timedelta(hours=20),
        )
        sess.commit()
    client.app.state.dhan_transport = FakeDhan(CLEAN_AS_API)
    client.get("/", follow_redirects=False)  # opening Scope fetches
    assert journal_of(engine) is not None, "control: the fetch wrote the day's Journal"
    assert len(resend.sent) == 1
    assert sent_days(engine) == [DAY]


# ---------- gate 3: only the signed words; its links; the sender; no key, nothing fails


def test_the_email_holds_only_the_signed_words_and_its_two_links(client, engine):
    resend = turned_on(client, engine)
    upload(client, content=_two_days())
    (email,) = resend.sent
    assert email["subject"] == SUBJECT
    journal = journal_of(engine)
    open_link = f"{PUBLIC}/email/day-in/open/{journal.id}"
    lines = email["text"].rstrip("\n").split("\n")
    assert lines[:5] == [LEAD, "", BUTTON, open_link, ""]
    assert lines[5] == FOOTER
    assert lines[6].startswith(f"{PUBLIC}/email/day-in/off?token=")
    assert len(lines) == 7


def test_the_email_carries_no_figure_result_or_instrument(client, engine):
    resend = turned_on(client, engine)
    upload(client, content=_two_days())
    words = resend.sent[0]["text"]
    for never in ("₹", "WIDGETOIL", "CALL", "profit", "loss", "lost", "won", "P&L", "Rs"):
        assert never not in words
    assert resend.sent[0]["from"] == "Scope by PlusEV <no-reply@plusev.in>"


def test_its_link_opens_the_day(client, engine):
    resend = turned_on(client, engine)
    upload(client, content=_two_days())
    link = resend.link("/email/day-in/open/")
    answer = client.get(link, follow_redirects=False)
    assert answer.status_code == 303
    assert answer.headers["location"] == f"/journals/{journal_of(engine).id}"


def test_signed_out_its_link_signs_in_first_then_opens_the_day(client, engine):
    resend = turned_on(client, engine)
    upload(client, content=_two_days())
    link = resend.link("/email/day-in/open/")
    client.cookies.clear()
    stop = client.get(link, follow_redirects=False)
    assert stop.status_code == 303 and stop.headers["location"] == "/login"
    signed = post(client, "/login", login_id=worlds.LOGIN_ID, password=worlds.PASSWORD)
    assert signed.status_code == 303
    assert signed.headers["location"] == f"/journals/{journal_of(engine).id}"
    # once: the next sign-in goes where it always went
    client.cookies.clear()
    again = post(client, "/login", login_id=worlds.LOGIN_ID, password=worlds.PASSWORD)
    assert not again.headers["location"].startswith("/journals/")


def test_signed_out_its_link_through_google_sign_in_opens_the_day(client, engine):
    """The same return as the password sign-in, by Continue with Google (the account found by
    the Google account's id, as tests.helpers.day_in.give_google stores it)."""
    resend = turned_on(client, engine, google=True)
    upload(client, content=_two_days())
    link = resend.link("/email/day-in/open/")
    client.cookies.clear()
    assert client.get(link, follow_redirects=False).headers["location"] == "/login"
    google_on(client)
    signed = come_back(client, sub=GOOGLE_SUB, email=GOOGLE)
    assert signed.status_code == 303
    assert signed.headers["location"] == f"/journals/{journal_of(engine).id}"
    assert client.get(signed.headers["location"]).status_code == 200


def test_a_return_cookie_naming_anything_but_a_journal_is_ignored():
    assert day_in.return_to("/journals/12") == "/journals/12"
    for other in ("https://elsewhere.example/journals/1", "//elsewhere", "/admin", "", None):
        assert day_in.return_to(other) is None


def test_its_footer_turns_it_off_without_signing_in(client, engine):
    resend = turned_on(client, engine)
    upload(client, content=_two_days())
    off = resend.link("/email/day-in/off")
    client.cookies.clear()
    assert client.get(off, follow_redirects=False).status_code == 200
    assert switch_of(engine)[0] is True, "opening the link is not the tap (1416)"
    answer = client.post(off, follow_redirects=False)
    assert answer.status_code == 200
    assert switch_of(engine)[0] is False


def test_the_footers_token_does_nothing_else_and_a_forged_one_nothing(client, engine):
    turned_on(client, engine)
    secret = client.app.state.settings.secret_key
    with make_session(engine) as sess:
        trader_id = trader_row(sess).id
    client.cookies.clear()
    # a recovery email's confirming token, or one made with another key, is not an off token
    reset = recovery.confirm_token(trader_id, "someone@example.com", secret)
    for bad in (reset, day_in.off_token(trader_id, "another-secret-key"), "", "nonsense"):
        assert client.get(f"/email/day-in/off?token={bad}").status_code == 404
    assert switch_of(engine)[0] is True
    assert day_in.off_for(day_in.off_token(trader_id, secret), secret) == trader_id
    # nor does the off token open anything: no session comes with it
    client.get(f"/email/day-in/off?token={day_in.off_token(trader_id, secret)}")
    assert client.get("/account", follow_redirects=False).headers["location"] == "/login"


def test_without_the_key_nothing_is_sent_and_nothing_fails(client, engine, monkeypatch):
    resend = FakeResend()
    client.app.state.mail_transport = resend
    give_recovery_email(engine)
    with make_session(engine) as sess:  # the switch was on when the key was taken away
        trader = trader_row(sess)
        trader.day_in_email_on = True
        trader.day_in_email_wording = day_in.WORDING_VERSION
        trader.day_in_email_on_at = datetime.now(UTC)
        sess.commit()
    assert upload(client, content=_two_days()).status_code == 303
    assert resend.sent == [] and sent_days(engine) == []


def test_resend_refusing_never_fails_the_upload(client, engine, caplog):
    turned_on(client, engine)
    client.app.state.mail_transport = FakeResend(status=500)
    with caplog.at_level(logging.WARNING):
        assert upload(client, content=_two_days()).status_code == 303
    assert RECOVERY not in caplog.text and "re_test_key" not in caplog.text


def test_a_failure_choosing_the_day_never_fails_the_upload(client, engine, monkeypatch):
    turned_on(client, engine)

    def broken(*args, **kwargs):
        raise RuntimeError("something broke")

    monkeypatch.setattr(day_in, "due", broken)
    assert upload(client, content=_two_days()).status_code == 303
    assert journal_of(engine) is not None


def test_the_upload_does_not_wait_for_the_send(client, engine, monkeypatch):
    monkeypatch.setattr(day_in, "DISPATCH", day_in._in_the_background)
    hold = threading.Event()
    turned_on(client, engine)
    resend = FakeResend(hold=hold)
    client.app.state.mail_transport = resend
    assert upload(client, content=_two_days()).status_code == 303
    assert resend.sent == [], "the upload answered while Resend was still being asked"
    hold.set()
    assert resend.done.wait(timeout=10)
    assert len(resend.sent) == 1


# ---------- gate 4: his recovery email, else his Google email, never another


def test_to_his_google_email_when_he_has_no_recovery_email(client, engine):
    resend = turned_on(client, engine, google=True)
    upload(client, content=_two_days())
    assert [e["to"] for e in resend.sent] == [[GOOGLE]]


def test_his_recovery_email_first_when_he_has_both(client, engine):
    give_google(engine)
    resend = turned_on(client, engine)
    upload(client, content=_two_days())
    assert [e["to"] for e in resend.sent] == [[RECOVERY]]


def test_an_unconfirmed_recovery_email_is_never_mailed(client, engine):
    give_recovery_email(engine, confirmed=False)
    resend = turned_on(client, engine, google=True)
    upload(client, content=_two_days())
    assert [e["to"] for e in resend.sent] == [[GOOGLE]]


def test_with_his_address_gone_nothing_is_sent(client, engine):
    resend = turned_on(client, engine)
    with make_session(engine) as sess:
        sess.query(m.RecoveryEmail).delete()
        sess.commit()
    upload(client, content=_two_days())
    assert resend.sent == []


# ---------- his account deleted: the days mailed go with it


def test_the_days_mailed_are_his_record_and_go_with_his_account(client, engine):
    import json

    from services.production.accounts import deletion
    from services.production.accounts.file_store import FileStore

    turned_on(client, engine)
    upload(client, content=_two_days())
    assert sent_days(engine) == [DAY], "control: a day was mailed"
    settings = client.app.state.settings
    store = FileStore(root=settings.file_store, key=settings.file_key)
    with make_session(engine) as sess:
        held = trader_row(sess)
        trader_id = held.id
        record = deletion.delete_trader(sess, store, trader=held)
        sess.commit()
        assert deletion.nothing_remains(sess, store, trader_id) == []
        assert json.loads(record.what_removed)["rows"]["day_in_email_sent"] == 1
        assert RECOVERY not in f"{record.what_removed} {record.what_retained}"
    assert sent_days(engine) == []
