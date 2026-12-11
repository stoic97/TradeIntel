"""TICKET-915: the day's questions, written from that day's own trades.

This module offers the candidates in order of preference; the page asks the first one, inside
the day's three taps (journal/taps.py; Pawan, 7 Dec 2026).

The rules every question is held to (gate 2, and they go in the PR):
- It describes and never leads. "Why did you revenge trade?" is a verdict wearing a question
  mark. Each question is a plain sentence about what his file shows - no cause, no grade, no
  advice, no money - and all we ask of it is "Did you know this?".
- It may name a counted fact about a trade (it lost, it was the day's biggest loss) so he
  knows which trade is meant. It never states the day's outcome - how far up or down the day
  went, or how it finished - because the day's shape and its sentence wait for his answer
  (Pawan, 7 Dec 2026).
- It never asks what one visible card already shows. A trade card shows its result, size and
  time from the start, so "Your first trade lost" or "You took one trade this day, at 2 lots"
  would be read off the page, not remembered: data entry, not a question (Pawan, 7 Dec 2026).
  What stays is a pattern across the trades that no single card states.
- It never repeats a line already on the page. When the day shows the second-loss line, which
  names the day's losing run, the day asks no question at all (rikk, 7 Dec 2026): another
  candidate in the run question's place would ask about the same run from another angle, so
  the day's taps go to the cards.
tests/unit/journal/test_day_questions_915.py checks every sentence this module can write
over more than a thousand days.

Ask, never score (founder, 12 Nov 2026): nothing pairs an answer with a result.
"""

from __future__ import annotations

from dataclasses import dataclass

MAX_QUESTIONS = 3
"""The most candidates one day offers. The page asks only the first (taps.DAY_QUESTIONS)."""


@dataclass(frozen=True)
class DayQuestion:
    key: str
    text: str


def _times(n: int) -> str:
    return f"{n} more {'time' if n == 1 else 'times'}"


def _lots(value) -> str:
    return f"{value:g} {'lot' if value == 1 else 'lots'}"


def _loss_run(trades: list[dict]) -> DayQuestion | None:
    best = run = 0
    for trade in trades:
        run = run + 1 if trade["net"] < 0 else 0
        best = max(best, run)
    if best < 2:
        return None
    return DayQuestion("loss_run", f"You had {best} losing trades in a row.")


def _after_biggest_loss(trades: list[dict]) -> DayQuestion | None:
    losses = [(t["net"], i) for i, t in enumerate(trades) if t["net"] < 0]
    if not losses:
        return None
    at = min(losses)[1]
    if at in (0, len(trades) - 1):
        return None
    return DayQuestion(
        "after_biggest_loss",
        f"After the day's biggest loss you traded {_times(len(trades) - 1 - at)}.")


def _size_up(trades: list[dict]) -> DayQuestion | None:
    sized = [t["lots"] for t in trades if t["lots"] is not None]
    if len(sized) < 2 or max(sized) <= sized[0]:
        return None
    return DayQuestion("size_up", f"Your size went from {_lots(sized[0])} to {_lots(max(sized))}.")


def questions_for(trades: list[dict], *, run_said: bool = False) -> list[DayQuestion]:
    """The day's candidates, in this order of preference. A day whose only facts are on its
    cards - a one-trade day among them - offers none, and its cards ask instead. ``run_said``:
    the page shows the second-loss line, so the day offers none and its cards keep the taps."""
    if run_said:
        return []
    found = [_loss_run(trades), _after_biggest_loss(trades), _size_up(trades)]
    return [q for q in found if q is not None][:MAX_QUESTIONS]