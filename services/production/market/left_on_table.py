"""Post-exit excursion: how far the price went his way after he exited, to the session close.

The founder's definition (signed 18 Dec 2026, ``docs/product/definitions_v1.md`` section 14):

* **Which trades:** a trade closed on a session day for which Scope holds the instrument's own
  1-minute bars, from the minute after his exit to that session's close. Scope keeps the bars of
  each NSE stock and of MCX crude oil's near-month future; an option, an index future (Scope keeps
  the index, not the future) or another contract month has no bars of its own, so no figure.
* **Long:** (the highest bar high in that window - his exit price) x his quantity, 0 at least.
* **Short:** (his exit price - the lowest bar low in that window) x his quantity, 0 at least.
* Rupees before charges. The window never crosses into the next session or day.
* No bars, no figure: the reason is stored, and nothing is estimated.

Worked out by the bar-figure job, off the web app, and stored on ``bar_trade_figure``; the page
reads what is stored and never a bar.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from typing import TYPE_CHECKING

from services.production.market import sync
from services.production.mirror import prior_minute as pm
from services.production.prices import layer

if TYPE_CHECKING:  # the job's types, read only for the annotations
    from services.production.market.bar_figures import Leg, Position

IST = timezone(timedelta(hours=5, minutes=30))

NO_BARS = "No minute bars for this trade, so nothing to show"
"""The one line a trade with no bars of its own shows (the definition's own words)."""


@dataclass(frozen=True)
class Left:
    rupees: Decimal | None
    reason: str | None


def _ist(ts: datetime) -> datetime:
    """The minute as the bar store keys it: IST, with no zone."""
    return ts.astimezone(IST).replace(tzinfo=None) if ts.tzinfo else ts


def _own_series(leg: Leg, prices: layer.Prices, closed: frozenset[date] | None) -> str | None:
    """The underlying whose bars are this instrument's own, or None when Scope keeps none."""
    underlying = prices.underlying_of(leg.exchange, leg.symbol)
    if underlying is None or underlying != leg.symbol:
        return None  # an option or an index future is measured by another series
    if leg.segment == "EQ":
        return underlying if underlying not in sync.KEPT_WHOLE else None
    if leg.segment == "FUT" and underlying in pm.NEAR_MONTH_SERIES:
        months = frozenset({(leg.expiry.year, leg.expiry.month) if leg.expiry else None})
        if pm.month_reason(underlying, months, _ist(leg.exit_ts).date(), closed) is None:
            return underlying
    return None


def _window(series, exit_ts: datetime, ends: time) -> list[layer.Bar]:
    """The bars from the minute after his exit to the session's close, on that day only."""
    exit_minute = _ist(exit_ts).replace(second=0, microsecond=0)
    day = exit_minute.date()
    if isinstance(series, layer.DaySeries):
        if not series.held(day) or series.problem(day):
            raise LookupError(day)
    elif not series.covers(day):
        raise LookupError(day)
    bars = []
    for t in series.minutes(day):
        if t.date() == day and exit_minute < t and t.time() < ends:
            bar = series.bar(t)
            if bar is not None:
                bars.append(bar)
    return bars


def rupees(direction: str, exit_price: Decimal, quantity: int, bars: list) -> Decimal:
    """The definition's arithmetic, on the window's bars: 0 at least, before charges."""
    if not bars:
        return Decimal(0)
    if direction == "SHORT":
        move = exit_price - min(b.low for b in bars)
    else:
        move = max(b.high for b in bars) - exit_price
    return max(move, Decimal(0)) * quantity


def of_leg(leg: Leg, prices: layer.Prices, *, closed: frozenset[date] | None = None) -> Left:
    """One leg's figure, or the reason it has none."""
    if leg.exit_price is None:
        return Left(rupees=None, reason=NO_BARS)
    underlying = _own_series(leg, prices, closed)
    series = prices.series(underlying) if underlying is not None else None
    if underlying is None or series is None:
        return Left(rupees=None, reason=NO_BARS)
    try:
        bars = _window(series, leg.exit_ts, prices.session(underlying)[1])
    except LookupError:
        return Left(rupees=None, reason=NO_BARS)
    return Left(rupees=rupees(leg.direction, leg.exit_price, leg.quantity, bars), reason=None)


def of_position(
    position: Position, prices: layer.Prices, *, closed: frozenset[date] | None = None
) -> Left:
    """A position's figure: the sum of its legs', or no figure when any leg has no bars."""
    total = Decimal(0)
    for leg in position.legs:
        got = of_leg(leg, prices, closed=closed)
        if got.rupees is None:
            return Left(rupees=None, reason=got.reason)
        total += got.rupees
    return Left(rupees=total, reason=None)
