"""TICKET-1141: Home's candle caption names its unit.

Found in train-3 UAT (staging, 1 Dec 2026): "How you got here" said "showing your last 60 of
361". The 361 counts candles at the chosen timeframe and was the one count on Home with no
noun. D9 signed (rikk, in Pawan's absence, 1 Dec): "showing your last 60 of 361 days", and
"… of N weeks" / "… of N months", the noun following the timeframe.

Pinned on made-up records long enough to cut at each timeframe, read off the rendered card.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta
from decimal import Decimal
from html import unescape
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


def caption(days: int, tf: str) -> tuple[str, tuple[int, int]]:
    from services.production.api.app import TEMPLATES

    view = H.build(record(days), Imp(), tf=tf)
    html = TEMPLATES.env.get_template("_how_you_got_here.html").render(how=view)
    text = " ".join(unescape(re.sub(r"<[^>]+>", " ", html)).split())
    return text, view["cut"]


@pytest.mark.parametrize(
    ("days", "tf", "unit"), [(100, "d", "days"), (450, "w", "weeks"), (1900, "m", "months")]
)
def test_the_caption_names_its_unit(days, tf, unit):
    text, cut = caption(days, tf)
    assert cut and cut[0] == 60 and cut[1] > 60
    assert f"showing your last 60 of {cut[1]:,} {unit}" in text, text


def test_no_caption_ends_on_a_bare_count():
    text, _ = caption(100, "d")
    assert not re.search(
        r"showing your last 60 of [\d,]+(?![\d,])(?! (days|weeks|months))", text
    ), text
