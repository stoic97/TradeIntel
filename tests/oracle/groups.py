"""One grouping oracle: closed trades grouped by a key, the figures worked per group.

Written from docs/product/definitions_v1.md; standard library only, nothing shared with the
product. The keys, and where the definitions are silent (marked GAP, each listed on the ticket
for the founder):

  day_opened   the trade's entry date in India (definitions 1, 10); every trade
  day_closed   the trade's exit date in India; every trade
  hour         the entry hour in India; same-day trades                              GAP
  weekday      the weekday of the entry date; same-day trades                        GAP
  month        the month of the trading day; same-day trades                         GAP
  book         a share or an ETF is "Stocks and ETFs"; an option is its underlying's ("NIFTY options"; crude's contracts are
               "Crude options"), a future is "Futures"; every trade                  GAP
  broker       the broker of the record; same-day trades (definitions 18)
  after        the previous result that day, win or loss (definitions 9); same-day trades

Usual size is the lower middle of the lots of the same-day option trades                GAP
(definitions 1 says only that size is in lots, on option trades).

A trade here is ``id``, ``broker``, ``instrument``, ``segment`` (OPT, FUT or EQ), ``lots``, ``entry``,
``exit``, ``gross`` and ``charges`` (rupees as text). Net is gross less charges. A cell is
``{"trades": n, "net": "x.xx"}``.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from fractions import Fraction

INDIA = timezone(timedelta(hours=5, minutes=30))
DIMENSIONS = ("day_opened", "day_closed", "hour", "weekday", "month", "book", "broker", "after")
POPULATION = {
    "day_opened": "all",
    "day_closed": "all",
    "hour": "same_day",
    "weekday": "same_day",
    "month": "same_day",
    "book": "all",
    "broker": "same_day",
    "after": "same_day",
}
WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


def _two(value: Fraction) -> str:
    half = Fraction(1, 2) if value >= 0 else Fraction(-1, 2)
    hundredths = int(value * 100 + half)
    sign = "-" if hundredths < 0 else ""
    hundredths = abs(hundredths)
    return f"{sign}{hundredths // 100}.{hundredths % 100:02d}"


def _read(trade: dict) -> dict:
    entry = datetime.fromisoformat(trade["entry"]).astimezone(INDIA)
    exit_ = datetime.fromisoformat(trade["exit"]).astimezone(INDIA)
    gross, charges = Fraction(Decimal(trade["gross"])), Fraction(Decimal(trade["charges"]))
    return {
        **trade,
        "entry": entry,
        "exit": exit_,
        "gross": gross,
        "charges": charges,
        "net": gross - charges,
        "same_day": entry.date() == exit_.date(),
    }


def _book(trade: dict) -> str:
    if trade["segment"] == "EQ":
        return "Stocks and ETFs"
    if trade["segment"] == "FUT":
        return "Futures"
    if trade["instrument"].startswith("CRUDEOIL"):
        return "Crude options"
    return f"{trade['instrument']} options"


def _key(trade: dict, dimension: str) -> str:
    if dimension == "day_opened":
        return trade["entry"].date().isoformat()
    if dimension == "day_closed":
        return trade["exit"].date().isoformat()
    if dimension == "hour":
        return str(trade["entry"].hour)
    if dimension == "weekday":
        return WEEKDAYS[trade["entry"].weekday()]
    if dimension == "month":
        return trade["entry"].strftime("%Y-%m")
    if dimension == "book":
        return _book(trade)
    if dimension == "broker":
        return trade["broker"]
    raise ValueError(dimension)


def previous_results(raw_trades: list[dict]) -> dict:
    """Definitions 9: for each same-day trade, the result before charges of the same-day trade
    closed last before it opened, that day; a trade with none is left out."""
    same = [t for t in map(_read, raw_trades) if t["same_day"]]
    out = {}
    for trade in same:
        earlier = [
            p
            for p in same
            if p["entry"].date() == trade["entry"].date() and p["exit"] < trade["entry"]
        ]
        if not earlier:
            continue
        last = max(earlier, key=lambda p: (p["exit"], p["id"]))
        out[trade["id"]] = "win" if last["gross"] > 0 else "loss" if last["gross"] < 0 else "level"
    return out


def group(raw_trades: list[dict], dimension: str) -> dict:
    trades = list(map(_read, raw_trades))
    if POPULATION[dimension] == "same_day":
        trades = [t for t in trades if t["same_day"]]
    if dimension == "after":
        states = previous_results(raw_trades)
        keyed = [(states[t["id"]], t) for t in trades if t["id"] in states]
    else:
        keyed = [(_key(t, dimension), t) for t in trades]
    cells: dict[str, list[Fraction]] = {}
    for key, trade in keyed:
        cells.setdefault(key, []).append(trade["net"])
    return {k: {"trades": len(v), "net": _two(sum(v, Fraction(0)))} for k, v in cells.items()}


def months_made_money(raw_trades: list[dict]) -> dict:
    """A month made money when its same-day trades' net is above zero."""
    months = group(raw_trades, "month")
    return {"made": sum(1 for c in months.values() if Fraction(c["net"]) > 0), "of": len(months)}


def usual_size(raw_trades: list[dict]) -> int | None:
    lots = sorted(
        t["lots"] for t in map(_read, raw_trades) if t["same_day"] and t["segment"] == "OPT"
    )
    return lots[(len(lots) - 1) // 2] if lots else None


def charges_by_broker(raw_trades: list[dict]) -> dict:
    """Every trip of a broker's own record, a position held past the day included."""
    out: dict[str, Fraction] = {}
    for t in map(_read, raw_trades):
        out[t["broker"]] = out.get(t["broker"], Fraction(0)) + t["charges"]
    return {k: _two(v) for k, v in out.items()}
