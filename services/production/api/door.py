"""The door's words: Scope's product page, from the line and the two ways in to the promises.

One place, so the door, its tests and the pages that will carry the same sentence (the card a
pasted link shows) read the same words. The sentence waits for the founder's
signature; every other new line here waits for D9. The question the door used to ask first
(TICKET-914) went on the founder's ruling of 18 Dec 2026: "Remove it".
"""

from __future__ import annotations

from services.production.ctr.intake import outcomes


def listed(names: tuple[str, ...]) -> str:
    """Names as a sentence lists them: "Dhan", "Dhan and Groww", "Dhan, Groww and Zerodha"."""
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"


BROKERS = listed(outcomes.readable_brokers())
"""The brokers Scope reads, from the reader registry (outcomes.readable_brokers): the door's
line and the upload page's "Works with" say the same list."""

SENTENCE = (
    "Scope reads your broker's trade file and shows where your results came from, trade by trade."
)
"""What Scope is, in one sentence: no promise, no comparison, nothing about returns."""

USE = ("Use my tradebook", "/signup")
DEMO = ("See a demo", "/sample")
"""The two buttons, each one tap: the sign-up screen, and the sample report."""

LINES: tuple[str, ...] = (
    f"Brokers: {BROKERS}.",
    "We never ask for your broker password.",
    "No buy or sell calls. Free today.",
    "No third party receives your file. Delete everything whenever you want.",
)
"""At most four short lines under the buttons."""

# The door as Scope's product page (rikk's ruling of 19 Dec 2026, replacing the one-screen
# door). Words D9-signed on the ticket.
HEADLINE = "See what your tradebook has been hiding."
"""The door's first line: the words the tab and Home's continue button already say."""

TRUST_LINE = "Read-only. We never ask for your broker password. No buy or sell calls."
"""Under the two buttons, on navy: the three promises a trader asks about first."""

SAMPLE_TAG = "Sample"
"""On the dial in the band: its figures are an invented trader's, never a visitor's."""

VERDICT_LABEL = "Every report opens with one sentence. The sample's:"

FOUND_TITLE = "What Scope found in an invented trader's file"
"""Over four of the sample's findings, each as its own page prints it: the name, one figure, one
plain line and its trades."""

SEE_TRADES = "See the trades ›"

WHY_TITLE = "What Scope adds to your broker's report"
WHY_LEAD = "Your broker gives you a P&L and a list of fills. From the same file, Scope adds:"
ADDS: tuple[tuple[str, str, str | None], ...] = (
    (
        "Where your P&L came from",
        "The days, the books and the trades behind your total.",
        "/sample/chapter/1",
    ),
    (
        "Your patterns",
        "The hours that made you money and the hours that cost you, and how often you win "
        "against what break-even needs.",
        "/sample/chapter/2",
    ),
    (
        "After a loss",
        "How fast you went back in, how big, and whether the same way.",
        "/sample/chapter/3",
    ),
    (
        "Your process",
        "Risk, sizing, under a drop, day control and consistency, counted the way an evaluation "
        "desk reads a trader.",
        None,
    ),
    (
        "Your Journal",
        "Each trading day written up from your trades, with a few questions for you.",
        None,
    ),
    (
        "Every rupee, traceable",
        "Each figure opens to the trades behind it, and says so where your file is silent.",
        None,
    ),
)
"""What Scope does with a broker's file, one tile each, said humbly: what it adds, never what a
broker lacks. A tile with a sample page opens it."""

BRING_TITLE = "Bring your trades in"
CONNECT_TITLE = "Connect your broker"
CONNECT_TAG = "Auto-sync"
CONNECT_LINE = "Connect once. Every trading session's trades come in on their own."
"""rikk's ruling of 19 Dec 2026: said as working for every broker with a connect
tab, the connections being in review and Dhan's live."""
UPLOAD_TITLE = "Or drop its file"
UPLOAD_TAG = "Any broker"
UPLOAD_LINE = "Download your trade file and drop it in. Years of history in one go."
ANY_OTHER = "Any other Indian broker"

QUESTIONS_TITLE = "Questions traders ask"
ALL_QUESTIONS = ("All questions ›", "/questions")
DOOR_QUESTIONS = (
    "What does Scope do?",
    "How much history should I bring?",
    "Which trades does Scope read?",
    "Is my data safe, and can I delete it?",
    'What does "before charges" mean?',
    "My broker isn't on the list. Can I still use Scope?",
)
"""The questions the door opens with, by their own words on /questions. Which
brokers is not among them: the cards above it answer that, and its answer reads the connect
switches, which would contradict the Auto-sync card until they are on."""


def _brokers():
    from services.production.api import brokers  # here, so the words above load without it

    return brokers.BROKERS


AUTO_SYNC = ("zerodha", "dhan", "upstox", "groww", "fyers")
"""The brokers the Auto-sync card names (rikk's rulings of 19 Dec 2026: the
connections in review, Dhan's live, and Fyers added)."""


def connecting() -> tuple:
    """The Auto-sync brokers, in the upload page's order."""
    return tuple(b for b in _brokers() if b.key in AUTO_SYNC)


def file_brokers() -> tuple:
    """Two brokers the connect card does not name, whose file Scope takes, then "any other"."""
    named = {b.key for b in connecting()}
    return tuple(b for b in _brokers() if not b.closed and b.key not in named)[:2]


def questions() -> list[tuple[str, str]]:
    """The door's questions with /questions' own answers, in the door's order."""
    from services.production.api import questions as q

    by = dict(q.answers())
    return [(asked, by[asked]) for asked in DOOR_QUESTIONS if asked in by]


CLOSING = "Start with your own file."
TOUCH = ("Get in touch", "https://plusev.in/contact")
TOUCH_LINE = "Questions about Scope, or about working with us? We read every message."
"""The close of the door, as plusev.in's products page closes: its own words and its link."""

CONTACT = "team@plusev.in"
"""Where a trader who forgot his password reaches us: a reset is an admin's step."""

NAME = "PlusEV Scope"
"""The name a pasted link's card shows."""

CARD_IMAGE = "/static/icons/app-icon-512.png"
"""The card's one image: the app icon already in the repo (no new image in git)."""


def card(request) -> dict[str, str]:
    """What a pasted link of the door, sign-in or the sample shows: the name, the door's
    sentence and the app icon. Nothing of a trader's, no figure.

    Chat apps need absolute addresses. There is no setting for the site's address, so it is
    the request's: behind Caddy, uvicorn trusts its forwarded headers (deploy/scope.service),
    so this is https://scope.plusev.in there. The address drops any query, so a tracking code
    on a shared link is not repeated by the card."""
    base = str(request.base_url).rstrip("/")
    return {
        "title": NAME,
        "description": SENTENCE,
        "image": base + CARD_IMAGE,
        "url": base + request.url.path,
    }


def register(env) -> None:
    """The door's words, to every template that draws the door or sign-in."""
    import sys

    env.globals["door"] = sys.modules[__name__]
