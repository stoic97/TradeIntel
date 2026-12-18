"""Option legs read as the positions he built: a view of the trade list
(definitions_v1.md, "Positions as he built them").

A trader who sells a spread, adds a leg or rolls to the next expiry thinks of one position. The
record keeps each trade as it is (and Annex H already joins a bought and a sold leg opened
together into one trade). This module only gathers trades for showing: no trade, figure or
record changes, and the list without the view is exactly as before.

- **Together:** option trades on the same underlying and expiry, opened on the same day within
  ``GROUP_MINUTES`` of the group's last opening.
- **Adjusted:** a trade on that underlying and expiry opened later, while the group is still
  open (before its last close).
- **Rolled:** a trade on that underlying in a later expiry, opened within ``GROUP_MINUTES`` of a
  close of the group's current expiry. The group then carries on in the new expiry.

A trade whose times are not in his file (a day-level export) can't be placed in minutes, so it
stays on its own. Shares and futures are never grouped.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from services.production.mirror import loader
from services.production.mirror import metrics as mx

GROUP_MINUTES = 5
"""The one window: legs opened this close together are one position, and a roll's close and
open sit this close. Five minutes to start."""

SINGLES = "Single trades"
"""The heading over every trade that is not part of a group."""


def has_time(t: mx.Trip) -> bool:
    """Whether his file gave this trade's times. A day-level export marks its trades
    ``no_time``; every other trade has them."""
    return not getattr(t, "no_time", False)


@dataclass
class Group:
    underlying: str
    expiry: date
    trips: list[mx.Trip] = field(default_factory=list)
    adjusted: bool = False
    rolled: bool = False

    @property
    def last_entry(self) -> datetime:
        return max(t.entry_ts for t in self.trips)

    @property
    def last_exit(self) -> datetime:
        return max(t.exit_ts for t in self.trips)

    @property
    def lines(self) -> list[mx.TradeLine]:
        return [line for t in self.trips for line in t.lines]

    @property
    def is_group(self) -> bool:
        """Shown as a group: two or more legs, or a single trade he adjusted or rolled."""
        return len(self.lines) > 1 or self.adjusted or self.rolled


def _key(t: mx.Trip, expiries: dict) -> tuple[str, date] | None:
    """An option trade's underlying and expiry, read by its first leg; None when unknown."""
    if not t.is_option or not t.lines:
        return None
    expiry = expiries.get(loader.expiry_key(t.lines[0]))
    return None if expiry is None else (t.lines[0].symbol, expiry)


def _closes_of(g: Group, expiries: dict) -> list[datetime]:
    """When the group's trades in its current expiry closed."""
    out = []
    for t in g.trips:
        key = _key(t, expiries)
        if key is not None and key[1] == g.expiry:
            out.append(t.exit_ts)
    return out


def group_legs(
    trips: list[mx.Trip],
    expiries: dict,
    minutes: int = GROUP_MINUTES,
    timed: Callable[[mx.Trip], bool] = has_time,
) -> list[Group]:
    """Every option trade with a known underlying, expiry and time, gathered into positions in
    the order they were opened. A trade that joins nothing is a group of its own."""
    window = timedelta(minutes=minutes)
    keyed = [(t, _key(t, expiries)) for t in trips if timed(t)]
    placed = sorted(
        ((t, k) for t, k in keyed if k is not None), key=lambda x: (x[0].entry_ts, x[0].trip_id)
    )
    groups: list[Group] = []
    for t, (underlying, expiry) in placed:
        home = None
        for g in reversed(groups):
            if g.underlying != underlying:
                continue
            if expiry == g.expiry:
                together = (
                    t.entry_ts.date() == g.last_entry.date() and t.entry_ts - g.last_entry <= window
                )
                if together:
                    home = g
                elif t.entry_ts < g.last_exit:
                    home, g.adjusted = g, True
            elif expiry > g.expiry and any(
                timedelta(0) <= t.entry_ts - closed <= window for closed in _closes_of(g, expiries)
            ):
                home, g.rolled, g.expiry = g, True, expiry
            if home is not None:
                break
        if home is None:
            groups.append(Group(underlying, expiry, [t]))
        else:
            home.trips.append(t)
    return groups


NUMBER_WORDS = (
    "none",
    "one",
    "two",
    "three",
    "four",
    "five",
    "six",
    "seven",
    "eight",
    "nine",
    "ten",
    "eleven",
    "twelve",
)


def said(n: int) -> str:
    """A small count in words, as the shape is said: "two legs", "one bought". A position of
    more than twelve legs is said in digits."""
    return NUMBER_WORDS[n] if 0 <= n < len(NUMBER_WORDS) else str(n)


def shape(g: Group) -> str:
    """The group in plain words: how many legs, how many bought and sold, adjusted, rolled. No
    strategy is named."""
    lines = g.lines
    bought = sum(1 for line in lines if line.side == "Buy")
    words = [
        f"{said(len(lines))} {'leg' if len(lines) == 1 else 'legs'}",
        f"{said(bought)} bought, {said(len(lines) - bought)} sold",
    ]
    if g.adjusted:
        words.append("adjusted")
    if g.rolled:
        words.append("rolled")
    return " · ".join(words)
