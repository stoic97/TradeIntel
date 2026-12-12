"""The minute before his entry, on a Journal trade card: one line, read from one place.

The card says how the minute before his entry moved: so many points his way, against him, or
level. **The move and its direction are never worked out here.** They come from the one
prior-minute function the fact page (899) reads, through ``prior_minute_for``, so the card and
the page can never disagree. Until that function is wired in, ``prior_minute_for`` returns None
and every card says nothing.

**What the function is handed.** Only the bars of the entry's day that started before the entry
minute (``bars_before``): the prior minute is the bar that closed as the entry minute opened, and
the entry minute itself is never read. A bar at or after the entry is never handed over, so no
figure on the card can come from one.

**Which bars.** The underlying's stored one-minute bars for the day, through the prices layer (the
same day files the re-live reads), never a synthetic series: those bars are made, not stored. A
day not held, or one that fails its hash, has no line, and neither does a trade whose instrument
has no underlying mapped. A card with no line says nothing; it never says "no data".
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from services.production.api import market_chart as MC
from services.production.prices import layer

YOUR_WAY, AGAINST_YOU, LEVEL = "your way", "against you", "level"
DIRECTIONS = (YOUR_WAY, AGAINST_YOU, LEVEL)


@dataclass(frozen=True)
class PriorMinute:
    """What the card prints: the size of the move in points, and which way it went for him."""

    points: Decimal
    direction: str

    def __post_init__(self) -> None:
        if self.direction not in DIRECTIONS:
            raise ValueError(f"the minute before moves {DIRECTIONS}, not {self.direction!r}")
        if self.points < 0:
            raise ValueError("points are a size; the direction says which way")


def prior_minute_for(trip, bars: list[tuple[datetime, layer.Bar]]) -> PriorMinute | None:
    """Wired to 899's prior-minute function when it merges; never computed here (gate 1 of the
    card's ticket: the one function 899's page reads, no second copy).

    ``trip`` is the Mirror's trip; ``bars`` are the day's bars before the entry minute, in order,
    each with the minute it starts (IST). Returns None while nothing is wired in: no line."""
    return None


def bars_before(series: layer.DaySeries, entry: datetime) -> list[tuple[datetime, layer.Bar]]:
    """The day's stored bars that started before the entry minute, in order. Nothing later."""
    return [(t, b) for t in series.minutes(entry.date()) if t < entry and (b := series.bar(t))]


def of(prices: layer.Prices, trip, underlying: str | None) -> PriorMinute | None:
    """The card's line for this trip, or None when there is none to show."""
    if not underlying:
        return None
    series = prices.series(underlying)
    if not isinstance(series, layer.DaySeries):
        return None
    entry = MC._minute(trip.entry_ts)  # the chart's own IST minute, not a third copy
    if not series.held(entry.date()) or series.problem(entry.date()):
        return None
    bars = bars_before(series, entry)
    return prior_minute_for(trip, bars) if bars else None
