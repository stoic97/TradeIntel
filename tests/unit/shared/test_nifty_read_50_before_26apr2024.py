"""A NIFTY contract traded before 26 Apr 2024 reads 50 on the read path too [TICKET-1189].

Follow-up to TICKET-1187. The expected answers are worked from NSE's own circular, not read
back from the profile:

  NSE/FAOP/61415, 2 Apr 2024  the lot was 50 until the 25 lot took effect for every contract
                              available from trade date 26 Apr 2024. So on every trade date up
                              to and including 25 Apr 2024 every NIFTY contract is 50, a far
                              contract listed in the 50 era included. The 25 lot is listed on
                              the day it takes effect, so no window opens where both are alive.
  NSE/FAOP/47854              the 50 lot's first trade date on the read path is 26 Jun 2021 and
                              its first all-50 trading day is 23 Jul 2021.

Hand arithmetic: 100 = 2 x 50, 50 = 2 x 25. The read path (lot_for_contract, a readable
expiry) and the deduced path (lot_for_trading_day, 1187) must agree on every weekday from
23 Jul 2021 to 25 Apr 2024 for a contract expiring after 25 Apr 2024.
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

import pytest

from services.production.ctr.profiles import registry as reg
from services.production.mirror import loader

NIFTY = reg.load_all(loader.PROFILE_DIR)[("NSE", "NIFTY")]
TEN_APR = date(2024, 4, 10)

# A quarterly, a monthly, a weekly, and the contracts after it in the 25, 75 and 65 entries.
FAR_EXPIRIES = [
    (date(2024, 5, 2), "weekly"),
    (date(2024, 5, 30), "monthly"),
    (date(2024, 6, 27), "monthly"),
    (date(2024, 9, 26), None),
    (date(2025, 1, 30), None),
    (date(2025, 3, 27), None),
    (date(2026, 3, 31), "quarterly"),
]


def read(expiry, traded, cycle=None):
    found = NIFTY.lot_for_contract(expiry, traded, cycle)
    return found.units if isinstance(found, reg.LotFound) else found


def deduced(day):
    found = NIFTY.lot_for_trading_day(day)
    return found.units if isinstance(found, reg.LotFound) else found


@pytest.mark.parametrize("expiry,cycle", FAR_EXPIRIES)
def test_a_far_contract_traded_on_10_apr_2024_reads_50(expiry, cycle):
    assert read(expiry, TEN_APR) == Decimal(50), expiry
    assert read(expiry, TEN_APR, cycle) == Decimal(50), expiry


@pytest.mark.parametrize("expiry,cycle", FAR_EXPIRIES)
def test_the_read_and_deduced_paths_agree_on_10_apr_2024(expiry, cycle):
    assert deduced(TEN_APR) == Decimal(50)
    assert read(expiry, TEN_APR, cycle) == deduced(TEN_APR)


def test_the_source_is_cited_beside_the_rule():
    switch = next(sw for sw in NIFTY.lot_switches if sw.before == Decimal(50))
    assert switch.after == Decimal(25)
    assert switch.through_day == date(2024, 4, 25)
    assert "NSE/FAOP/61415" in switch.source and "2 Apr 2024" in switch.source


@pytest.mark.parametrize("expiry,cycle", [FAR_EXPIRIES[0], FAR_EXPIRIES[2], FAR_EXPIRIES[6]])
def test_read_equals_deduced_on_every_weekday_from_23_jul_2021_to_25_apr_2024(expiry, cycle):
    day, checked = date(2021, 7, 23), 0
    while day <= date(2024, 4, 25):
        if day.weekday() < 5:
            assert read(expiry, day, cycle) == deduced(day) == Decimal(50), (expiry, day)
            checked += 1
        day += timedelta(days=1)
    assert checked > 600


def test_the_last_50_day_is_25_apr_2024_and_25_starts_the_next_day():
    assert read(date(2024, 5, 30), date(2024, 4, 25), "monthly") == Decimal(50)
    assert read(date(2024, 5, 30), date(2024, 4, 26), "monthly") == Decimal(25)
    assert read(date(2024, 5, 2), date(2024, 4, 29), "weekly") == Decimal(25)
    assert read(date(2024, 5, 2), date(2024, 4, 26)) == Decimal(25)


def test_a_trade_from_26_apr_2024_reads_what_it_read_before():
    assert read(date(2025, 3, 27), date(2024, 6, 3)) == Decimal(25)  # an existing quarterly
    assert read(date(2025, 3, 27), date(2024, 12, 26)) == Decimal(25)
    assert read(date(2025, 3, 27), date(2024, 12, 27)) == Decimal(75)
    assert read(date(2026, 3, 31), date(2025, 12, 31)) == Decimal(65)
    for expiry in (date(2026, 3, 31), date(2026, 6, 30)):  # no 75 or 25 stated for these: a miss
        found = read(expiry, date(2024, 6, 3))
        assert isinstance(found, reg.LotMiss) and found.reason == reg.MISS_TRADED_EARLY, expiry


def test_a_trade_before_23_jul_2021_and_the_old_expiries_are_unchanged():
    for expiry, _ in FAR_EXPIRIES:
        for traded in (date(2021, 4, 30), date(2021, 6, 10), date(2021, 6, 25)):
            found = read(expiry, traded)
            assert isinstance(found, reg.LotMiss), (expiry, traded)
            assert found.reason == reg.MISS_TRADED_EARLY, (expiry, traded)
    assert read(date(2024, 4, 25), TEN_APR) == Decimal(50)
    # TICKET-1286 states the 75 era (NSE/FAOP/30449; 47854 keeps the July 2021 weeklies at 75).
    assert read(date(2021, 7, 22), date(2021, 7, 1)) == Decimal(75)
    assert read(date(2017, 12, 28), date(2017, 12, 1)).reason == reg.MISS_BEFORE_EARLIEST


def test_with_no_trade_date_a_far_contract_reads_the_table_as_before():
    for expiry in (date(2024, 5, 2), date(2024, 5, 30), date(2024, 9, 26)):
        found = NIFTY.lot_for_contract(expiry, None)
        assert isinstance(found, reg.LotFound) and found.units == Decimal(25), expiry


def test_the_profile_version_is_7():
    assert NIFTY.version == "7"  # TICKET-1286 added the 75 entry
