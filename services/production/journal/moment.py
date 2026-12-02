"""The moment a day turned: the second of two straight losses, and what was opened after it.

One line on a Journal day, in counts and times (TICKET-1150). It reads the shared B2
condition through ``mx.two_straight_losses`` over the record's same-day trades, the very
call chapter 3 and the hub make, so the count here is the count of that day's trades in
theirs. Nothing is counted a second time: the number is how many of the day's trades the
condition returned, and the time is when the later of the two losses before the first of
them closed.
"""

from __future__ import annotations

from dataclasses import dataclass

from services.production.mirror import metrics as mx


@dataclass(frozen=True)
class Moment:
    closed: str  # the clock time the second loss in a row closed, as the Mirror writes a time
    after: int   # the day's trades that were opened with two straight losses just behind them


def of_the_day(record: list[mx.Trip], day: str) -> Moment | None:
    """The moment on ``day`` (an ISO date), or None on a day the condition never held."""
    same_day = mx.same_day_trips(record)
    flagged = set(mx.two_straight_losses(same_day).condition_trip_ids)
    after = sorted((t for t in same_day if t.trading_day == day and t.trip_id in flagged),
                   key=lambda t: (t.entry_ts, t.trip_id))
    if not after:
        return None
    first = after[0]
    # The condition's own rule: the two trades resolved most recently before this entry.
    resolved = sorted((t for t in same_day
                       if t.trading_day == day and t.exit_ts < first.entry_ts),
                      key=lambda t: t.exit_ts)
    return Moment(closed=resolved[-1].exit_ts.strftime("%H:%M"), after=len(after))
