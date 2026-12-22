"""The Journal's tracker: numbers only his look-back taps can make.

His file knows every exit; it cannot know whether the exit was at his stop or target, or whether
he could say why he took the trade. Only his answers can. So these are counted from his answers
(``fields.answers_by_trip``) on the trades of his record, every time the page is read, and never
stored.

- "Ended at your stop or target": of his trades answered "How did it end?" with At my stop, At my
  target or I closed it, the share at his stop or target, per 100.
- "Remembered why": of his trades answered "What was the trade?", the share not "Don't remember",
  per 100.

Both are read over his last 10 days looked back at (a day with at least one answered trade), and
set against all his look-back days before them once there are 11 or more. "How did it end?" is
one of ``fields.COUNTED``, so its two sides may stand beside what made money. His reason is
counted on its own and never beside a result: ask, never score (founder, 12 Nov 2026).

Every threshold is a named constant here, and every sentence a trader reads about these numbers
is written here once.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from services.production.api import scope_map as SM
from services.production.journal import fields
from services.production.mirror import metrics as mx

SHOWS_FROM = 10
"""Answers of its question before a number shows."""

WINDOW_DAYS = 10
"""His last days looked back at, the window each number is read over."""

TREND_FROM_DAYS = WINDOW_DAYS + 1
"""Days looked back at before up or down shows: the window and at least one day before it."""

MADE_MONEY_FROM = 10
"""Trades on each side of "How your trades ended" before what made money shows."""

NAMED_FROM = 10
"""Named trades (a reason other than "Don't remember") before the reason shares show."""

LATELY_FROM = 10
"""Named trades in the window, and before it, each, before "lately" compares them."""

PLAN = frozenset({"stop", "target"})
CLOSED = "closed"
ENDED = PLAN | {CLOSED}
"""The answers to "How did it end?" that count: held to expiry was not his to choose, and
"Don't remember" is left out of every rate (fields.DONT_REMEMBER)."""

# ---------- The words (D9, awaiting rikk's sign-off on the ticket) ----------

PLAN_TITLE = "Ended at your stop or target"
PLAN_WHAT = "Not closed by hand"
REMEMBERED_TITLE = "Remembered why"
REMEMBERED_WHAT = "Trades you could say why you took"
UP = "▲ from {n}"
DOWN = "▼ from {n}"
SAME = "same as before"
BASIS = "Your last 10 days looked back at, against the days before them."
PLAN_LOCKED_TITLE = "How many of your trades end at your stop or target?"
PLAN_LOCKED = 'Only your answers can tell. {n} more to "How did it end?" and Scope starts counting.'
PLAN_LOCKED_WIDE = (
    'Your file can\'t tell these; only your answers can. Answer "How did it end?" on {n} more '
    "trades and Scope fills them in. Then, week by week, you see them move."
)
TREND_SOON = "Up or down shows after {n} more days looked back at"
REMEMBERED_LOCKED = (
    'Answer "What was the trade?" on {n} more trades to see how often you can say why you took one.'
)
ENDED_UNDER = "All your answers so far. Only your look-backs can show these."
SIDE_PLAN = "At my stop or target"
SIDE_CLOSED = "I closed it myself"
MADE_MONEY = "{n} made money"
MADE_MONEY_SOON = (
    "How many of each made money shows once each side has 10 trades, so a few trades can't "
    "mislead you."
)
ENDED_LOCKED = (
    'Answer "How did it end?" on {n} more trades to see how many ended at your stop or target, '
    "against the ones you closed by hand, and how many of each made money."
)
MIX_TITLE = "What you called your trades"
MIX_LATELY = "{a}% → {b}% lately"
MIX_BASIS = "Share of the trades you named, all your answers so far."
MIX_BASIS_LATELY = '"Lately": your days looked back at before your last 10 → your last 10.'
MIX_SOON = (
    "Name 10 trades in your last 10 days and 10 before them, and you'll see how this changes."
)
MIX_NEVER_BESIDE = "Your own words, never set beside a result."
MIX_LOCKED = (
    'Answer "What was the trade?" on {n} more trades to see which kinds of trade you take most, '
    "and how that changes."
)


def _for(sentence: str, n: int) -> str:
    """The sentence as it reads for ``n``: "1 more trade", "2 more trades"."""
    if n == 1:
        return sentence.replace("{n} more trades", "{n} more trade").replace(
            "{n} more days", "{n} more day"
        )
    return sentence


def say(sentence: str, n: int) -> str:
    """One of the sentences above with its count in place."""
    return _for(sentence, n).replace("{n}", str(n))


def parts(sentence: str, n: int) -> tuple[str, str]:
    """The sentence's words before and after its count, so a page can mark the count as a figure."""
    before, _, after = _for(sentence, n).partition("{n}")
    return before, after


def say_lately(before: int, lately: int) -> str:
    return MIX_LATELY.replace("{a}", str(before)).replace("{b}", str(lately))


# ---------- The numbers ----------


@dataclass(frozen=True)
class Number:
    """One tracker number. ``now`` is over his last 10 days looked back at; ``before`` over the
    days before them, set only once up or down shows."""

    question: str  # the question that fills it, as the day asks it
    shown: bool
    now: int | None  # per 100
    need: int  # answers still needed before it shows
    before: int | None  # per 100
    trend: str | None  # "up", "down" or "same"


@dataclass(frozen=True)
class Side:
    """One side of "How your trades ended": a count of trades, and, once each side holds enough,
    how many made money. ``fields.COUNTED`` lets "How did it end?" stand beside a result."""

    key: str  # "plan" or "closed"
    label: str
    trades: int
    made_money: int | None


@dataclass(frozen=True)
class Reason:
    """One reason's share of his named trades. Never a result beside it."""

    value: str
    label: str
    share: int  # per 100 of all named trades
    before: int | None  # per 100 of named trades before the window, when "lately" shows
    lately: int | None  # per 100 of named trades in the window, when "lately" shows


@dataclass(frozen=True)
class Tracker:
    plan: Number
    remembered: Number
    days: int  # days looked back at
    trend_need: int  # more days looked back at before up or down shows
    sides: tuple[Side, Side]
    made_money_shows: bool
    reasons: tuple[Reason, ...]
    named: int
    reasons_need: int
    reasons_compare: bool


def _per_100(part: int, whole: int) -> int | None:
    """A share as a whole number of 100, rounded half up as a person says it; None of nothing."""
    if not whole:
        return None
    return int((Decimal(100 * part) / Decimal(whole)).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def _trend(now: int | None, before: int | None) -> str | None:
    if now is None or before is None:
        return None
    return "up" if now > before else "down" if now < before else "same"


def _number(
    question: str,
    answers: list[tuple[str, str]],
    counts: Callable[[str], bool],
    hits: Callable[[str], bool],
    recent: set[str],
    trend_shows: bool,
) -> Number:
    """``answers``: (trading day, value) for every answer to its question. ``counts``: whether an
    answer is in the share at all; ``hits``: whether it is the share's part."""
    counted = [(day, v) for day, v in answers if counts(v)]
    need = max(0, SHOWS_FROM - len(counted))
    in_window = [v for day, v in counted if day in recent]
    now = _per_100(sum(1 for v in in_window if hits(v)), len(in_window))
    if need == 0 and now is None:
        # Enough answers, none in his last 10 days looked back at: one more there shows it.
        need = 1
    shown = need == 0
    before = None
    if shown and trend_shows:
        earlier = [v for day, v in counted if day not in recent]
        before = _per_100(sum(1 for v in earlier if hits(v)), len(earlier))
    return Number(
        question=question,
        shown=shown,
        now=now if shown else None,
        need=need,
        before=before,
        trend=_trend(now if shown else None, before),
    )


def count(record: list[mx.Trip], given: dict[str, dict[str, str]]) -> Tracker:
    """The tracker as it stands, counted from his answers on the trades of ``record``.

    Pass the whole record, as ``scope_map.trade_nets`` needs. Answers on trades not in it are not
    counted."""
    by_id = {t.trip_id: t for t in record}
    answered = [(by_id[k], v) for k, v in given.items() if k in by_id and v]
    looked = sorted({t.trading_day for t, _ in answered})
    recent = set(looked[-WINDOW_DAYS:])
    trend_shows = len(looked) >= TREND_FROM_DAYS
    trend_need = max(0, TREND_FROM_DAYS - len(looked))

    exits = [(t.trading_day, a["exit_how"]) for t, a in answered if a.get("exit_how")]
    reasons = [(t.trading_day, a["reason"]) for t, a in answered if a.get("reason")]
    plan = _number(
        fields.QUESTIONS["exit_how"],
        exits,
        lambda v: v in ENDED,
        lambda v: v in PLAN,
        recent,
        trend_shows,
    )
    remembered = _number(
        fields.QUESTIONS["reason"],
        reasons,
        lambda v: True,
        lambda v: v != fields.DONT_REMEMBER,
        recent,
        trend_shows,
    )

    # How your trades ended: all his answers so far, beside the trade's net as every page prints it.
    nets = SM.trade_nets(record)
    ends = [(t, a["exit_how"]) for t, a in answered if a.get("exit_how") in ENDED]
    on_plan = [t for t, v in ends if v in PLAN]
    by_hand = [t for t, v in ends if v == CLOSED]
    made_money_shows = min(len(on_plan), len(by_hand)) >= MADE_MONEY_FROM

    def side(key: str, label: str, trips: list[mx.Trip]) -> Side:
        won = sum(1 for t in trips if nets.get(t.trip_id, t.net) > 0)
        return Side(key, label, len(trips), won if made_money_shows else None)

    # What you called your trades: named trades only, never beside a result.
    named_all = [(day, v) for day, v in reasons if v != fields.DONT_REMEMBER]
    named_recent = [v for day, v in named_all if day in recent]
    named_before = [v for day, v in named_all if day not in recent]
    compare = len(named_recent) >= LATELY_FROM and len(named_before) >= LATELY_FROM
    values = [v for _, v in named_all]
    rows = [
        Reason(
            value=value,
            label=label,
            share=_per_100(values.count(value), len(values)) or 0,
            before=_per_100(named_before.count(value), len(named_before)) if compare else None,
            lately=_per_100(named_recent.count(value), len(named_recent)) if compare else None,
        )
        for value, label in fields.CHOICES["reason"]
        if value != fields.DONT_REMEMBER and values.count(value)
    ]
    # Most named first; a tie keeps the order the day asks them in.
    rows.sort(key=lambda r: -values.count(r.value))

    return Tracker(
        plan=plan,
        remembered=remembered,
        days=len(looked),
        trend_need=trend_need,
        sides=(side("plan", SIDE_PLAN, on_plan), side("closed", SIDE_CLOSED, by_hand)),
        made_money_shows=made_money_shows,
        reasons=tuple(rows),
        named=len(values),
        reasons_need=max(0, NAMED_FROM - len(values)),
        reasons_compare=compare,
    )
