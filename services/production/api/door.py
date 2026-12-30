"""The door's words: one sentence on what Scope is, the two ways in, and the few lines under them.

One place, so the door, its tests and the pages that will carry the same sentence (the card a
pasted link shows, plusev.in/scope) read the same words. The sentence waits for the founder's
signature; every other new line here waits for D9. The question the door used to ask first
(TICKET-914) went on the founder's ruling of 18 Dec 2026: "Remove it".
"""

from __future__ import annotations

from services.production.api import brokers
from services.production.ctr.intake import outcomes


def listed(names: tuple[str, ...]) -> str:
    """Names as a sentence lists them: "Dhan", "Dhan and Groww", "Dhan, Groww and Zerodha"."""
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"


BROKERS = listed(outcomes.readable_brokers())
"""The brokers whose file Scope reads, from the reader registry (outcomes.readable_brokers): the
upload page's "Works with" says this list."""


def broker_line() -> str:
    """The door's broker line: Connect's cards (brokers.CARDS), in Connect's order, so a card
    added to or taken off Connect is named or dropped here with no other edit."""
    return f"Brokers: {listed(tuple(b.name for b in brokers.CARDS))}."


SENTENCE = (
    "Scope reads your broker's trade file and shows where your results came from, trade by trade."
)
"""What Scope is, in one sentence: no promise, no comparison, nothing about returns."""

USE = ("Use my tradebook", "/signup")
DEMO = ("See a demo", "/sample")
"""The two buttons, each one tap: the sign-up screen, and the sample report."""

BACKUP_DAYS = 29
"""How long a backup copy is said to last, wherever a page says it: the door and the delete pages.
The copies are deleted by deploy/backup.sh (KEEP_DAYS), so the two change together."""

DELETE_EVERYTHING = (
    "Delete everything whenever you want. Your record goes from Scope straight away; "
    f"backup copies are erased within {BACKUP_DAYS} days."
)
"""The promise to delete, signed by the founder as one piece: the first sentence is never said
without the second."""

LINES: tuple[str, ...] = (
    broker_line(),
    "We never ask for your broker password.",
    "No buy or sell calls. Free today.",
    f"No third party receives your file. {DELETE_EVERYTHING}",
)
"""At most four lines under the buttons. The Account page says the two on data as well."""

MORE = ("More about Scope", "https://plusev.in/scope")
"""The one link, for the rest."""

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
