"""A made-up two-book record where a Crude options hour rounds differently along the whole day
and along Crude options' own day: 4 weekdays, each with two trades, closed in this order:
    N  NIFTY options     10:05-10:20   +0.60
    C  Crude options     20:10-20:20   -100.30   (MCX evening)
Worked by hand, each rupee rounded once, half away from zero:
    the whole day   running +0.60 -> 1, then -99.70 -> -100   C would print -101
    Crude's day     running -100.30 -> -100                   C prints -100
So Crude options at 20:00 (4 trades) prints -400 (the whole day's steps would give -404, the
exact sum -401.20 rounded once -401).
"""

from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal

from services.production.mirror import metrics as mx
from services.shared.schemas import scope_v1 as s

D = Decimal
FIRST_MONDAY = datetime.fromisoformat("2026-09-07T00:00:00+05:30")
CRUDE = "Crude options"


def _trip(tid: str, symbol: str, day: datetime, hour: int, minute: int, net: str) -> mx.Trip:
    entry = day.replace(hour=hour, minute=minute)
    exit_ = entry + timedelta(minutes=10)
    line = mx.TradeLine(
        symbol=symbol,
        segment="OPT",
        side="Buy",
        quantity=75,
        entry_price=D("100.05"),
        exit_price=D("101.10"),
        net=D(net),
        strike=D(20000),
        option_type="CE",
        entry_ts=entry,
    )
    return mx.Trip(
        trip_id=tid,
        symbol=symbol,
        trading_day=entry.date().isoformat(),
        entry_ts=entry,
        exit_ts=exit_,
        holding_seconds=600,
        net=D(net),
        lots=1,
        risk_unit_source=s.RiskUnitSourceV1.DECLARED_BUDGET,
        lines=(line,),
    )


def record() -> list[mx.Trip]:
    out = []
    for i in range(4):
        day = FIRST_MONDAY + timedelta(days=i)
        out.append(_trip(f"n{i}", "NIFTY", day, 10, 5, "0.60"))
        out.append(_trip(f"c{i}", "CRUDEOIL", day, 20, 10, "-100.30"))
    return out


TRIPS = record()
CRUDE_20 = -400  # hand-worked above
