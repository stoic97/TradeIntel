"""TICKET-1137: the day page's market-chart list holds the trades its heading counts.

Found in train-3 UAT (staging, 30 Nov 2026): a day page said "18 trades opened this day" and its
numbered list under the market chart held 19 rows. The 19th was a position opened months before
and closed that day, written "<opening date> 14:01 to 15:08", which reads as a one-hour trade on
the day it was opened.

Pinned here, on a made-up day: the numbered list holds exactly the trades opened that day; a
position opened earlier and closed that day is in a list of its own, under a line that says what
it is; and its row carries both its opening and its closing date. The chart's marks keep one
number per trade across both lists.
"""

from __future__ import annotations

import re
from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal

from services.production.api import market_chart as DC
from services.production.mirror import metrics as mx
from services.shared.schemas import scope_v1 as s

IST = timezone(timedelta(hours=5, minutes=30))
DAY = date(2026, 3, 2)
OLD = date(2025, 12, 31)


class NoBars:
    """A price layer with an underlying for every trade and no bars for any day: the chart
    shows its no-data line and still lists the day's trades."""

    def underlying_of(self, exchange, symbol):
        return "NIFTY"

    def series(self, underlying):
        return None


def at(day: date, hh: int, mm: int) -> datetime:
    return datetime(day.year, day.month, day.day, hh, mm, tzinfo=IST).astimezone(UTC)


def trip(tid: str, opened: datetime, closed: datetime) -> mx.Trip:
    line = mx.TradeLine("NIFTY", "OPT", "Buy", 75, Decimal(100), Decimal(100), Decimal(10))
    return mx.Trip(
        trip_id=tid,
        symbol="NIFTY",
        trading_day=opened.astimezone(IST).date().isoformat(),
        entry_ts=opened,
        exit_ts=closed,
        holding_seconds=int((closed - opened).total_seconds()),
        net=Decimal(10),
        lots=1,
        risk_unit_source=s.RiskUnitSourceV1.PREMIUM_PAID,
        is_option=True,
        lines=(line,),
    )


# Two trades opened on DAY, and one opened on OLD at 14:01 and closed on DAY at 15:08.
TODAY = [trip("a", at(DAY, 9, 20), at(DAY, 9, 40)), trip("b", at(DAY, 10, 0), at(DAY, 10, 10))]
HELD = trip("h", at(OLD, 14, 1), at(DAY, 15, 8))
LEGS = {t.trip_id: ("NSE", "NIFTY") for t in [*TODAY, HELD]}


def chart():
    return DC.build(NoBars(), DAY, [*TODAY, HELD], LEGS, {}, None)


def rendered() -> str:
    from services.production.api.app import TEMPLATES

    html = TEMPLATES.env.get_template("scope/_market_chart.html").render(chart=chart())
    return " ".join(re.sub(r"<[^>]+>", " ", html).split())


def test_the_numbered_list_holds_only_the_trades_opened_that_day():
    view = chart()
    assert [r.trip_id for r in view["rows"]] == ["a", "b"]
    assert [r.trip_id for r in view["held_rows"]] == ["h"]


def test_the_held_position_carries_no_number_after_the_days_trades():
    # TICKET-1166: the numbers count the trades opened that day; the held row links by its own anchor.
    view = chart()
    assert [r.number for r in view["rows"]] == [1, 2]
    assert [(r.number, r.anchor) for r in view["held_rows"]] == [(None, "held-1")]


def test_the_held_list_says_what_it_is():
    said = rendered()
    assert "Closed this day, opened on an earlier day:" in said
    assert said.index("Closed this day, opened on an earlier day:") > said.index(
        "NIFTY · 10:00 to 10:10"
    )


def test_a_held_row_carries_both_its_dates():
    said = rendered()
    assert "opened 31 Dec 2025 14:01 · closed 02 Mar 2026 15:08" in said
    assert "31 Dec 2025 14:01 to 15:08" not in said


def test_a_day_with_nothing_held_has_no_held_list():
    view = DC.build(NoBars(), DAY, TODAY, LEGS, {}, None)
    assert view["held_rows"] == []
    from services.production.api.app import TEMPLATES

    html = TEMPLATES.env.get_template("scope/_market_chart.html").render(chart=view)
    assert "opened on an earlier day" not in html
