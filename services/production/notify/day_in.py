"""The opt-in "Your day is in" email (TICKET-1406; rikk's ruling as founder, 22 Dec 2026).

**Off until he turns it on.** One switch on /account. Turning it on keeps, on the switch itself
(``trader.day_in_email_*``), the version of the words he saw and when: a per-switch record, so
no consent version changes and no trader is asked again. Nothing is sent without that record.

**When.** Right after an upload or a broker fetch writes a day Journal he has no answer on, at
any hour; at most one email a day, never twice for one day, never for a day he has answered.
The day it names is the newest such day the upload brought.

**Where.** His recovery email (TICKET-1384) once he has confirmed it, else the email of the Google
account he signs in with; never any other address. With neither the switch can't be turned on.

**What.** Only the signed words below and two links: the day (sign-in first if needed) and the
footer's, which turns the switch off without signing in (a signed token good for that alone).
No figure, result, instrument or advice. Sent through TICKET-1384's sender (accounts/mail.py);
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

log = logging.getLogger(__name__)

# D9, signed by rikk as written on TICKET-1406, 22 Dec 2026. Change a word and the version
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

SWITCH_PATH = "/account/day-in-email"
OPEN_PATH = "/email/day-in/open"
OFF_PATH = "/email/day-in/off"
OFF_SALT = "scope-day-in-email-off"

RETURN_COOKIE = "scope_day_in_return"
"""Where the email's link was going when it had to stop at sign-in: one day Journal's page."""
RETURN_SECONDS = 60 * 60
_A_JOURNAL = re.compile(r"^/journals/\d+$")

WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


# RED (TICKET-1406): the signed words only; nothing below does anything yet.


def address(sess, trader):
    return None


def is_on(trader) -> bool:
    return False


def turn_on(sess, trader, at=None) -> bool:
    return False


def turn_off(trader) -> None:
    return None


def off_token(trader_id: int, secret_key: str) -> str:
    return ""


def off_for(token: str, secret_key: str):
    return None


def return_to(value):
    return None


def due(sess, trader, written, now):
    return None


def _in_the_background(work: Callable[[], None]) -> None:
    threading.Thread(target=work, name="day-in-email", daemon=True).start()


DISPATCH: Callable[[Callable[[], None]], None] = _in_the_background


def after_import(app, sess, trader, written) -> None:
    return None
