"""Made-up 1-minute day files and legs, for the bar-figure and prior-minute page tests.

One definition, so a test never imports from another test file. Every price is made up; the
NIFTY day below is laid out by hand (each override says which trade's best, worst or exit it is).
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path

from services.production.market import bar_figures as BF
from services.shared.market import day_store as ds
from services.shared.market import series as ms

HEADER = b"timestamp,open,high,low,close,volume\n"

P = 22000


def day_rows(day: date, start: time, end: time, price: int, overrides=None) -> list[bytes]:
    """A flat made-up session at ``price``, one bar a minute, with some bars set by hand."""
    overrides = overrides or {}
    t, stop, out = datetime.combine(day, start), datetime.combine(day, end), []
    while t < stop:
        o, h, low, c = overrides.get(t.time(), (price, price, price, price))
        out.append(f"{t:%Y-%m-%d %H:%M:%S},{o},{h},{low},{c},10\n".encode())
        t += timedelta(minutes=1)
    return out


def seed(
    root: Path, underlying: str, days: dict[date, list[bytes]], as_of: date | None = None
) -> None:
    store = ds.DayStore(root / underlying, underlying)
    for day, rows in days.items():
        store.put(day, HEADER, rows)
    store.save(
        serves=(underlying,),
        source="made up for a test",
        roll="",
        clock=ms.CLOCK,
        interval="1 minute",
        built=date(2026, 3, 20),
        as_of=as_of,
    )


NIFTY_MON = {
    time(9, 25): (P, P + 62, P, P),  # trade 1's best
    time(9, 30): (P, P, P - 18, P),  # trade 1's worst
    time(9, 40): (P, P + 21, P, P + 21),  # trade 1's exit close
    time(10, 5): (P, P, P - 50, P),  # trade 2 (a bought put): its best
    time(10, 7): (P, P + 10, P, P),  # and its worst
    time(10, 10): (P, P, P - 10, P - 10),  # its exit close
    time(11, 5): (P, P + 5, P, P + 5),  # trade 3 (a sold call): against him at the exit
}


def leg(
    symbol="NIFTY",
    exchange="NSE",
    segment="OPT",
    direction="LONG",
    option_type="CE",
    strike=Decimal(22000),
    quantity=75,
    expiry=date(2026, 3, 26),
    entry=None,
    exit_=None,
):
    return BF.Leg(
        exchange=exchange,
        symbol=symbol,
        segment=segment,
        direction=direction,
        option_type=option_type,
        strike=strike,
        quantity=quantity,
        expiry=expiry,
        entry_ts=entry,
        exit_ts=exit_,
    )
