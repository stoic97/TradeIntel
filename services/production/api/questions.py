"""/questions: what traders ask before they hand Scope a tradebook, answered in Scope's words.

Every answer is four sentences or fewer, and every fact in it is read from the code that makes it
true, so a change there changes the page rather than leaving it wrong: the brokers from the
reader registry and brokers.py, the file limit from the journal constants, the table's first day
from the rate table, the history minimum from the report's own minimum. The fixed words are
D9-signed on TICKET-1308.
"""

from __future__ import annotations

from datetime import date

from services.production.api import brokers
from services.production.api.door import listed
from services.production.charges import rates
from services.production.ctr.intake import outcomes
from services.production.journal import constants as k
from services.production.mirror import metrics

__all__ = ["TITLE", "INTRO", "answers", "listed"]

TITLE = "Questions before you start"
INTRO = "What traders ask before they hand us a tradebook, answered from how Scope works today."


def _day(d: date) -> str:
    return f"{d.day} {d.strftime('%B')} {d.year}"


def _brokers() -> str:
    reads = f"Scope reads tradebook files from {listed(outcomes.readable_brokers())}."
    live = tuple(b.name for b in brokers.BROKERS if b.connect)
    if live:
        middle = (
            f"You can also connect {listed(live)}, and your new trades come in each time you "
            "open Scope."
        )
    else:
        middle = (
            "Direct connections are opening one broker at a time; until yours is open, upload "
            "its file."
        )
    return f"{reads} {middle} For every other broker we show where to download its tradebook."


def answers() -> list[tuple[str, str]]:
    """The questions and their answers, in the order the page shows them."""
    mb = k.MAX_UPLOAD_BYTES // (1024 * 1024)
    starts = _day(rates._shipped()[0])
    return [
        (
            "What does Scope do?",
            "Scope reads the trades in your broker's file and shows where your results came "
            "from, trade by trade. It says what happened, in counts and rupees, and leaves the "
            "reading to you. It never says what to buy or sell, and it never places an order.",
        ),
        ("Which brokers can I bring?", _brokers()),
        (
            "My broker isn't on the list. Can I still use Scope?",
            "Choose Other broker and type its name. We show the steps to download its tradebook "
            "and record that you asked. The brokers traders ask for most are the next ones we "
            "read.",
        ),
        (
            "Which trades does Scope read?",
            "Shares, whether closed the same day or held, and futures and options on indices and "
            "stocks. Commodity trades are read where your broker's file carries what we need. A "
            "row we can't read is listed with the reason, never guessed.",
        ),
        (
            "How much history should I bring?",
            "All of it, if you can: every year and every segment you trade. Several files can go "
            "in together, and a trade that sits in two files is counted once. Most pages need "
            f"{metrics.BOOK_ROW_MINIMUM} trades in a group before they say anything about it.",
        ),
        (
            "How big can a file be?",
            f"Up to {mb} MB each. A larger export can be split by year or segment and dropped in "
            "together.",
        ),
        (
            "Is my data safe, and can I delete it?",
            "Your file is stored encrypted, and no third party receives it. Delete everything "
            "from your account page whenever you want: your file, everything built from it and "
            "every Journal go at once, and backups roll off within 30 days.",
        ),
        (
            "Why does connecting Zerodha or Upstox need my own app?",
            "Zerodha and Upstox let an outside service read trades only through an app made on "
            "the trader's own account. You make a free one in their developer pages once, then "
            "sign in on their own page each morning. Scope keeps the app's key and secret "
            "encrypted, never sees your password, and deletes them when you disconnect.",
        ),
        (
            "How are charges worked out?",
            "Each order is charged at the rates in force on its own date: STT, exchange charges, "
            "the SEBI fee, stamp duty and GST, from a dated table of the published rates, plus "
            "your broker's brokerage. Where your broker's own file of charges covers a day, that "
            f"day takes your broker's figures. Trades before {starts}, when the table starts, "
            "stay before charges.",
        ),
        (
            'What does "before charges" mean?',
            "It is what your trades made or lost before brokerage, taxes and exchange fees came "
            "off. A page says so whenever it can't take charges off, so a figure is never shown "
            "as net when it isn't.",
        ),
    ]
