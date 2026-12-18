"""Where in the option chain he traded: each option by its strike against the market when he
opened it, and by the trading days its contract had left.

Only a single option (one leg, a call or a put) is placed. A position of several legs has no one
strike, and a share or a future has none at all; both are counted as not placed, never guessed.

**Moneyness at entry.** The underlying's price is the open of its one-minute bar for the minute
the trade was opened. With no bar for that minute, that day's official close of the underlying is
used instead, and the trade is marked as placed from the close. With neither, it is not placed.

The strike step is not listed in Scope's data, so it is read from his own strikes: the smallest
gap between two different strikes he traded on that underlying. With only one strike traded there
is no gap, so no step, and those trades are not placed. A strike within half a step of the price
is at the money. Otherwise a call is in the money when its strike is below the price and a put
when its strike is above it; the rest are out of the money.

**Days to expiry at entry.** Weekdays after the day he opened it, up to and including the
contract's expiry. Exchange holidays are not taken off, because Scope keeps no holiday list. Three
rows: expiry day (opened on it), 1 to 2 days, 3 days or more.

Counts and facts only: no cell is called better or worse, and nothing says where to trade.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from services.production.mirror import metrics as mx

KINDS = (("call", "Calls", "CE"), ("put", "Puts", "PE"))
MONEY = (("itm", "In the money"), ("atm", "At the money"), ("otm", "Out of the money"))
LEFT = (("expiry-day", "Expiry day"), ("1-2", "1–2 days"), ("3-plus", "3 days or more"))


@dataclass(frozen=True)
class Mark:
    """One trade's place, or why it has none. ``cell`` is "call-itm" and the like."""

    trip_id: str
    kind: str | None = None  # "call" or "put"
    money: str | None = None  # "itm", "atm" or "otm"
    left: str | None = None  # "expiry-day", "1-2" or "3-plus"
    from_close: bool = False  # placed from the day's close, not the minute's bar

    @property
    def cell(self) -> str | None:
        return f"{self.kind}-{self.money}" if self.kind and self.money else None


def single_option(t: mx.Trip) -> mx.TradeLine | None:
    """The trade's one leg when it is a single call or put; None for anything else."""
    if len(t.lines) != 1:
        return None
    line = t.lines[0]
    if line.option_type not in ("CE", "PE") or line.strike is None:
        return None
    return line


def steps(strikes_by_underlying: dict[str, set[Decimal]]) -> dict[str, Decimal]:
    """Each underlying's strike step: the smallest gap between two different strikes he traded."""
    out: dict[str, Decimal] = {}
    for underlying, strikes in strikes_by_underlying.items():
        ordered = sorted(strikes)
        gaps = [b - a for a, b in zip(ordered, ordered[1:], strict=False) if b > a]
        if gaps:
            out[underlying] = min(gaps)
    return out


def moneyness(option_type: str, strike: Decimal, price: Decimal, step: Decimal) -> str:
    """In, at or out of the money, by the rule in this module's docstring."""
    if abs(strike - price) <= step / 2:
        return "atm"
    below = strike < price
    if option_type == "CE":
        return "itm" if below else "otm"
    return "otm" if below else "itm"


def weekdays_between(opened: date, expiry: date) -> int:
    """Weekdays after ``opened`` up to and including ``expiry``; 0 when he opened on expiry."""
    if expiry <= opened:
        return 0
    days, day = 0, opened
    while day < expiry:
        day += timedelta(days=1)
        if day.weekday() < 5:
            days += 1
    return days


def left_bucket(opened: date, expiry: date) -> str:
    days = weekdays_between(opened, expiry)
    if days == 0:
        return "expiry-day"
    return "1-2" if days <= 2 else "3-plus"


@dataclass(frozen=True)
class Cell:
    key: str
    label: str
    trades: int
    net: Decimal
    rate_percent: Decimal | None  # made money, of 100: shown only from the clock's minimum
    trip_ids: tuple[str, ...]

    @property
    def enough(self) -> bool:
        return self.trades >= mx.CLOCK_MINIMUM_TRADES


def _cell(key: str, label: str, mine: list[mx.Trip]) -> Cell:
    rate = mx.strike_rate(mine).rate_percent if len(mine) >= mx.CLOCK_MINIMUM_TRADES else None
    return Cell(
        key=key,
        label=label,
        trades=len(mine),
        net=sum((t.net for t in mine), Decimal(0)),
        rate_percent=rate,
        trip_ids=tuple(t.trip_id for t in mine),
    )


@dataclass(frozen=True)
class Chain:
    grid: tuple[tuple[Cell, ...], ...]  # calls then puts, each in the money, at, out
    left: tuple[Cell, ...]  # expiry day, 1–2 days, 3 days or more
    options: int  # single options in the record
    placed: int  # of them, placed by strike
    timed: int  # of them, placed by days to expiry
    from_close: int  # of the placed, placed from the day's close


def chain(trips: list[mx.Trip], marks: dict[str, Mark]) -> Chain:
    """Every single option in its cell and its expiry row. Cells keep their order when empty."""
    options = [t for t in trips if single_option(t) is not None]
    got = {t.trip_id: marks.get(t.trip_id) for t in options}
    grid = tuple(
        tuple(
            _cell(
                f"{kind}-{money}",
                f"{kind_label}, {money_label.lower()}",
                [t for t in options if (mk := got[t.trip_id]) and mk.cell == f"{kind}-{money}"],
            )
            for money, money_label in MONEY
        )
        for kind, kind_label, _ in KINDS
    )
    left = tuple(
        _cell(key, label, [t for t in options if (mk := got[t.trip_id]) and mk.left == key])
        for key, label in LEFT
    )
    placed = [mk for mk in got.values() if mk and mk.cell]
    return Chain(
        grid=grid,
        left=left,
        options=len(options),
        placed=len(placed),
        timed=sum(1 for mk in got.values() if mk and mk.left),
        from_close=sum(1 for mk in placed if mk.from_close),
    )
