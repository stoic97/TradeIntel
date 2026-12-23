"""The clock hero prints, for every figure that opens trades, the total its trades page prints and
The clock page's figure for the same hour and book, to the rupee, in the view the trader has
chosen: All books, or one book on the report filter.

Each trade's figure is the step in its day's running result, each running result cut toward
zero (``scope_map.trade_nets``). The day it runs along is the day the view holds: with All books
every book's trades that day, with one book chosen that book's alone. So one hour in one book
can print a few rupees apart in the two views, over the same trades; within a view the hero, The
clock page and the trades page are one figure.

The record is made up: 4 weekdays, each with two trades, closed in this order:
    N  NIFTY options     10:05-10:20   +0.60
    C  Crude options     20:10-20:20   -100.30   (MCX evening)
Worked by hand:
    All books     running +0.60 -> 0, then -99.70 -> -99      C prints -99, N prints 0
    Crude alone   running -100.30 -> -100                     C prints -100
So Crude options at 20:00 (4 trades) is -396 with All books and -400 with Crude options chosen
(its exact sum, -401.20, cut once, prints -401 in both).
"""

from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal
from urllib.parse import parse_qs, urlparse

import pytest

from services.production.api import formatting
from services.production.api import heroes as H
from services.production.api import report_filter as RF
from services.production.api import scope_facts as SF
from services.production.api import trade_list as TL
from services.production.mirror import metrics as mx
from services.shared.schemas import scope_v1 as s
from tests.helpers.scope_chapters import IMP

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


def _record() -> list[mx.Trip]:
    out = []
    for i in range(4):
        day = FIRST_MONDAY + timedelta(days=i)
        out.append(_trip(f"n{i}", "NIFTY", day, 10, 5, "0.60"))
        out.append(_trip(f"c{i}", "CRUDEOIL", day, 20, 10, "-100.30"))
    return out


TRIPS = _record()
VIEWS = {
    "all books": TRIPS,
    "crude chosen": RF.apply(TRIPS, RF.ReportFilter(RF.ALL, CRUDE), None),
}
HAND_WORKED = {"all books": -396, "crude chosen": -400}


def _record_of(view: str) -> H.Record:
    trips = VIEWS[view]
    return H.Record(trips=trips, imp=IMP, context=SF.record_context(trips), expiries={})


def opened_total(href: str, ctx: dict) -> int:
    """The total the trades page a link opens prints, in the same view: its groups added up."""
    url = urlparse(href)
    key = url.path.removeprefix("/mirror/fact/").removesuffix("/trades")
    query = {k: v[0] for k, v in parse_qs(url.query).items()}
    listing = TL.listing(key, ctx, query, {})
    assert listing["shown"], f"{href} opens no trades"
    return formatting.whole(sum((g["net"] for g in listing["groups"]), D(0)))


def clock_row(ctx: dict, book: str, hour: int) -> dict:
    """The clock page's row for one hour in one book."""
    view = SF.facts(ctx, IMP)["clock"]
    (clock,) = [c for c in view["clocks"] + view["other_clocks"] if c["book"] == book]
    return next(r for r in clock["hours"] if r["label"].startswith(f"{hour:02d}:"))


def hero_sides(r: H.Record):
    """Every figure on the clock hero that opens trades: its blocks' sides, each book's
    costliest hour, and Numbers to remember."""
    for b in H._clock_blocks(r):
        for side in b.sides or ():
            yield b.key, side
        for book in b.data.get("books", []):
            if book.get("costliest"):
                c = book["costliest"]
                yield (
                    b.key,
                    H.Side(f"{book['view']['book']} {c['label']}", c["net"], 0, c["href"], True),
                )
    for rem in H._clock_remember(r):
        for side in (rem.figure, rem.reference):
            if side is not None:
                yield rem.key, side


def test_the_two_views_cut_the_crude_hour_along_different_days():
    """The record is worth testing on: the hour's figure is a view's own."""
    for view, expected in HAND_WORKED.items():
        ctx = SF.record_context(VIEWS[view])
        assert formatting.whole(clock_row(ctx, CRUDE, 20)["net"]) == expected
    crude = [t for t in TRIPS if t.symbol == "CRUDEOIL"]
    assert formatting.whole(sum((t.net for t in crude), D(0))) == -401


@pytest.mark.parametrize("view", sorted(VIEWS))
def test_the_costliest_hour_is_the_clock_rows_figure_and_its_trades_total(view):
    r = _record_of(view)
    (costliest,) = [rem for rem in H._clock_remember(r) if rem.key == "costliest-hour"]
    side = costliest.figure
    assert side.label == f"20:00 in {CRUDE}" and side.trades == 4
    row = clock_row(r.context, CRUDE, 20)
    assert formatting.whole(side.net) == formatting.whole(row["net"]) == HAND_WORKED[view]
    assert opened_total(side.href, r.context) == HAND_WORKED[view]


@pytest.mark.parametrize("view", sorted(VIEWS))
def test_every_clock_hero_figure_prints_its_trades_total_in_its_view(view):
    r = _record_of(view)
    seen = [
        (key, side.label, formatting.whole(side.net), opened_total(side.href, r.context))
        for key, side in hero_sides(r)
        if side.href
    ]
    assert {key for key, *_ in seen} >= {"by-hour", "first-30", "costliest-hour"}
    assert [x for x in seen if x[2] != x[3]] == []
