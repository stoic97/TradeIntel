"""TICKET-1138: Home's record card shows its held-past-the-day amount in full at phone width.

Found in train-3 UAT (staging, 1 Dec 2026, a 390 px phone): the Whole record cell's line "N trades,
before charges. Held past the day: 27 positions, +₹NN…" was cut mid-figure, so a five-digit amount
read as two digits. The cell is a third of the card. The whole phrase "27 positions, +₹68,741" sat
in one unbreakable span, so it could not wrap and the amount ran off the cell's edge.

Pinned here, on a made-up record with a five-digit held amount, read off the rendered card: the
amount is printed in full; every unbreakable span in the card holds one figure and is short
enough for a third of a 390 px card at the note's 11 px mono-ish width; and the phrase may break
between the count and the amount.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta
from decimal import Decimal
from html import unescape
from zoneinfo import ZoneInfo

from services.production.api import how_you_got_here as H
from services.production.mirror import metrics as mx
from services.shared.schemas import scope_v1 as s

IST = ZoneInfo("Asia/Kolkata")
D = Decimal
# A third of a 390 px card, less its padding: about 110 px. At the note's 11 px, a figure much
# past 14 characters cannot fit on one line, so no unbreakable run may be longer than that.
LONGEST_UNBREAKABLE = 14


def trip(tid: str, opened: datetime, closed: datetime, net: int) -> mx.Trip:
    line = mx.TradeLine("NIFTY", "OPT", "Buy", 75, D(100), D(100), D(net), entry_ts=opened)
    return mx.Trip(
        trip_id=tid,
        symbol="NIFTY",
        trading_day=opened.date().isoformat(),
        entry_ts=opened,
        exit_ts=closed,
        holding_seconds=int((closed - opened).total_seconds()),
        net=D(net),
        lots=1,
        risk_unit_source=s.RiskUnitSourceV1.PREMIUM_PAID,
        is_option=True,
        lines=(line,),
    )


def record() -> list[mx.Trip]:
    """Thirty same-day trades of +100 on thirty days, and three positions each held three days
    for +22,914 (three of them: +68,742, five digits)."""
    start = datetime(2026, 3, 2, 9, 30, tzinfo=IST)
    out = [
        trip(f"d{i}", start + timedelta(days=i), start + timedelta(days=i, minutes=10), 100)
        for i in range(30)
    ]
    out += [
        trip(f"h{i}", start + timedelta(days=i), start + timedelta(days=i + 3), 22914)
        for i in range(3)
    ]
    return out


def card() -> str:
    from services.production.api.app import TEMPLATES

    trips = record()
    return TEMPLATES.env.get_template("_how_you_got_here.html").render(how=H.build(trips, None))


def plain(html: str) -> str:
    return " ".join(unescape(re.sub(r"<[^>]+>", " ", html)).split())


def test_the_record_holds_positions_past_the_day_worth_five_digits():
    held = mx.held_past_day(record())
    assert held.count == 3 and held.net == D(68742)


def test_the_held_amount_is_printed_in_full():
    assert "Held past the day: 3 positions, +₹68,742" in plain(card())


def test_no_unbreakable_span_is_wider_than_a_third_of_a_phone_card():
    spans = re.findall(r'<span class="hy-nowrap">(.*?)</span>(?!</span>)', card(), re.DOTALL)
    assert spans, "the card's figures keep their own unbreakable spans"
    too_long = [plain(x) for x in spans if len(plain(x)) > LONGEST_UNBREAKABLE]
    assert too_long == [], too_long


def test_the_count_and_the_amount_may_break_apart():
    note = plain(re.search(r"Held past the day:.*?</span></a>", card(), re.DOTALL).group(0))
    assert "3 positions, +₹68,742" in note
    nowraps = [
        plain(x) for x in re.findall(r'<span class="hy-nowrap">(.*?)</span>', card(), re.DOTALL)
    ]
    assert not any("positions" in x and "₹" in x for x in nowraps), nowraps
