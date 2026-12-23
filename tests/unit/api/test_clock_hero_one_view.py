"""The clock hero prints, for every figure that opens trades, the total the page its link opens
prints, and each book's figures are The clock page's for that book with that book chosen on the
report filter, to the rupee.

A trade's figure is the step in a running result, each running result cut toward zero
(``scope_map.trade_nets``). Along the whole day (every book's trades), a Crude options trade can
cut a rupee apart from the same trade along Crude options' own day, which is what The clock
prints with Book = Crude options chosen. The clock is one clock per book, so every hour on it,
and the clock's trades list, is cut along its book's own day: the hero's Crude options block
under All books, The clock page under Book = Crude options and the trades page either opens
print one figure.

The record is made up: 4 weekdays, each with two trades, closed in this order:
    N  NIFTY options     10:05-10:20   +0.60
    C  Crude options     20:10-20:20   -100.30   (MCX evening)
Worked by hand:
    the whole day   running +0.60 -> 0, then -99.70 -> -99    C would print -99
    Crude's day     running -100.30 -> -100                   C prints -100
So Crude options at 20:00 (4 trades) prints -400 in every view (the whole day's cut would give
-396, the exact sum -401.20 cut once -401).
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
CRUDE_20 = -400  # hand-worked in the module docstring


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


def test_the_fixture_is_where_the_whole_day_and_the_books_day_differ():
    """The record is worth testing on: along the whole day the Crude hour would print -396."""
    whole_day = SF.S.trade_nets(TRIPS)
    crude = [t for t in TRIPS if t.symbol == "CRUDEOIL"]
    assert formatting.whole(SF.S.printed_sum(crude, whole_day)) == -396
    assert formatting.whole(sum((t.net for t in crude), D(0))) == -401


def test_the_heros_crude_block_is_the_clock_page_with_crude_chosen():
    """The one tap from the UAT: the hero under All books, its Crude options costliest hour,
    against The clock page with Book = Crude options chosen and the trades page the hero opens."""
    hero = _record_of("all books")
    by_hour = next(b for b in H._clock_blocks(hero) if b.key == "by-hour")
    (book,) = [b for b in by_hour.data["books"] if b["view"]["book"] == CRUDE]
    crude_view = SF.record_context(VIEWS["crude chosen"])
    assert formatting.whole(book["costliest"]["net"]) == CRUDE_20
    assert formatting.whole(clock_row(crude_view, CRUDE, 20)["net"]) == CRUDE_20
    assert opened_total(book["costliest"]["href"], hero.context) == CRUDE_20


@pytest.mark.parametrize("view", sorted(VIEWS))
def test_the_crude_hour_is_one_figure_in_every_view(view):
    ctx = SF.record_context(VIEWS[view])
    row = clock_row(ctx, CRUDE, 20)
    assert formatting.whole(row["net"]) == opened_total(row["href"], ctx) == CRUDE_20


@pytest.mark.parametrize("view", sorted(VIEWS))
def test_the_costliest_hour_is_the_clock_rows_figure_and_its_trades_total(view):
    r = _record_of(view)
    (costliest,) = [rem for rem in H._clock_remember(r) if rem.key == "costliest-hour"]
    side = costliest.figure
    assert side.label == f"20:00 in {CRUDE}" and side.trades == 4
    row = clock_row(r.context, CRUDE, 20)
    assert formatting.whole(side.net) == formatting.whole(row["net"]) == CRUDE_20
    assert opened_total(side.href, r.context) == CRUDE_20


@pytest.mark.parametrize("view", sorted(VIEWS))
def test_every_clock_hero_figure_prints_the_total_its_link_opens(view):
    """Follow each link on the hero: the page it opens totals what the hero printed."""
    r = _record_of(view)
    seen = [
        (key, side.label, formatting.whole(side.net), opened_total(side.href, r.context))
        for key, side in hero_sides(r)
        if side.href
    ]
    assert {key for key, *_ in seen} >= {"by-hour", "first-30", "costliest-hour"}
    assert [x for x in seen if x[2] != x[3]] == []
