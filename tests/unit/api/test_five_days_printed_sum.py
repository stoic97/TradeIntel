"""The best-five and worst-five days' totals are the sum of the five day figures printed under
them, to the rupee, on the money hero, its Numbers to remember and the two days pages.

Each day's figure is rounded to whole rupees as it is printed (once, half away from zero); the
totals round the exact sum of the five days once. With paise on every day the two differ.

The record is made up: NIFTY options, 10 weekdays, two trades each, closed in this order:
    days 1-5    -100.60 then  -0.70   day -101.30, printed -101
    days 6-10    +50.70 then  +0.10   day  +50.80, printed  +51
Worked by hand, each trade rounded along its day's running result (scope_map.trade_nets):
    -100.60 -> -101, then -101.30 -> -101: the trades print -101 and 0, the day -101
     +50.70 ->  +51, then  +50.80 ->  +51: the trades print  +51 and 0, the day  +51
So the five worst days print -101 five times and add to -505 (the exact sum -506.50, rounded
once, half away from zero, prints -507); the five best print +51 five times and add to +255
(exact +254.00 prints +254).
"""

from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal
from urllib.parse import parse_qs, urlparse

import pytest

from services.production.api import formatting
from services.production.api import heroes as H
from services.production.api import scope_facts as SF
from services.production.api import trade_list as TL
from services.production.mirror import metrics as mx
from services.shared.schemas import scope_v1 as s
from tests.helpers.scope_chapters import IMP

D = Decimal
FIRST_MONDAY = datetime.fromisoformat("2026-09-07T00:00:00+05:30")
WORST, BEST = -505, 255  # hand-worked in the module docstring


def _trip(tid: str, day: datetime, minute: int, net: str) -> mx.Trip:
    entry = day.replace(hour=10, minute=minute)
    exit_ = entry + timedelta(minutes=5)
    line = mx.TradeLine(
        symbol="NIFTY",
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
        symbol="NIFTY",
        trading_day=entry.date().isoformat(),
        entry_ts=entry,
        exit_ts=exit_,
        holding_seconds=300,
        net=D(net),
        lots=1,
        risk_unit_source=s.RiskUnitSourceV1.DECLARED_BUDGET,
        lines=(line,),
    )


def _record() -> list[mx.Trip]:
    days = [FIRST_MONDAY + timedelta(days=w * 7 + d) for w in range(2) for d in range(5)]
    out = []
    for i, day in enumerate(days):
        first, second = ("-100.60", "-0.70") if i < 5 else ("50.70", "0.10")
        out.append(_trip(f"a{i:02d}", day, 0, first))
        out.append(_trip(f"b{i:02d}", day, 10, second))
    return out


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


def printed_days(key: str) -> list[int]:
    """The five day figures a block prints under its total, each as printed."""
    return [formatting.whole(d.net) for d in CTX[key].days]


def test_the_fixture_is_where_the_two_ways_of_rounding_differ():
    assert printed_days("worst_days") == [-101] * 5 and printed_days("best_days") == [51] * 5
    exact = sum((d.net for d in CTX["worst_days"].days), D(0))
    assert formatting.whole(exact) == -507 != WORST


@pytest.mark.parametrize(
    ("key", "expected"), [("worst_days", WORST), ("best_days", BEST)], ids=["worst", "best"]
)
def test_each_five_days_total_is_the_sum_of_its_printed_days(key, expected):
    assert formatting.whole(CTX[key].sum) == sum(printed_days(key)) == expected


def test_the_money_hero_prints_the_five_days_sums_and_opens_their_totals():
    block = next(b for b in H._money_blocks(RECORD) if b.key == "days")
    worst, best = block.sides
    assert formatting.whole(worst.net) == sum(printed_days("worst_days")) == WORST
    assert formatting.whole(best.net) == sum(printed_days("best_days")) == BEST
    assert opened_total(worst.href) == WORST and opened_total(best.href) == BEST


def test_numbers_to_remember_prints_the_same_five_days_sums():
    cards = {r.key: r.figure for r in H._money_remember(RECORD)}
    assert formatting.whole(cards["worst-five"].net) == WORST
    assert formatting.whole(cards["best-five"].net) == BEST


@pytest.mark.parametrize(
    ("key", "blocks", "expected"),
    [("worst-days", "day_blocks", WORST), ("best-days", "best_day_blocks", BEST)],
    ids=["worst", "best"],
)
def test_each_days_page_leads_with_the_sum_of_the_day_blocks_it_prints(key, blocks, expected):
    lead = SF._figure(key, CTX, IMP).value
    day_figures = [formatting.whole(b.net) for b in CTX[blocks]]
    assert lead == formatting.rupees(sum(day_figures)) == formatting.rupees(expected)


def test_the_worst_days_mini_says_the_same_five_days_sum():
    _chart, words = SF._mini("worst-days", CTX, IMP)
    assert formatting.rupees(WORST) in words
