"""Which one-tap questions a Journal day asks: three at most.

Three taps, about twenty seconds, is a page he finishes after the market; thirty-six is a
page he leaves. So a day asks three questions in all, and the rule that picks them is here,
in one place, rather than in a template.

The pay question comes first when the page asks it, then the day's own question (one at most,
TICKET-915: Pawan, 7 Dec 2026, so the cards always keep a tap), and the rest of the three
go to the trades the page asks about (``asking.trades_to_ask``), one question at a time across
them: every asked trade is asked how it ended before any is asked what the trade was. A
second question on the first trade is worth less than the first question on the second.

"How did it end?" comes first (rikk, 22 Dec 2026): it is the answer the Journal's tracker counts
("Ended by your plan"), and with the day question taking a tap it was almost never reached third.
"""

from __future__ import annotations

from collections.abc import Collection, Sequence

MAX_A_DAY = 3

DAY_QUESTIONS = 1
"""The day's own questions a page asks, at most. The cards are where the per-trade behaviours
are asked, so the day question never takes more than one of the three."""

# TICKET-1162: "again" is a CHOICES field kept out of ORDER, so out of the day's three.
ORDER = ("exit_how", "reason", "stop", "target", "planned")
"""A trade's questions in the order they are asked. Every name is a field in fields.CHOICES.
"again" (the re-live question) is left out on purpose: it is asked on the re-live page, after close,
and
never on the Journal day, so it never takes one of the day's three."""


def pick(
    trip_ids: Sequence[str],
    day_questions: int = 0,
    stated: Collection[tuple[str, str]] = (),
) -> list[tuple[str, str]]:
    """(trip_id, field) for each per-trade question the day asks, in the order shown. ``stated``:
    the questions a decision listed on the page already answers (journal/decisions.py), never
    asked; their tap goes to the next question."""
    room = max(MAX_A_DAY - day_questions, 0)
    out = [
        (trip_id, field)
        for field in ORDER
        for trip_id in trip_ids
        if (trip_id, field) not in stated
    ]
    return out[:room]
