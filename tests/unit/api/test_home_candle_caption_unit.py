"""TICKET-1141: Home's candle caption names its unit.

Found in train-3 UAT (staging, 1 Dec 2026): "How you got here" said "showing your last 60 of
361". The 361 counts candles at the chosen timeframe and was the one count on Home with no
noun. D9 signed (rikk, in Pawan's absence, 1 Dec): "showing your last 60 of 361 days", and
"… of N weeks" / "… of N months", the noun following the timeframe.

Pinned on made-up records long enough to cut at each timeframe. The card and its caption are
retired (1321, comment 18938: Account progress replaced it on Home); the cut the caption counted
is decided in the candle builder and read here on the view it returns.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest

from services.production.api import how_you_got_here as H
from services.production.mirror import metrics as mx
from services.shared.schemas import scope_v1 as s

IST = ZoneInfo("Asia/Kolkata")
D = Decimal


def trip(n: int, opened: datetime) -> mx.Trip:
    net = D(300) if n % 3 else D(-500)
    line = mx.TradeLine("NIFTY", "OPT", "Buy", 75, D(100), D(100), net, entry_ts=opened)
    return mx.Trip(
        trip_id=f"t{n}",
        symbol="NIFTY",
        trading_day=opened.date().isoformat(),
        entry_ts=opened,
        exit_ts=opened + timedelta(minutes=10),
        holding_seconds=600,
        net=net,
        lots=1,
        risk_unit_source=s.RiskUnitSourceV1.PREMIUM_PAID,
        is_option=True,
        lines=(line,),
    )


def record(days: int) -> list[mx.Trip]:
    start = datetime(2019, 1, 7, 9, 30, tzinfo=IST)
    return [trip(n, start + timedelta(days=n)) for n in range(days)]


class Imp:
    fees_available = False
    export_date = None


@pytest.mark.parametrize(("days", "tf"), [(100, "d"), (450, "w"), (1900, "m")])
def test_a_long_record_is_cut_to_its_last_60_candles(days, tf):
    view = H.build(record(days), Imp(), tf=tf)
    cut = view["cut"]
    assert cut and cut[0] == 60 and cut[1] > 60
    assert cut == (60, len(view["run"].candles[view["frame"]]))
