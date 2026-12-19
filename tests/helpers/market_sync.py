# ruff: noqa: DTZ001 - the series are naive IST by convention; so are these bars
"""What the market-sync tests share: a fake broker and clock, made-up sessions, a seeded series
and a fresh database. Every price is made up."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta, timezone

from sqlalchemy import create_engine

from services.production.db.session import make_session, run_migrations
from services.shared.market import closures as C
from services.shared.market import day_store as ds
from services.shared.market import series as ms

IST = timezone(timedelta(hours=5, minutes=30))
HEADER = b"timestamp,open,high,low,close,volume\n"
NOW = datetime(2026, 3, 7, 4, 0, tzinfo=UTC)  # Saturday 09:30 IST
TODAY = date(2026, 3, 7)
CAL = {date(2026, 1, 26): ms.SessionException(date(2026, 1, 26), "closed", "a made-up closure")}
CLOSED = {
    "NSE": C.Closures(frozenset({date(2026, 3, 4)}), date(2026, 11, 12)),
    "BSE": C.Closures(frozenset(), date(2026, 11, 12)),
}


CRUDE = "MCX:CRUDEOIL26MARFUT"


def crude_session(day: date, price: int = 5000, start=(9, 0), end=(23, 30)) -> list[tuple]:
    """A made-up MCX session, one bar every ten minutes."""
    t = datetime(day.year, day.month, day.day, *start)
    stop = datetime(day.year, day.month, day.day, *end)
    out = []
    while t < stop:
        out.append((t, price, price + 3, price - 2, price + 1, 10))
        t += timedelta(minutes=10)
    return out


def nse_session(day: date, price: int = 22000) -> list[tuple]:
    return crude_session(day, price, start=(9, 15), end=(15, 30))


def line(r) -> bytes:
    return (f"{r[0]:%Y-%m-%d %H:%M:%S}," + ",".join(str(x) for x in r[1:]) + "\n").encode()


def seed(root, underlying, rows, check=None):
    store = ds.DayStore(root / underlying, underlying)
    by_day: dict[date, list[bytes]] = {}
    for r in rows:
        by_day.setdefault(r[0].date(), []).append(line(r))
    for day, day_rows in by_day.items():
        store.put(day, HEADER, day_rows, check=check)
    return store.save(
        serves=(underlying,),
        source="made up for a test",
        roll="",
        clock=ms.CLOCK,
        interval="1 minute",
        built=date(2026, 3, 1),
    )


class FakeFyers:
    """Answers ``history`` like the broker: known symbols only, candles as epoch seconds."""

    def __init__(self, bars: dict[str, list[tuple]], busy: int = 0):
        self.bars, self.asked, self.busy = bars, [], busy

    def history(self, data):
        self.asked.append(data)
        if self.busy:
            self.busy -= 1
            return {"s": "error", "code": 429, "message": "request limit reached"}
        rows = self.bars.get(data["symbol"])
        if rows is None:
            return {"s": "error", "code": -300, "message": "Invalid symbol provided"}
        lo, hi = int(data["range_from"]), int(data["range_to"])
        c = [
            [int(r[0].replace(tzinfo=IST).timestamp()), *[float(x) for x in r[1:5]], r[5]]
            for r in rows
        ]
        return {"s": "ok", "candles": [x for x in c if lo <= x[0] <= hi]}


class Clock:
    def __init__(self):
        self.t, self.slept = 0.0, []

    def now(self):
        return self.t

    def sleep(self, seconds):
        self.slept.append(seconds)
        self.t += seconds


def db():
    engine = create_engine("sqlite:///:memory:")
    run_migrations(engine)
    return make_session(engine)
