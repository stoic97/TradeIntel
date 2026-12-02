"""The moment a day turned: the first second loss in a row, and what was opened after it.

One line on a Journal day, in counts and times. The day has the line exactly when chapter 3's
condition held on it: ``mx.two_straight_losses`` over the record's same-day trades, the very
call chapter 3 and the hub make, decides that. The time is the close of the later of the two
losses before the first trade it returned that day. The count is every same-day trade he
opened after that close, whether or not the condition returned it, so the sentence is true
whatever followed.
"""

from __future__ import annotations

from dataclasses import dataclass

from services.production.mirror import metrics as mx


@dataclass(frozen=True)
class Moment:
    closed: str  # the clock time the second loss in a row closed, as the Mirror writes a time
    after: int   # every same-day trade of the day opened after that close


def of_the_day(record: list[mx.Trip], day: str) -> Moment | None:
    """The moment on ``day`` (an ISO date), or None on a day the condition never held."""
    same_day = [t for t in mx.same_day_trips(record) if t.trading_day == day]
    flagged = set(mx.two_straight_losses(mx.same_day_trips(record)).condition_trip_ids)
    held = sorted((t for t in same_day if t.trip_id in flagged),
                  key=lambda t: (t.entry_ts, t.trip_id))
    if not held:
        return None
    first = held[0]
    # The condition's own rule: the two trades resolved most recently before this entry.
    resolved = sorted((t for t in same_day if t.exit_ts < first.entry_ts),
                      key=lambda t: t.exit_ts)
    closed_at = resolved[-1].exit_ts
    after = sum(1 for t in same_day if t.entry_ts > closed_at)
    return Moment(closed=closed_at.strftime("%H:%M"), after=after)
