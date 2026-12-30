"""TICKET-1358: a figure that opens trades prints the total of the trades it opens, to the rupee.

On The clock an hour row read a few rupees off the header of the trades page it opens, and Held
overnight (now Held past the day) on the clock hero read off its trades list, with the same count of trades. The trades
list prints each trade's one figure (``scope_map.trade_nets``: the step between the day's running
result before and after it, each rounded once, half away from zero) and totals those; the figures
that opened it rounded the exact sum of the same trades once. Over many trades with paise the two differ.

The record is made up, shaped like a broker export: NIFTY options, 20 weekdays, each with
    D  09:20-09:30  one leg               +20.15
    A  10:05-10:20  one leg               +50.70
    B  14:10-14:40  two legs, -60.35 and -40.25     -100.60
and on 10 of those days (the even ones) a fourth trade held to the next morning:
    C  15:00 -> next day 10:00, one leg   -30.45
Worked by hand, a day's trades in the order they closed (D, A, B, then C), each running result
rounded once, half away from zero:
    running   +20.15 -> 20      D = 20
              +70.85 -> 71      A = 71 - 20 = 51
              -29.75 -> -30     B = -30 - 71 = -101
              -60.20 -> -60     C = -60 - (-30) = -30
So the trades lists total, and every figure that opens them must print:
    09:00 (D, 20 trades)           20 x 20  = +400     (exact sum +403.00 rounded: +403)
    10:00 (A, 20 trades)           51 x 20  = +1,020   (exact +1,014.00: +1,014)
    14:00 (B, 20 two-leg trades) -101 x 20  = -2,020   (exact -2,012.00: -2,012)
    Monday 14:00 (B on 4 Mondays) -101 x 4  = -404     (exact -402.40: -402)

Held past the day and closed the same day are parts of the result (ruling of 26 Dec 2026, Scope's
first page): each its exact sum, moved to the result rounded once, and their lists total that part.
    the result                   exact -899.50: half away from zero, -900
    Held past the day (C, 10)    exact -304.50: half away from zero, -305
    Closed the same day (60)     exact -595.00: -595     -305 - 595 = -900, so nothing moves
"""

from __future__ import annotations

from datetime import datetime, time, timedelta
from decimal import Decimal
from urllib.parse import parse_qs, urlparse

import pytest

from services.production.api import formatting
from services.production.api import heroes as H
from services.production.api import numbers as N
from services.production.api import scope_facts as SF
from services.production.api import trade_list as TL
from services.production.mirror import metrics as mx
from services.shared.schemas import scope_v1 as s
from tests.helpers.scope_chapters import IMP

D = Decimal
BOOK = "NIFTY options"
FIRST_MONDAY = datetime.fromisoformat("2026-09-07T00:00:00+05:30")


def _line(net: str, strike: int, kind: str, side: str, at: datetime) -> mx.TradeLine:
    return mx.TradeLine(
        symbol="NIFTY",
        segment="OPT",
        side=side,
        quantity=75,
        entry_price=D("100.05"),
        exit_price=D("101.10"),
        net=D(net),
        strike=D(strike),
        option_type=kind,
        entry_ts=at,
    )


def _trip(tid: str, day: datetime, start: str, end: str, net: str, held: bool = False, legs=()):
    entry = datetime.combine(day.date(), time.fromisoformat(start), day.tzinfo)
    close_day = day + timedelta(days=1) if held else day
    exit_ = datetime.combine(close_day.date(), time.fromisoformat(end), day.tzinfo)
    lines = tuple(_line(n, k, kind, side, entry) for n, k, kind, side in legs) or (
        _line(net, 20000, "CE", "Buy", entry),
    )
    return mx.Trip(
        trip_id=tid,
        symbol="NIFTY",
        trading_day=entry.date().isoformat(),
        entry_ts=entry,
        exit_ts=exit_,
        holding_seconds=int((exit_ - entry).total_seconds()),
        net=D(net),
        lots=1,
        risk_unit_source=s.RiskUnitSourceV1.DECLARED_BUDGET,
        legs=tuple(mx.Leg(f"{side} {k} {kind}", D(n)) for n, k, kind, side in legs),
        lines=lines,
    )


def _record() -> list[mx.Trip]:
    days = [FIRST_MONDAY + timedelta(days=w * 7 + d) for w in range(4) for d in range(5)]
    out = []
    for i, day in enumerate(days):
        out.append(_trip(f"d{i:02d}", day, "09:20", "09:30", "20.15"))
        out.append(_trip(f"a{i:02d}", day, "10:05", "10:20", "50.70"))
        spread = (("-60.35", 20100, "PE", "Sell"), ("-40.25", 20000, "PE", "Buy"))
        out.append(_trip(f"b{i:02d}", day, "14:10", "14:40", "-100.60", legs=spread))
        if i % 2 == 0:
            out.append(_trip(f"c{i:02d}", day, "15:00", "10:00", "-30.45", held=True))
    return sorted(out, key=lambda t: (t.entry_ts, t.trip_id))


TRIPS = _record()
CTX = SF.record_context(TRIPS)
RECORD = H.Record(trips=TRIPS, imp=IMP, context=CTX, expiries={})


def opened_total(href: str) -> int:
    """The total the trades page a link opens prints: its groups' headers added up, in rupees."""
    url = urlparse(href)
    key = url.path.removeprefix("/mirror/fact/").removesuffix("/trades")
    query = {k: v[0] for k, v in parse_qs(url.query).items()}
    listing = TL.listing(key, CTX, query, {})
    assert listing["shown"], f"{href} opens no trades"
    return formatting.whole(sum((g["net"] for g in listing["groups"]), D(0)))


def printed(value) -> int:
    return formatting.whole(value)


def test_the_fixture_is_where_the_two_ways_of_rounding_differ():
    """The record is worth testing on: rounding the sum and summing the roundings give other rupees."""
    hour_14 = [t for t in TRIPS if t.entry_ts.hour == 14]
    assert len(hour_14) == 20 and all(len(t.legs) == 2 for t in hour_14)
    assert printed(sum((t.net for t in hour_14), D(0))) == -2012  # the sum, rounded once
    assert opened_total("/mirror/fact/clock/trades?book=NIFTY+options&hour=14") == -2020


# ---------- Gate 1: every hour row on The clock ----------

HOURS = {9: 400, 10: 1020, 14: -2020}  # hand-worked in the module docstring


@pytest.mark.parametrize(("hour", "expected"), sorted(HOURS.items()))
def test_each_hour_row_prints_the_total_of_the_trades_it_opens(hour, expected):
    view = SF.facts(CTX, IMP)["clock"]
    (clock,) = [c for c in view["clocks"] + view["other_clocks"] if c["book"] == BOOK]
    row = next(r for r in clock["hours"] if r["label"].startswith(f"{hour:02d}:"))
    assert printed(row["net"]) == opened_total(row["href"]) == expected


def test_the_clock_fact_leads_with_the_figure_its_trades_page_totals():
    lead = SF.facts(CTX, IMP)["clock"]["lead"]
    assert (lead.hour, printed(lead.net)) == (14, -2020)


# ---------- Gate 1: every figure on the clock hero that opens trades ----------


def _hero_sides():
    for b in H._clock_blocks(RECORD):
        for side in b.sides or ():
            yield b.key, side
        for book in b.data.get("books", []):
            if book.get("costliest"):
                yield (
                    b.key,
                    H.Side(
                        "costliest", book["costliest"]["net"], 0, book["costliest"]["href"], True
                    ),
                )
    for r in H._clock_remember(RECORD):
        for side in (r.figure, r.reference):
            if side is not None:
                yield r.key, side


def test_every_hero_figure_prints_the_total_of_the_trades_it_opens():
    seen = []
    for key, side in _hero_sides():
        if side.href:
            seen.append((key, side.label, printed(side.net), opened_total(side.href)))
    assert seen, "the clock hero opened no trades"
    assert [x for x in seen if x[2] != x[3]] == []


@pytest.mark.parametrize(
    ("label", "expected"),
    [("Held past the day", -305), ("Closed the same day", -595)],  # parts of the result, by hand
)
def test_held_overnight_prints_its_trades_lists_total(label, expected):
    row = next(r for r in N.overnight(TRIPS)["rows"] if r["name"] == label)
    assert printed(row["net"]) == opened_total(row["href"]) == expected


def test_the_held_overnight_block_adds_up_to_the_list_its_count_opens():
    """The block prints its two rows; the line under it opens every trade they count."""
    block = next(b for b in H._clock_blocks(RECORD) if b.key == "overnight")
    # the two parts add up to the result rounded once (the docstring's -900), and so do the list's
    # heads
    assert sum(printed(s.net) for s in block.sides) == opened_total(block.href) == -305 - 595


def test_a_grid_cell_prints_the_total_of_the_trades_it_opens():
    w = N.when(TRIPS, {}, has_expiry=False)
    cell = next(
        c
        for b in w["blocks"]
        for row in b["rows"]
        if row["weekday"] == "Monday"
        for c in row["cells"]
        if c["hour"] == 14
    )
    assert printed(cell["net"]) == opened_total(cell["href"]) == -404
