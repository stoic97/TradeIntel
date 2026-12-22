"""The decisions a Journal day lists under "From your file", read from his fills.

The founder's ruling of 21 Dec 2026 on the pre-filled Journal (in place of the decision ledger,
not built yet): list only five types of the signed catalogue
(docs/product/decision_catalogue_v1.md), each one a function counts today and whose label the
fills alone settle:

- T3, the same way or the other way as the prior trip (the shared direction rule);
- T4, the wait from the prior trip's close to the first entry after it (``next_trades``);
- T7, larger, the same or smaller than the prior trip, in lots (``sized_in_lots``);
- T10, where the trade ended: held past the day, or held to expiry. "Settlement not known" is
  left out by the ruling: such a position is never a trip, so it is never here;
- T11, closed within five minutes (``QUICK_CLOSE_SECONDS``).

A type's "does not apply" is never listed: it is not a decision. Nor is the default (rikk's review
of 22 Dec 2026, as founder, revising that ruling): a Journal day is a day, so "Closed the same
day" and "Held longer than five minutes" say nothing he doesn't know, and a moment with nothing
else to list has no line. They are read when the page is
drawn and nothing is stored, so a Journal's version, answers and read mark are untouched.

Nothing here states a reason, a result or an intent: each line is what the file shows he did.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable
from dataclasses import dataclass
from datetime import datetime

from services.production.api import formatting
from services.production.mirror import metrics as mx
from services.production.replay.blind import direction_of
from services.shared.conditions import previous_result

KINDS = ("T3", "T4", "T7", "T10", "T11")
"""The catalogue's types the ruling lists, in the order a moment's line names them."""

SHOWN = 6
"""The moments a day shows before the rest fold under "All N moments" (the same review)."""

STATES_QUESTION = {"T3": "switching", "T4": "back_in", "T7": "size_up"}
"""The day question (journal/day_questions.py) a listed type already states, so it is not asked:
switching sides is T3's way, the wait before the next trade is T4's, the size steps are T7's."""

STATES_TAP = {("T10", "expiry"): "exit_how"}
"""A card question one listed label already answers: "Held to expiry" is one of "How did it
end?"'s own answers (fields.CHOICES)."""


@dataclass(frozen=True)
class Decision:
    kind: str  # one of KINDS
    label: str
    trip_id: str
    ts: datetime  # when it was made, in the instrument's zone (the loader's): entry or exit
    seconds: int | None = None  # T4: from the prior trip's close to this entry
    lots: int | None = None  # T7: this trade's lots
    before: int | None = None  # T7: the prior trip's lots


def _prior(timed: list[mx.Trip]) -> dict[str, mx.Trip]:
    """Each trip's prior trip (definitions section 9): the latest trip that day to close strictly
    before it opened, ties on the close to the higher trip id."""
    ordered = sorted(timed, key=lambda t: t.trip_id)
    at = previous_result.previous_of(mx.b2_observations(ordered))
    return {t.trip_id: ordered[j] for t, j in zip(ordered, at, strict=True) if j is not None}


def _way(trip: mx.Trip, prior: mx.Trip) -> str | None:
    a = direction_of(prior) if prior.lines else None
    b = direction_of(trip) if trip.lines else None
    if a is None or b is None:
        return None  # does not apply: no single direction
    return "same_way" if a == b else "other_way"


def _size(trip: mx.Trip, prior: mx.Trip) -> str | None:
    if not (mx.sized_in_lots(trip) and mx.sized_in_lots(prior)):
        return None  # does not apply: size not in lots
    if trip.lots == prior.lots:
        return "same_size"
    return "larger" if trip.lots > prior.lots else "smaller"


def _end(trip: mx.Trip) -> str | None:
    if trip.held_to_expiry:
        return "expiry"
    return None if trip.closed_same_day else "past_day"  # the same day is the default


def of_the_day(day: list[mx.Trip], listed: Collection[str] | None = None) -> list[Decision]:
    """The day's decisions, in time order. ``day`` is every trip he opened that trading day, in
    every book (a prior trip is read across books); ``listed`` the trades whose decisions the page
    shows (all of them when not given)."""
    timed = mx.timed_trips(day)
    prior = _prior(timed)
    waits = mx.next_trades(timed)
    out: list[Decision] = []
    for t in day:
        if listed is not None and t.trip_id not in listed:
            continue
        timed_one = mx.has_times(t)
        before = prior.get(t.trip_id) if timed_one else None
        if before is not None:
            way = _way(t, before)
            if way:
                out.append(Decision("T3", way, t.trip_id, t.entry_ts))
            if t.trip_id in waits.back_in_group_of:  # the first entry after that close
                seconds = int(waits.minutes[t.trip_id] * 60)
                out.append(Decision("T4", "wait", t.trip_id, t.entry_ts, seconds=seconds))
            size = _size(t, before)
            if size:
                out.append(
                    Decision("T7", size, t.trip_id, t.entry_ts, lots=t.lots, before=before.lots)
                )
        end = _end(t)
        if end:
            out.append(Decision("T10", end, t.trip_id, t.exit_ts))
        # Closed by the exchange: T11 does not apply. Held longer is the default: not listed.
        if end != "expiry" and timed_one and t.holding_seconds <= mx.QUICK_CLOSE_SECONDS:
            out.append(Decision("T11", "quick", t.trip_id, t.exit_ts))
    return sorted(out, key=lambda d: (d.ts, d.trip_id, KINDS.index(d.kind)))


def lines(decisions: Iterable[Decision], day: str) -> list[dict]:
    """One line for each trade's moment, in time order: when, and the decisions made then. A moment
    on another date says its date; a trade with no times (a day-level file) says none."""
    out: list[dict] = []
    for d in decisions:
        if out and (out[-1]["trip_id"], out[-1]["ts"]) == (d.trip_id, d.ts):
            out[-1]["decisions"].append(d)
            continue
        if mx.timeless(d.ts):
            when = None
        elif d.ts.date().isoformat() == day:
            when = d.ts.strftime("%H:%M")
        else:
            when = f"{formatting.day(d.ts.date().isoformat())} {d.ts:%H:%M}"
        out.append({"trip_id": d.trip_id, "ts": d.ts, "when": when, "decisions": [d]})
    return out


def stated_questions(decisions: Iterable[Decision]) -> frozenset[str]:
    """The day question keys a listed decision already states."""
    return frozenset(STATES_QUESTION[d.kind] for d in decisions if d.kind in STATES_QUESTION)


def stated_taps(decisions: Iterable[Decision]) -> frozenset[tuple[str, str]]:
    """(trip_id, field) for each card question a listed decision already answers."""
    return frozenset(
        (d.trip_id, STATES_TAP[(d.kind, d.label)])
        for d in decisions
        if (d.kind, d.label) in STATES_TAP
    )
