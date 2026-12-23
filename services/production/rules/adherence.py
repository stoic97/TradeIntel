"""Kept or broken, trade by trade (TICKET-922). Counts and accounting only.

The pre-registered framework gives no verdict at trader level (``change:
trader_level_verdict: none``), so the "verdict" here is about keeping the rule, never
about what the rule did to his results: "kept on 27 of 30 trades", and before the stated
sample, "Not enough trades yet". Nothing here prices a broken trade or names a saving.

A trade is governed by the newest rule of its factor declared before the trade was
opened, and only on the days that rule applies to. A rule set later never reaches back.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from typing import TYPE_CHECKING

from services.production.api import trade_list as TL

if TYPE_CHECKING:
    from services.production.mirror import metrics as mx
from services.production.rules import chips

VERDICT_AT = 30
"""Trades before a rule's count says more than "not enough trades yet": the framework's
own minimum for a condition (``statistics.minimums.condition``), stated here at the start."""


@dataclass(frozen=True)
class Rule:
    id: int
    factor: str
    value: int
    declared_at: datetime
    applies_from: str
    applies_to: str | None
    text: str


@dataclass(frozen=True)
class Checked:
    trip_id: str
    trading_day: str
    entry_ts: datetime
    kept: bool

    @property
    def opened(self) -> str:
        """The time it opened, in its instrument's zone, as the trade lists write it."""
        return self.entry_ts.strftime("%H:%M")


@dataclass(frozen=True)
class Count:
    rule: Rule
    trades: tuple[Checked, ...]
    fees: Decimal | None  # charges on these trades, when his file carries them
    replaced_at: datetime | None = None
    """When a newer rule of its kind took over every day it had left, so it is the earlier
    one: it still counts for the trades before then. None while it is current."""

    @property
    def kept(self) -> int:
        return sum(c.kept for c in self.trades)

    @property
    def broken(self) -> int:
        return len(self.trades) - self.kept

    @property
    def enough(self) -> bool:
        return len(self.trades) >= VERDICT_AT


def _applies(rule: Rule, day: str) -> bool:
    return rule.applies_from <= day and (rule.applies_to is None or day <= rule.applies_to)


def _kept(rule: Rule, trip, same_day_before: list) -> bool:
    """Whether opening this trade kept the rule, from what was known when it opened."""
    closed = [t for t in same_day_before if t.exit_ts <= trip.entry_ts]
    if rule.factor == "most_trades":
        return len(same_day_before) + 1 <= rule.value
    if rule.factor == "losses_in_a_row":
        run = 0
        for t in sorted(closed, key=lambda t: t.exit_ts, reverse=True):
            if not t.is_loss:
                break
            run += 1
        return run < rule.value
    if rule.factor == "day_down":
        return sum((t.net for t in closed), Decimal(0)) > -Decimal(rule.value * 1000)
    if rule.factor == "last_hour":
        return trip.entry_ts.hour < rule.value
    if rule.factor == "most_lots":
        return trip.lots <= rule.value
    if rule.factor == "first_minutes":
        ends = _window_ends(trip, rule.value)
        return ends is None or trip.entry_ts >= ends
    raise KeyError(rule.factor)


def _window_ends(trip, minutes: int) -> datetime | None:
    """When the first ``minutes`` of the trade's own session end: its exchange's open as the
    clock reads it (NSE 09:15, MCX 09:00), on the day it opened. One open a day: an MCX evening is
    the same session going on, so it is never a second window. None when no profile gives an
    open: ``count`` leaves such a trade ungoverned, so this never judges one."""
    start = TL.session_open(trip)
    if start is None:
        return None
    entry = trip.entry_ts
    return datetime.combine(entry.date(), start, entry.tzinfo) + timedelta(minutes=minutes)


def _covers(newer: Rule, older: Rule) -> bool:
    """Whether the newer rule starts by the older one's last day and lasts at least as long."""
    starts = older.applies_to is None or newer.applies_from <= older.applies_to
    lasts = newer.applies_to is None or (
        older.applies_to is not None and newer.applies_to >= older.applies_to
    )
    return starts and lasts


def replaced_at(rules: list[Rule]) -> dict[int, datetime]:
    """Each rule a newer one of its kind replaced, with when: the first newer rule that starts
    by its last day and lasts at least as long. A rule for one day leaves a standing one
    current, as it governs from the next day again."""
    out: dict[int, datetime] = {}
    ordered = sorted(rules, key=lambda r: (r.declared_at, r.id))
    for i, older in enumerate(ordered):
        for newer in ordered[i + 1 :]:
            if newer.factor == older.factor and _covers(newer, older):
                out[older.id] = newer.declared_at
                break
    return out


def count(rules: list[Rule], trips: list, fees: dict[str, Decimal] | None = None) -> list[Count]:
    """Each rule, with every trade it governed marked kept or broken. Newest rule first."""
    by_day: dict[str, list] = defaultdict(list)
    for t in sorted(trips, key=lambda t: t.entry_ts):
        by_day[t.trading_day].append(t)
    governed: dict[int, list[Checked]] = defaultdict(list)
    for day, day_trips in by_day.items():
        for i, trip in enumerate(day_trips):
            for factor in chips.FACTORS:
                live = [
                    r
                    for r in rules
                    if r.factor == factor and r.declared_at <= trip.entry_ts and _applies(r, day)
                ]
                if not live:
                    continue
                if factor == "most_lots" and getattr(trip, "lot_read", None) == "units":
                    continue  # no lot is known for its contract, so a lots rule cannot judge it
                if factor == "first_minutes" and TL.session_open(trip) is None:
                    continue  # no profile gives its session's open, so the window is unknown
                rule = max(live, key=lambda r: (r.declared_at, r.id))
                governed[rule.id].append(
                    Checked(trip.trip_id, day, trip.entry_ts, _kept(rule, trip, day_trips[:i]))
                )
    replaced = replaced_at(rules)
    out = []
    for rule in sorted(rules, key=lambda r: (r.declared_at, r.id), reverse=True):
        checked = tuple(governed.get(rule.id, ()))
        paid = None
        if fees is not None:
            paid = sum((fees.get(c.trip_id, Decimal(0)) for c in checked), Decimal(0))
        out.append(Count(rule, checked, paid, replaced.get(rule.id)))
    return out


def match_notes(notes: list, trips: list, book_of, within_minutes: int = 30) -> dict[int, str]:
    """Each note before a click, to the first trade in its book opened within the window
    after it. A trade takes one note at most."""
    taken: set[str] = set()
    matched: dict[int, str] = {}
    for note in sorted(notes, key=lambda n: n.entered_at):
        for trip in sorted(trips, key=lambda t: t.entry_ts):
            gap = (trip.entry_ts - note.entered_at).total_seconds()
            if trip.trip_id in taken or gap < 0 or gap > within_minutes * 60:
                continue
            if note.book != chips.OTHER_BOOK and book_of(trip) != note.book:
                continue
            matched[note.id] = trip.trip_id
            taken.add(trip.trip_id)
            break
    return matched


NOTE_MET = "note_met:"
"""An adherence_event's detail for a note before a trade that met a trade, then the note's id.
Written once a note, when his Rules card first pairs it (routes_rules._notes), so /admin counts
notes that met a trade from what is stored and never reads a trade."""


def met_trades(notes: list, trips: list[mx.Trip]) -> dict[int, mx.Trip]:
    """Each note before a trade to the trade it met, by match_notes over the books every page
    names (metrics.trade_book). Rules' Before a trade card and /admin's weekly count both read
    this, so the two never pair a note differently."""
    from services.production.mirror import metrics as mx

    by_id = {t.trip_id: t for t in trips}
    return {
        note_id: by_id[trip_id]
        for note_id, trip_id in match_notes(notes, trips, mx.trade_book).items()
    }
