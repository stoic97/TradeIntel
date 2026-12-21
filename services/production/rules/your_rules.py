"""Your rules: each rule's days, the trades after its line, and one day's rules, from
``rules.adherence``'s own check. Counts and sums only; nothing here is worked out a second way.

- **A day** under a rule is kept when every trade the rule governed that day kept it, broken when
  any broke it, and "no trades" when it governed none. The day strip shows one square per trading
  day since the rule was set; a day is never coloured by its P&L.
- **After the line** (the founder's amendment of 20 Dec 2026): the trades the rule governed that
  broke it, and only those: the trades after the limit, the loss run or the hour, the trades beyond
  the count or the size. Never the day's earlier trades, which kept it. Each trade's net is the one
  every page prints (``nets``), so a trade that broke several rules is one trade in "P&L on rule
  breaches" (``rule_adherence``), whatever each card says.
- **Keep, change or pause** is asked from his own days only: once a rule has ``ASK_DAYS`` trading
  days with trades under it and is broken on ``ASK_BROKEN`` of them. After he keeps it, only the
  days after that count toward asking again. No value is ever suggested.
- Nothing counts days since a break, and a break is said once: on its day.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from services.production.rules import adherence as A
from services.production.rules import chips

KEPT, BROKEN, NO_TRADES = "kept", "broken", "no-trades"

ASK_DAYS = 10
"""Trading days with trades under a rule before keep, change or pause is asked (the gate's 10)."""
ASK_BROKEN = 6
"""Of those, the days broken before it is asked (the gate's 6)."""


def order(rule: A.Rule) -> tuple[int, object, int]:
    """The chips' own order of kinds, then oldest first: how every list of rules here is drawn."""
    kinds = list(chips.FACTORS)
    return (
        kinds.index(rule.factor) if rule.factor in kinds else len(kinds),
        rule.declared_at,
        rule.id,
    )


def _applies(rule: A.Rule, day: str) -> bool:
    return rule.applies_from <= day and (rule.applies_to is None or day <= rule.applies_to)


def in_force(rules: Sequence[A.Rule], day: str) -> list[A.Rule]:
    """The rule of each kind that applies on this day: the newest set, as adherence picks it."""
    newest: dict[str, A.Rule] = {}
    for r in rules:
        if not _applies(r, day):
            continue
        held = newest.get(r.factor)
        if held is None or (r.declared_at, r.id) > (held.declared_at, held.id):
            newest[r.factor] = r
    return sorted(newest.values(), key=order)


@dataclass(frozen=True)
class Mark:
    """One square of a day strip."""

    day: str
    state: str


@dataclass(frozen=True)
class AfterTheLine:
    trip_ids: tuple[str, ...]  # in the order they opened
    net: Decimal
    made_money: int

    @property
    def n(self) -> int:
        return len(self.trip_ids)


def after_the_line(count: A.Count, nets: Mapping[str, Decimal]) -> AfterTheLine:
    """The trades the rule governed that broke it, with their net and how many made money."""
    ids = tuple(
        c.trip_id for c in sorted(count.trades, key=lambda c: (c.entry_ts, c.trip_id)) if not c.kept
    )
    return AfterTheLine(ids, sum((nets[i] for i in ids), Decimal(0)), sum(nets[i] > 0 for i in ids))


@dataclass(frozen=True)
class Card:
    count: A.Count
    marks: tuple[Mark, ...]
    after: AfterTheLine

    @property
    def rule(self) -> A.Rule:
        return self.count.rule

    @property
    def since(self) -> str:
        return self.rule.applies_from

    @property
    def traded_days(self) -> int:
        """Trading days on which the rule governed a trade."""
        return sum(m.state != NO_TRADES for m in self.marks)

    @property
    def kept_days(self) -> int:
        return sum(m.state == KEPT for m in self.marks)

    @property
    def broken_days(self) -> int:
        return sum(m.state == BROKEN for m in self.marks)

    def days_of(self, state: str) -> frozenset[str]:
        return frozenset(m.day for m in self.marks if m.state == state)


def card(count: A.Count, days: Sequence[str], nets: Mapping[str, Decimal]) -> Card:
    """A rule's card: one square per trading day (``days``, plus any day it governed a trade the
    calendar did not name), each kept, broken or no trades; and the trades after its line."""
    governed: dict[str, list[A.Checked]] = {}
    for c in count.trades:
        governed.setdefault(c.trading_day, []).append(c)
    marks = []
    for day in sorted(set(days) | set(governed)):
        under = governed.get(day, [])
        state = NO_TRADES if not under else (KEPT if all(c.kept for c in under) else BROKEN)
        marks.append(Mark(day, state))
    return Card(count, tuple(marks), after_the_line(count, nets))


@dataclass(frozen=True)
class Ask:
    broken: int
    of: int
    since: str


def ask(c: Card, kept_on: str | None) -> Ask | None:
    """Keep, change or pause: asked once the days since it was set (or since he last kept it) hold
    ``ASK_DAYS`` days with trades under it, ``ASK_BROKEN`` of them broken. None until then."""
    marks = [m for m in c.marks if kept_on is None or m.day > kept_on]
    traded = [m for m in marks if m.state != NO_TRADES]
    broken = sum(m.state == BROKEN for m in traded)
    if len(traded) < ASK_DAYS or broken < ASK_BROKEN:
        return None
    return Ask(broken, len(traded), marks[0].day)


@dataclass(frozen=True)
class DayRow:
    """One rule on one day: kept, broken (where and by which of the day's trades), or no trades."""

    rule: A.Rule
    state: str
    at: str | None  # when the first trade that broke it opened
    trade_no: int | None  # that trade's place among the day's trades, in time order, from 1
    kept: int
    governed: int


def day_trades(trips: Sequence, day: str) -> list:
    """The day's trades in the order they opened: trade 1, trade 2, …"""
    return sorted((t for t in trips if t.trading_day == day), key=lambda t: (t.entry_ts, t.trip_id))


def day_rows(
    counts: Sequence[A.Count],
    day: str,
    trips: Sequence,
    in_force: Sequence[A.Rule] | None = None,
) -> list[DayRow]:
    """Each rule that governed a trade on the day, or, given ``in_force``, each of those rules
    whether or not it governed one yet. In the chips' order of kinds."""
    number = {t.trip_id: i for i, t in enumerate(day_trades(trips, day), start=1)}
    by_rule = {c.rule.id: c for c in counts}
    if in_force is None:
        chosen = [c.rule for c in counts if any(ch.trading_day == day for ch in c.trades)]
    else:
        chosen = list(in_force)
    out = []
    for rule in sorted(chosen, key=order):
        count = by_rule.get(rule.id)
        under = sorted(
            (ch for ch in (count.trades if count else ()) if ch.trading_day == day),
            key=lambda ch: (ch.entry_ts, ch.trip_id),
        )
        broke = [ch for ch in under if not ch.kept]
        if not under:
            out.append(DayRow(rule, NO_TRADES, None, None, 0, 0))
        elif broke:
            first = broke[0]
            out.append(
                DayRow(
                    rule,
                    BROKEN,
                    first.opened,
                    number.get(first.trip_id),
                    len(under) - len(broke),
                    len(under),
                )
            )
        else:
            out.append(DayRow(rule, KEPT, None, None, len(under), len(under)))
    return out


@dataclass(frozen=True)
class Line:
    """Home's line after a session: the day, its rules (breaks first), and its trades."""

    day: str
    rows: tuple[DayRow, ...]
    trades: int

    @property
    def all_kept(self) -> bool:
        return all(r.state == KEPT for r in self.rows)


def home_line(day: str, rows: Sequence[DayRow], trades: int) -> Line:
    """The day's rules as home says them: those it broke first, then those it kept, each in the
    chips' order. A plain statement either way."""
    shown = [r for r in rows if r.state != NO_TRADES]
    broke = [r for r in shown if r.state == BROKEN]
    kept = [r for r in shown if r.state == KEPT]
    return Line(day, tuple(broke + kept), trades)


def trading_days(start: str, end: str, is_open: Callable[[date], bool | None]) -> list[str]:
    """The exchange's trading days from ``start`` to ``end``, as far as its calendar can say: a
    day it cannot speak for ends the list, and is never assumed to be a trading day."""
    out: list[str] = []
    day, last = date.fromisoformat(start), date.fromisoformat(end)
    while day <= last:
        known = is_open(day)
        if known is None:
            break
        if known:
            out.append(day.isoformat())
        day += timedelta(days=1)
    return out


def first_trading_day_of_month(today: date, is_open: Callable[[date], bool | None]) -> bool:
    """Whether today is the month's first trading day: open, with no open day before it."""
    if not is_open(today):
        return False
    day = today.replace(day=1)
    while day < today:
        if is_open(day):
            return False
        day += timedelta(days=1)
    return True
