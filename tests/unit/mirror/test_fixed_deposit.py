"""TICKET-1159: what the same capital would have earned in a fixed deposit over his record's span.

The interest is the capital compounded quarterly at the deposit rate over the record's own
days: capital x ((1 + rate/4) ** (4 x days/365) - 1). One place computes it (metrics.py). The
expected values below were worked by hand from that formula, before the code existed:

    rate 6.25% a year: a quarter's growth is 1 + 0.0625/4 = 1.015625
    1.015625 ** 2 = 1.031494140625
    1.015625 ** 4 = 1.031494140625 ** 2 = 1.063980162143707275390625

    A. capital 2,00,000, 365 days: exponent 4 x 365/365 = 4
       200000 x 0.063980162143707275390625 = 12796.032428741455078125 (exact)
    B. capital 1,00,000, 73 days: exponent 4 x 73/365 = 0.8
       1.015625 ** 0.8 = 1.01248058978... ; 100000 x 0.01248058978... = 1248.06 to the paisa
    C. capital 1,00,000, 0 days (one day's record): exponent 0, nothing earned: 0

Days are calendar days from the first trade day of the record to its last, last minus first:
14 Oct to 16 Oct is 2. Nothing is annualised: the rate is applied over those days only.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from services.production.journal import constants as k
from services.production.mirror import metrics as mx
from services.shared.schemas import scope_v1 as s

D = Decimal
IST = ZoneInfo("Asia/Kolkata")
PAISA = D("0.01")


def _interest(*args):
    return getattr(mx, "fixed_deposit_interest", lambda *a: None)(*args)


def trip(tid: str, when: str, net: str) -> mx.Trip:
    leave = datetime.fromisoformat(when).replace(tzinfo=IST)
    entry = leave - timedelta(minutes=20)
    line = mx.TradeLine("NIFTY", "OPT", "Buy", 1, None, None, D(net), entry_ts=entry)
    return mx.Trip(
        trip_id=tid,
        symbol="NIFTY",
        trading_day=entry.date().isoformat(),
        entry_ts=entry,
        exit_ts=leave,
        holding_seconds=1200,
        net=D(net),
        lots=1,
        risk_unit_source=s.RiskUnitSourceV1.PREMIUM_PAID,
        is_option=True,
        lines=(line,),
    )


def test_a_year_at_the_rate_is_four_quarters_compounded():
    # Fixture A, worked in the module docstring.
    assert _interest(D(200000), D("6.25"), 365) == D("12796.032428741455078125")


def test_a_part_of_a_year_compounds_over_its_own_days_only():
    # Fixture B: 73 days is four fifths of a quarter-count of 4, so the exponent is 0.8.
    got = _interest(D(100000), D("6.25"), 73)
    assert got is not None and got.quantize(PAISA) == D("1248.06")


def test_no_days_earn_nothing():
    # Fixture C.
    assert _interest(D(100000), D("6.25"), 0) == 0


def test_the_record_read_sets_his_net_beside_the_deposit_over_his_own_span():
    record = [
        trip("a", "2026-10-16T11:00", "-300"),
        trip("b", "2026-10-14T10:00", "500"),
        trip("c", "2026-10-15T12:00", "50.25"),
    ]
    read = getattr(mx, "fixed_deposit", lambda *a: None)(record, D(100000), D("6.25"))
    assert read is not None
    # First trade day 14 Oct, last 16 Oct: 2 calendar days. Net 500 - 300 + 50.25 = 250.25.
    assert (read.first, read.last, read.days) == ("2026-10-14", "2026-10-16", 2)
    assert read.net == D("250.25")
    assert (read.capital, read.rate) == (D(100000), D("6.25"))
    # 100000 x (1.015625 ** (8/365) - 1) = 33.9875531694... (see the page test's working)
    assert read.interest == _interest(D(100000), D("6.25"), 2)
    assert read.interest.quantize(PAISA) == D("33.99")


def test_with_no_capital_there_is_no_read():
    record = [trip("a", "2026-10-14T10:00", "500")]
    assert getattr(mx, "fixed_deposit", lambda *a: "absent")(record, None, D("6.25")) is None


def test_the_rate_is_one_constant_with_its_source_and_date():
    assert getattr(k, "FIXED_DEPOSIT_RATE_PERCENT", None) == D("6.25")
    argument = k.ARGUMENTS.get("FIXED_DEPOSIT_RATE_PERCENT", "")
    for words in (
        "State Bank of India",
        "one-year fixed deposit",
        "15 Dec 2025",
        "3 Dec 2026",
        "Confirmed by Pawan on the ticket, 4 Dec 2026",
    ):
        assert words in argument, words
    assert "Proposed" not in argument
    # The day it was read, printed on the page beside the rate, changes with it in one place.
    assert getattr(k, "FIXED_DEPOSIT_RATE_READ_ON", None) == "2026-12-03"
