"""TICKET-1138: Home's record card shows its held-past-the-day amount in full at phone width.

Found in train-3 UAT (staging, 1 Dec 2026, a 390 px phone): the Whole record cell's line "N trades,
before charges. Held past the day: 27 positions, +₹NN…" was cut mid-figure, so a five-digit amount
read as two digits. The cell is a third of the card. The whole phrase "27 positions, +₹68,741" sat
in one unbreakable span, so it could not wrap and the amount ran off the cell's edge.

The card is retired (1321, comment 18938: Account progress replaced it on Home), and with it
the layout this file pinned (each unbreakable span one short figure; the phrase free to break
between the count and the amount). What stays, on a made-up record with a five-digit held amount:
the candle builder still carries the held amount in full, to the rupee.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from services.production.api import how_you_got_here as H
from services.production.mirror import metrics as mx
from services.shared.schemas import scope_v1 as s

IST = ZoneInfo("Asia/Kolkata")
D = Decimal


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


def test_the_record_holds_positions_past_the_day_worth_five_digits():
    held = mx.held_past_day(record())
    assert held.count == 3 and held.net == D(68742)


def test_the_held_amount_is_carried_in_full():
    assert H.build(record(), None)["held"] == {"count": 3, "net": D(68742)}
