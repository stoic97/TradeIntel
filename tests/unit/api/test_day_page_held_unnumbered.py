"""TICKET-1166: the held row on a day page carries no number.

Found on the train-3 retest of 1137 (staging, 4 Dec 2026): a day page said "18 trades opened this
day", its numbered list ran 1 to 18, and the position opened months before and closed that day sat
under its own label but was numbered 19, carrying the count straight across the label.

Pinned here, on a made-up day with two trades opened that day and one held row: the numbers on the
list are 1 and 2 and nothing else, no 3 anywhere (not as a row number, an anchor or a list start),
and the held row still shows with its own opening date.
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
    """A price layer with an underlying for every trade and no bars: the list still shows."""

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


TODAY = [trip("a", at(DAY, 9, 20), at(DAY, 9, 40)), trip("b", at(DAY, 10, 0), at(DAY, 10, 10))]
HELD = trip("h", at(OLD, 14, 1), at(DAY, 15, 8))
LEGS = {t.trip_id: ("NSE", "NIFTY") for t in [*TODAY, HELD]}


def rendered_html() -> str:
    from services.production.api.app import TEMPLATES

    view = DC.build(NoBars(), DAY, [*TODAY, HELD], LEGS, {}, None)
    return TEMPLATES.env.get_template("scope/_market_chart.html").render(chart=view)


def text(html: str) -> str:
    return " ".join(re.sub(r"<[^>]+>", " ", html).split())


def test_the_numbers_run_one_to_the_count_opened_that_day_and_no_further():
    html = rendered_html()
    numbers = [n.strip() for n in re.findall(r'class="dc-row__n[^"]*"[^>]*>([^<]*)<', html)]
    assert [n for n in numbers if n] == ["1", "2"]


def test_no_three_appears_as_a_number_anchor_or_list_start():
    html = rendered_html()
    assert 'id="trade-3"' not in html
    assert 'start="3"' not in html
    assert not re.search(r">\s*3\s*<", html)


def test_the_held_row_still_shows_with_its_own_opening_date():
    said = text(rendered_html())
    assert "Closed this day, opened on an earlier day:" in said
    assert "opened 31 Dec 2025 14:01 · closed 02 Mar 2026 15:08" in said
