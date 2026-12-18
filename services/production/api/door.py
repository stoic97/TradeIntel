"""The door's words: one sentence on what Scope is, the two ways in, and the few lines under them.

One place, so the door, its tests and the pages that will carry the same sentence (the card a
pasted link shows, plusev.in/scope) read the same words. The sentence waits for the founder's
signature; every other new line here waits for D9. The question the door used to ask first
(TICKET-914) went on the founder's ruling of 18 Dec 2026: "Remove it".
"""

from __future__ import annotations

SENTENCE = (
    "Scope reads your broker's trade file and shows where your results came from, trade by trade."
)
"""What Scope is, in one sentence: no promise, no comparison, nothing about returns."""

USE = ("Use my tradebook", "/signup")
DEMO = ("See a demo", "/sample")
"""The two buttons, each one tap: the sign-up screen, and the sample report."""

LINES: tuple[str, ...] = (
    "Brokers: Dhan and Groww.",
    "We don't ask for your broker login.",
    "No buy or sell calls. Free today.",
    "No third party receives your file. Delete everything whenever you want.",
)
"""At most four short lines under the buttons."""

MORE = ("More about Scope", "https://plusev.in/scope")
"""The one link, for the rest."""

CONTACT = "team@plusev.in"
"""Where a trader who forgot his password reaches us: a reset is an admin's step."""


def register(env) -> None:
    """The door's words, to every template that draws the door or sign-in."""
    import sys

    env.globals["door"] = sys.modules[__name__]
