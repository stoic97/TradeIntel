"""The opt-in "Your day is in" email (rikk's ruling as founder, 22 Dec 2026).

**Off until he turns it on.** One switch on /account. Turning it on keeps, on the switch itself
(``trader.day_in_email_*``), the version of the words he saw and when: a per-switch record, so
no consent version changes and no trader is asked again. Nothing is sent without that record.

**When.** Right after an upload or a broker fetch writes a day Journal he has no answer on, at
any hour; at most one email a day, never twice for one day, never for a day he has answered.
The day it names is the newest such day the upload brought.

**Where.** His recovery email once he has confirmed it, else the email of the Google
account he signs in with; never any other address. With neither the switch can't be turned on.

**What.** Only the signed words below and two links: the day (sign-in first if needed) and the
footer's, which turns the switch off without signing in (a signed token good for that alone).
Opening the footer's link changes nothing: a mail scanner or a link preview opens every link in
an email. It shows one button, and the button's POST turns the switch off; a mail app's one-click
unsubscribe (the List-Unsubscribe and List-Unsubscribe-Post headers every email carries) posts
to the same link.
No figure, result, instrument or advice. Sent through the password reset's sender (mail.py);
when its key is not set nothing is sent and nothing fails.

**Never in the way of an upload.** The send runs on a thread of its own after the upload's
answer, and every failure here is logged and swallowed: an email is never a reason an upload
fails or waits.
"""

from __future__ import annotations

import logging
import re
import threading
from collections.abc import Callable
from datetime import UTC, date, datetime

from itsdangerous import BadSignature, URLSafeSerializer
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from services.production.accounts import mail
from services.production.api import formatting
from services.production.db import models as m
from services.production.journal import day_answers, remember
from services.shared.schemas import scope_v1 as s

log = logging.getLogger(__name__)

# D9, signed by rikk as written on the ticket, 22 Dec 2026. Change a word and the version
# below changes with it: the switch keeps the version he saw.
WORDING_VERSION = "day-in-v1"
SWITCH = "Email me when my day is in"
LINE = (
    "One email when your file brings a day you haven't looked back at. Nothing about your "
    "results is in it. Turn it off here or from any email."
)
ADD_FIRST = "Add a recovery email first ›"
SUBJECT = "Your day is in"
BODY = "Your {weekday} {date} is in. 3 taps to look back at it."
BUTTON = "Look back ›"
FOOTER = "You get this because you turned it on in Scope. Turn these emails off ›"

# D9, signed by rikk as founder on TICKET-1416, 23 Dec 2026: the footer link's page. Not the
# switch's words, so the version above stays.
OFF_ASK = "Turn off “Your day is in” emails?"
OFF_BUTTON = "Turn off these emails"
OFF_DONE = "These emails are off."

SWITCH_PATH = "/account/day-in-email"
OPEN_PATH = "/email/day-in/open"
OFF_PATH = "/email/day-in/off"
OFF_SALT = "scope-day-in-email-off"

RETURN_COOKIE = "scope_day_in_return"
"""Where the email's link was going when it had to stop at sign-in: one day Journal's page."""
RETURN_SECONDS = 60 * 60
_A_JOURNAL = re.compile(r"^/journals/\d+$")

WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


# ---------- the switch


def address(sess: Session, trader: m.Trader) -> str | None:
    """His confirmed recovery email, else his Google sign-in email, else None."""
    recovery = sess.scalars(
        select(m.RecoveryEmail).where(m.RecoveryEmail.trader_id == trader.id)
    ).first()
    if recovery is not None and recovery.confirmed_at is not None:
        return recovery.email
    google = sess.scalars(
        select(m.GoogleSignIn).where(m.GoogleSignIn.trader_id == trader.id)
    ).first()
    return google.email if google is not None else None


def is_on(trader: m.Trader) -> bool:
    """On, with the record of the words he saw and when; without the record it is off."""
    return bool(
        trader.day_in_email_on and trader.day_in_email_wording and trader.day_in_email_on_at
    )


def turn_on(sess: Session, trader: m.Trader, at: datetime | None = None) -> bool:
    """Turn it on, keeping the words' version and the time; False, and nothing kept, when there is
    no address to send to."""
    if address(sess, trader) is None:
        return False
    trader.day_in_email_on = True
    trader.day_in_email_wording = WORDING_VERSION
    trader.day_in_email_on_at = at or datetime.now(UTC)
    return True


def turn_off(trader: m.Trader) -> None:
    """Off. The record of when it was turned on stays with the switch until it is on again."""
    trader.day_in_email_on = False


def off_token(trader_id: int, secret_key: str) -> str:
    return URLSafeSerializer(secret_key, salt=OFF_SALT).dumps({"t": trader_id})


def off_for(token: str, secret_key: str) -> int | None:
    """The account a footer link turns off; None if the link is no good."""
    try:
        data = URLSafeSerializer(secret_key, salt=OFF_SALT).loads(token)
    except BadSignature:
        return None
    if not isinstance(data, dict) or not isinstance(data.get("t"), int):
        return None
    return data["t"]


def unsubscribe_headers(off_link: str) -> dict[str, str]:
    """Mail apps' one-click unsubscribe: a mail app posts ``List-Unsubscribe=One-Click`` to the
    footer's own link, which is good for turning these emails off and nothing else."""
    return {
        "List-Unsubscribe": f"<{off_link}>",
        "List-Unsubscribe-Post": "List-Unsubscribe=One-Click",
    }


def return_to(value: str | None) -> str | None:
    """The day Journal the email's link was opening, if the cookie names one; else None."""
    return value if value and _A_JOURNAL.match(value) else None


# ---------- the email


def text(day: str, open_link: str, off_link: str, reconnect: str | None = None) -> str:
    """The email's words. ``reconnect`` is the Dhan reconnect line, only once his Dhan key has
    ended (``dhan_ends.email_line``): this email carries it, and no other email is sent for it."""
    when = date.fromisoformat(day)
    lead = BODY.format(weekday=WEEKDAYS[when.weekday()], date=formatting.day(day))
    again = f"{reconnect}\n\n" if reconnect else ""
    return f"{lead}\n\n{BUTTON}\n{open_link}\n\n{again}{FOOTER}\n{off_link}\n"


def _today(at: datetime) -> date:
    return at.astimezone(formatting.TRADER_ZONE).date()


def due(sess: Session, trader: m.Trader, written: list[m.Journal], now: datetime):
    """The day Journal to send for, or None: the newest day this upload wrote that he has no
    answer on and was never mailed for, while the switch is on and no email went today."""
    if not is_on(trader):
        return None
    days = [j for j in written if j.unit == s.JournalUnit.DAY and j.period_start == j.period_end]
    if not days:
        return None
    sent = sess.scalars(select(m.DayInEmailSent).where(m.DayInEmailSent.trader_id == trader.id))
    mailed = set()
    for row in sent:
        mailed.add(row.trading_day)
        if _today(row.sent_at) == _today(now):
            return None  # one a day
    answered = day_answers.answered_days(sess, trader) | remember.answered_days(sess, trader)
    open_days = [j for j in days if j.period_start not in mailed | answered]
    return max(open_days, key=lambda j: j.period_start) if open_days else None


def _in_the_background(work: Callable[[], None]) -> None:
    threading.Thread(target=work, name="day-in-email", daemon=True).start()


DISPATCH: Callable[[Callable[[], None]], None] = _in_the_background
"""How the send is run: on its own thread, so the upload never waits on Resend."""


def after_import(app, sess: Session, trader: m.Trader, written: list[m.Journal]) -> None:
    """Called where an upload or a broker fetch has committed its Journals. Never raises."""
    try:
        settings = app.state.settings
        if not settings.mail_on or not written:
            return
        now = datetime.now(UTC)
        journal = due(sess, trader, written, now)
        if journal is None:
            return
        to = address(sess, trader)
        if to is None:
            return
        sess.add(
            m.DayInEmailSent(
                trader_id=trader.id,
                trading_day=journal.period_start,
                journal_id=journal.id,
                sent_at=now,
            )
        )
        try:
            sess.commit()
        except IntegrityError:  # another upload of his claimed this day a moment ago
            sess.rollback()
            return
        base = settings.public_url
        off_link = f"{base}{OFF_PATH}?token={off_token(trader.id, settings.secret_key)}"
        # Imported here: dhan_ends reads the Dhan connect route, which imports the broker fetch,
        # which imports this module.
        from services.production.api import dhan_ends

        reconnect = dhan_ends.email_line(sess, trader, base)
        body = text(journal.period_start, f"{base}{OPEN_PATH}/{journal.id}", off_link, reconnect)
        headers = unsubscribe_headers(off_link)
        key = settings.resend_api_key
        transport = getattr(app.state, "mail_transport", None)

        def send() -> None:
            try:
                mail.send(key, to, SUBJECT, body, transport=transport, headers=headers)
            except Exception as failed:  # noqa: BLE001 - an email never fails anything else
                log.warning("day-in email not sent: %s", type(failed).__name__)

        DISPATCH(send)
    except Exception as failed:  # noqa: BLE001 - an upload never fails for its email
        try:
            sess.rollback()
        except Exception:  # noqa: BLE001
            pass
        log.warning("day-in email skipped: %s", type(failed).__name__)
