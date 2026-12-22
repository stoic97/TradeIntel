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
    if_then: str = ""  # the rule as an if-then line, for Your rules; {v} and {n} as in phrase
    named_by_value: bool = False  # a set rule is named by its words, value and all, not its label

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
        """The rule in words; {n}, where the phrase has it, is the noun said for the value."""
        return self.phrase.format(v=self.shown(value), n=self.counts(value))

    def named(self, value: int) -> str:
        """What a set rule is called where its kind is named (Home's rule line): the row's label,
        or, for a kind whose label leaves its value out ("No trades in the first … minutes"), the
        rule's own words with its value ("No trades in the first 30 minutes")."""
        return self.words(value) if self.named_by_value else self.label

    def if_then_words(self, value: int) -> str:
        """The rule as an if-then line ("If I'm down ₹5,000 → stop for the day"): the same rule
        as ``words``, said as what he does when it comes up."""
        return self.if_then.format(v=self.shown(value), n=self.counts(value))


FACTORS: dict[str, RuleFactor] = {
    f.key: f
    for f in (
        RuleFactor(
            "day_down",
            "Today's limit",
            "Stop for the day once it is down {v}",
            (1, 2, 3, 5, 10, 20),
            if_then="If I'm down {v} → stop for the day",
        ),
        RuleFactor(
            "most_trades",
            "Most trades",
            "At most {v} {n} in a day",
            (1, 2, 3, 4, 5, 6, 8, 10),
            noun="trades",
            one="trade",
            if_then="If I've taken {v} {n} → stop for the day",
        ),
        RuleFactor(
            "losses_in_a_row",
            "What would make me stop",
            "Stop for the day after {v} {n}",
            (1, 2, 3),
            noun="losses in a row",
            one="loss in a row",
            if_then="If I've had {v} {n} → stop for the day",
        ),
        RuleFactor(
            "last_hour",
            "Hour",
            "No new trade from {v}",
            tuple(range(10, 24)),
            if_then="If it's {v} → no new trade",
        ),
        RuleFactor(
            "most_lots",
            "Size",
            "At most {v} lots a trade",
            (1, 2, 3, 4, 5),
            noun="lots",
            one="lot",
            if_then="If I'm sizing a trade → at most {v} {n}",
        ),
        RuleFactor(
            "first_minutes",
            "No trades in the first … minutes",
            "No trades in the first {v} {n}",
            (5, 10, 15, 20, 30, 45, 60, 90, 120),
            noun="minutes",
            one="minute",
            named_by_value=True,
        ),
    )
}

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
