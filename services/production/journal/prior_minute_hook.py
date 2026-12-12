"""The minute before his entry, on a Journal trade card: one line, read from one place.

The card says how the minute before his entry moved: so many points his way, against him, or
level. **The move and its direction are never worked out here.** They come from what the fact
page (899) counts: the trade's direction is 899's (``bar_figures.direction``, so an option's
side maps as the page maps it), and the minute before is 891's ``read_trip``: the close of the
bar two minutes before the entry minute to the close of the bar one minute before it, both on the
entry's day. The entry minute is never part of the figure. The size of the move is read off the
same two bars ``read_trip`` reads (``prior_minute._bar_before``), never any other.

**Which bars.** The underlying's stored one-minute day files through the prices layer, never a
synthetic series: those bars are made, not stored. A trade the page leaves out (no series, a day
not covered, no single direction, a missing bar, a contract month the series doesn't follow) has
no line. A card with no line says nothing; it never says "no data".
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from services.production.market import bar_figures as bf
from services.production.mirror import prior_minute as pm
from services.production.prices import layer

YOUR_WAY, AGAINST_YOU, LEVEL = "your way", "against you", "level"
WAYS = {1: YOUR_WAY, -1: AGAINST_YOU, 0: LEVEL}


@dataclass(frozen=True)
class PriorMinute:
    """What the card prints: the size of the move in points, and which way it went for him."""

    points: Decimal
    direction: str


def _off_month(position: bf.Position, underlying: str) -> bool:
    """899's contract-month rule, with 899's own pieces: a crude, gold or silver trade the
    near-month series doesn't follow is left out, as the page leaves it out."""
    if underlying not in bf.MONTHLY_FUTURES:
        return False
    if underlying not in bf.NEAR_MONTH_SERIES:
        return True
    months = {(leg.expiry.year, leg.expiry.month) if leg.expiry else None for leg in position.legs}
    return months != {bf.near_month(bf.minute(position.entry_ts).date(), bf.mcx_closed())}


def of(prices: layer.Prices, position: bf.Position) -> PriorMinute | None:
    """The card's line for this trade, or None when there is none to show."""
    first = position.legs[0]
    underlying = prices.underlying_of(first.exchange, first.symbol)
    try:
        sign = bf.direction(position)
    except ValueError:  # a segment or side the shared rule can't read: no line, never an error
        return None
    if underlying is None or not sign or _off_month(position, underlying):
        return None
    series = prices.for_count([underlying])
    if not isinstance(series.get(underlying), layer.DaySeries):
        return None
    read = pm.read_trip(pm.Entry(position.trip_id, underlying, position.entry_ts, sign), series)
    if read.left_out is not None or not pm.is_sign(read.before):
        return None
    minute = pm._minute(position.entry_ts)
    previous = pm._bar_before(series[underlying], minute, 1)
    earlier = pm._bar_before(series[underlying], minute, 2)
    return PriorMinute(abs(previous.close - earlier.close), WAYS[read.before * sign])
