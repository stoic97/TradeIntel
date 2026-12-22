"""TICKET-1147: Home's "Biggest drop … from …" names the high the drop fell from.

``biggest_drop`` measures the largest fall from the running high at the time, but the card
printed "from" as the record's all-time high. The two differ when the all-time high came after
the drop, and then the card named a high he had not reached yet.

The record, worked by hand (three trades, one a day):
  day 1  +1,000   running +1,000   the high the drop falls from
  day 2    -600   running   +400   the low: a drop of 600
  day 3  +2,000   running +2,400   his all-time high, after the drop
So: "Biggest drop −₹600 from +₹1,000", and +1,000 − 600 = +400, the low it reached. Home's
Know your numbers prints it so (``home_numbers``); the candle builder decides the same drop.
What you risk's "deepest fall" already reads the same drop (from day 1 to day 2).
"""

from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from services.production.api import home_numbers as HN
from services.production.api import how_you_got_here as H
from services.production.mirror import metrics as mx
from services.shared.schemas import scope_v1 as s

IST = ZoneInfo("Asia/Kolkata")
D = Decimal
START = datetime(2026, 3, 2, 10, 0, tzinfo=IST)


def trip(n: int, net: int) -> mx.Trip:
    opened = START + timedelta(days=n)
    line = mx.TradeLine("NIFTY", "OPT", "Buy", 75, D(100), D(100), D(net), entry_ts=opened)
    return mx.Trip(
        trip_id=f"t{n}",
        symbol="NIFTY",
        trading_day=opened.date().isoformat(),
        entry_ts=opened,
        exit_ts=opened + timedelta(minutes=10),
        holding_seconds=600,
        net=D(net),
        lots=1,
        risk_unit_source=s.RiskUnitSourceV1.PREMIUM_PAID,
        is_option=True,
        lines=(line,),
    )


RECORD = [trip(0, 1000), trip(1, -600), trip(2, 2000)]


class Imp:
    fees_available = False
    export_date = None


def test_the_record_falls_before_its_all_time_high():
    drop = mx.biggest_drop(RECORD)
    assert drop.value == D(600) and drop.from_day == "2026-03-02" and drop.to_day == "2026-03-03"
    assert mx.running_result(RECORD).high.value == D(2400)


def test_the_drop_names_the_high_it_fell_from():
    """The How card that first printed it is retired (1321, comment 18938). Home prints it in
    Know your numbers ("Biggest drop", "from …"), and the candle builder still decides it."""
    nets = {t.trip_id: t.net for t in RECORD}
    tile = HN._drop(RECORD, nets)
    assert (tile["value"], tile["from"]) == (D(600), D(1000))
    view = H.build(RECORD, Imp())
    assert (view["drop"], view["drop_from"]) == (D(600), D(1000))
    assert view["high"] == D(2400)


def test_from_less_the_drop_is_the_low_it_reached():
    drop = mx.biggest_drop(RECORD)
    assert getattr(drop, "from_value", None) is not None, "the drop carries the high it fell from"
    assert drop.from_value - drop.value == D(400)


def test_what_you_risk_reads_the_same_drop():
    fall, drop = mx.deepest_fall(RECORD), mx.biggest_drop(RECORD)
    assert (fall.amount, fall.from_day, fall.to_day) == (drop.value, drop.from_day, drop.to_day)
