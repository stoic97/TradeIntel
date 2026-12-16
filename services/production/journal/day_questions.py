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
- The order and timing of the day: the pace after the open, going straight back
  in, size steps with their times, switching sides and the last hour, each from times, sizes
  and sides only, and each a pattern across two or more trades. They come after 915's own in
  the order of preference. Where one needs a line to cross, the line is his own median from
  his record (``context``, from ``journal/day_timing.medians``) or the instrument's session,
  never a number of ours. A trade carries its timing only when ``day_timing.enrich`` added it;
  without it these kinds stay silent. "Your first trade came N minutes after the open" is not
  written: the first card shows its time, so it fails the card rule above.
tests/unit/journal/test_day_questions_915.py checks every sentence this module can write
over more than a thousand days.

Ask, never score (founder, 12 Nov 2026): nothing pairs an answer with a result.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from itertools import pairwise

from services.shared.market.series import EVENING_OPENS

MAX_QUESTIONS = 3
"""The most candidates one day offers. The page asks only the first (taps.DAY_QUESTIONS)."""
OPENING_MINUTES = 30
"""The day's pace counts the trades within 30 minutes of the session's open, and its sentence
says so (gate 3 as amended on the ticket)."""
SIDE_PAIRS = (("calls", "puts"), ("long", "short"))


@dataclass(frozen=True)
class DayQuestion:
    key: str
    text: str


def _times(n: int) -> str:
    return f"{n} more {'time' if n == 1 else 'times'}"


def _lots(value) -> str:
    return f"{value:g} {'lot' if value == 1 else 'lots'}"


def _span(minutes: float) -> str:
    """Whole minutes, and hours from an hour on: "2 minutes", "1 hour 15 minutes"."""
    m = int(minutes)
    if m < 60:
        return f"{m} {'minute' if m == 1 else 'minutes'}"
    h, r = divmod(m, 60)
    hours = f"{h} {'hour' if h == 1 else 'hours'}"
    return hours if not r else f"{hours} {r} {'minute' if r == 1 else 'minutes'}"


def _timed(trades: list[dict]) -> list[dict]:
    return sorted((t for t in trades if t.get("entry") is not None), key=lambda t: t["entry"])


def _by_session(trades: list[dict]) -> list[list[dict]]:
    """The timed trades of each exchange session, in the order the sessions were first traded.
    A trade without a session (no profile) is in none. A sentence about the open or the last
    hour reads one of these, so it never mixes one exchange's open or close with another's
    trades, nor MCX's evening with its day."""
    out: dict[tuple, list[dict]] = {}
    for t in _timed(trades):
        if t.get("session") is not None and t.get("opens") is not None:
            out.setdefault(t["session"], []).append(t)
    return list(out.values())


def _since_open(t: dict) -> float:
    """Minutes from the open of the trade's own session to its entry."""
    opened = datetime.combine(t["entry"].date(), t["opens"], t["entry"].tzinfo)
    return (t["entry"] - opened).total_seconds() / 60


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
        f"After the day's biggest loss you traded {_times(len(trades) - 1 - at)}.",
    )


def _size_up(trades: list[dict]) -> DayQuestion | None:
    sized = [t for t in trades if t["lots"] is not None]
    if len(sized) < 2 or max(t["lots"] for t in sized) <= sized[0]["lots"]:
        return None
    first, top = sized[0], max(sized, key=lambda t: t["lots"])
    text = f"Your size went from {_lots(first['lots'])} to {_lots(top['lots'])}"
    if first.get("entry") is not None and top.get("entry") is not None:  # when, from the timing
        text += f" between {first['entry']:%H:%M} and {top['entry']:%H:%M}"
    return DayQuestion("size_up", text + ".")


def _pace(trades: list[dict]) -> DayQuestion | None:
    """Trades opened within 30 minutes of their session's open, when one session holds two or
    more of them."""
    for session in _by_session(trades):
        early = [t for t in session if 0 <= _since_open(t) < OPENING_MINUTES]
        if len(early) >= 2:
            return DayQuestion(
                "pace",
                f"You took {len(early)} trades in the "
                f"{_span(OPENING_MINUTES)} after {early[0]['opens']:%H:%M}.",
            )
    return None


def _back_in(trades: list[dict], context: dict) -> DayQuestion | None:
    """The day's shortest gap from a close to the next trade (the next opened after it closed,
    the B2 rule), when below his own median gap."""
    median_gap = context.get("median_gap")
    timed = _timed(trades)
    gaps = []
    for i, trade in enumerate(timed):
        nxt = next((t for t in timed[i + 1 :] if t["entry"] > trade["exit"]), None)
        if nxt is not None:
            gaps.append((nxt["entry"] - trade["exit"]).total_seconds() / 60)
    if median_gap is None or not gaps or min(gaps) >= median_gap:
        return None
    gap = min(gaps)
    if gap < 1:
        return DayQuestion(
            "back_in", "Your next trade came within a minute of you closing the one before."
        )
    return DayQuestion(
        "back_in", f"Your next trade came {_span(gap)} after you closed the one before."
    )


def _switching(trades: list[dict]) -> DayQuestion | None:
    """How often consecutive trades changed side, calls and puts or long and short."""
    sides = [t["side"] for t in _timed(trades) if t.get("side")]
    best: tuple[int, tuple[str, str]] | None = None
    for pair in SIDE_PAIRS:
        run = [s for s in sides if s in pair]
        n = sum(1 for a, b in pairwise(run) if a != b)
        if n and (best is None or n > best[0]):
            best = (n, pair)
    if best is None:
        return None
    n, (a, b) = best
    return DayQuestion(
        "switching",
        f"You switched between {a} and {b} {n} {'time' if n == 1 else 'times'} that day.",
    )


def _which_last_hour(t: dict) -> str:
    """Whose last hour: MCX's day session closes where its evening opens, and he may know crude
    trades on into the evening, so that session is named with its close. An NSE day and MCX's
    evening read "the session"."""
    if t["session"] == ("MCX", "day") and t["closes"] == EVENING_OPENS:
        return f"the last hour of MCX's day session, before {EVENING_OPENS:%H:%M}"
    return "the last hour of the session"


def _last_hour(trades: list[dict]) -> DayQuestion | None:
    """Trades opened in the last hour of their session, when one session holds two or more: one
    trade's time is on its card."""
    for session in _by_session(trades):
        late = []
        for t in session:
            closes = datetime.combine(t["entry"].date(), t["closes"], t["entry"].tzinfo)
            if closes - timedelta(hours=1) <= t["entry"] < closes:
                late.append(t)
        if len(late) >= 2:
            return DayQuestion(
                "last_hour", f"You opened {len(late)} trades in {_which_last_hour(late[0])}."
            )
    return None


def questions_for(
    trades: list[dict], context: dict | None = None, *, run_said: bool = False
) -> list[DayQuestion]:
    """The day's candidates, in this order of preference. A day whose only facts are on its
    cards - a one-trade day among them - offers none, and its cards ask instead. ``run_said``:
    the page shows the second-loss line, so the day offers none and its cards keep the taps.
    ``context``: his own medians; without them the median kinds stay silent."""
    if run_said or len(trades) < 2:
        return []
    context = context or {}
    found = [
        _loss_run(trades),
        _after_biggest_loss(trades),
        _size_up(trades),
        # after 915's own, the day's order and timing
        _pace(trades),
        _back_in(trades, context),
        _switching(trades),
        _last_hour(trades),
    ]
    return [q for q in found if q is not None][:MAX_QUESTIONS]
