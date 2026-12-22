"""The chips a rule is built from (TICKET-922). Every input is a tap; there is no text box.

**These lists wait for the founder and D9.** The ticket sets them there, not in a
template, so they live here, in one place, and every screen and test reads them. Where
the pre-registered framework already names a rule (``framework_v1.yaml`` ``moves``: two
losses then done for the day, a cap on size), the chips include its values; nothing is
ranked, marked as better, or chosen in advance. A screen shows them in this order, all
alike.

Rupee limits are written in thousands so no large figure sits in code.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class RuleFactor:
    key: str
    label: str  # what the chip row is called
    phrase: str  # the rule in words; {v} is the chip's value as shown
    values: tuple[int, ...]
    unit: str = ""

    noun: str = ""  # what a chip's number counts, said on the chip
    one: str = ""  # the noun for 1

    def shown(self, value: int) -> str:
        if self.key == "day_down":
            return f"₹{value},000"
        if self.key == "last_hour":
            return f"{value:02d}:00"
        return str(value)

    def counts(self, value: int) -> str:
        """The noun for this value: one rule, for the chip and the rule's words alike."""
        return self.one if value == 1 else self.noun

    def chip(self, value: int) -> str:
        """What the button says: the value with what it counts, never a bare number."""
        if not self.noun:
            return self.shown(value)
        return f"{value} {self.counts(value)}"

    def words(self, value: int) -> str:
        """The rule's own name ("At most 3 trades in a day"); {n}, where the phrase has it, is the
        noun said for the value. The one name a rule has: see ``name``."""
        return self.phrase.format(v=self.shown(value), n=self.counts(value))


FACTORS: dict[str, RuleFactor] = {
    f.key: f
    for f in (
        RuleFactor(
            "day_down",
            "Today's limit",
            "Stop for the day once it is down {v}",
            (1, 2, 3, 5, 10, 20),
        ),
        RuleFactor(
            "most_trades",
            "Most trades",
            "At most {v} {n} in a day",
            (1, 2, 3, 4, 5, 6, 8, 10),
            noun="trades",
            one="trade",
        ),
        RuleFactor(
            "losses_in_a_row",
            "What would make me stop",
            "Stop for the day after {v} {n}",
            (1, 2, 3),
            noun="losses in a row",
            one="loss in a row",
        ),
        RuleFactor(
            "last_hour",
            "Hour",
            "No new trade from {v}",
            tuple(range(10, 24)),
        ),
        RuleFactor(
            "most_lots",
            "Size",
            "At most {v} lots a trade",
            (1, 2, 3, 4, 5),
            noun="lots",
            one="lot",
        ),
        RuleFactor(
            "first_minutes",
            "No trades in the first … minutes",
            "No trades in the first {v} {n}",
            (5, 10, 15, 20, 30, 45, 60, 90, 120),
            noun="minutes",
            one="minute",
        ),
    )
}


def name(kind: str | None, value: int | None, saved: str) -> str:
    """A rule's one name, wherever it is shown (Set a rule, a hero screen, Rules, its card,
    Before the session, Home's line): its kind's words with its value, worked out each time, so
    a rule saved before a fix to the words reads as the rule says now. A kind the chips no longer
    hold, or a rule with no value, reads as ``saved``, the words it was saved with."""
    f = FACTORS.get(kind) if kind else None
    if f is None or value is None:
        return saved
    return f.words(value)


FIRST_MINUTES_DEFAULT = 30
"""The value "No trades in the first N minutes" is offered at where a screen offers it (Your focus,
from his own first 30 minutes): the clock's own split, so the offer reads the figure it came from.
Set a rule still chooses nothing for him."""

BEFORE_SESSION: tuple[str, ...] = ("day_down", "most_trades", "losses_in_a_row")
"""Screen A, in this order: today's limit, most trades, what would make me stop."""

REASONS: tuple[str, ...] = ("My setup", "Following a move", "Against a move", "News", "Other")
"""Screen B's reasons, as chips. Neutral words: none is a better reason than another."""

OTHER_BOOK = "Other"

HERO_KINDS: dict[str, tuple[str, ...]] = {
    "clock": ("last_hour", "first_minutes"),
    "after-loss": ("losses_in_a_row", "day_down"),
    "behaviour": ("most_trades", "most_lots"),
    "money": ("day_down", "most_trades"),
    "wins-and-losses": ("day_down", "most_trades"),
}
"""Each hero screen's own kinds of rule, in the order Set a rule shows them first when he comes
from that screen's "Set this as my rule" (the founder's ruling (b) of 20 Dec 2026: the kind
follows the screen). Every other kind follows under one line, all alike. Only the kinds: no
value is ever chosen, ranked or suggested for him."""

FACT_KINDS: dict[str, tuple[str, ...]] = {
    "busiest": ("most_trades",),
    "clock": ("last_hour",),
    "down": ("losses_in_a_row",),
    "size": ("most_lots",),
    "worst-days": ("day_down",),
}
"""The same for the fact pages whose "Set as a rule" step is a button (findings.SETS_A_RULE):
each page's own kind, the subject it is about."""
