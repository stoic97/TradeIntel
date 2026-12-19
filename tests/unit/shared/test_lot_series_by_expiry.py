"""A lot size belongs to the contract's expiry, and says where it came from [TICKET-966].

Ruling: Jira comment 17886 (Pawan, 5 Dec 2026, 08:52 IST), which supersedes the trade-date
amendment in 17854. January 2025 follows the founder's ruling of 13 Dec 2026, which replaces
17886's named miss for that month: the annexure names its contracts, so each expiry reads its
own lot with no cycle named. Every expected value below is read from NSE's own circulars in
the specs folder, not from the profile it checks:

  NSE/FAOP/47854, 31 Mar 2021  NIFTY 75 -> 50. The July 2021 monthly expiry and beyond, and the
                               August 2021 weekly expiry and beyond, carry 50 (the circular names
                               the months; 29 Jul and 5 Aug 2021 are their calendar expiries).
                               Existing long-term contracts change 75 -> 50 after 25 Jun 2021.
                               TICKET-1286 added the 75 entry (NSE/FAOP/30449, in force from
                               2018), so an expiry up to the July 2021 weeklies is 75; a trade
                               before 26 Jun 2021 in a 50-lot contract is still a named miss.
  NSE/FAOP/61415, 2 Apr 2024   NIFTY 50 -> 25. Contracts available from trade date 26 Apr 2024
                               carry 25. The first 25-lot weekly expires 2 May 2024. The April
                               2024 monthly (25 Apr 2024) stays at 50 and is the last 50-lot
                               expiry (the last weekly is the same day by calendar). Ruling
                               17974 (9 Dec 2026) adds the 50 entry.
  NSE/FAOP/64625, 18 Oct 2024  NIFTY 25 -> 75. Annexure: last 25-lot weekly 19-Dec-2024, first
                               75-lot weekly 02-Jan-2025, last 25-lot monthly 30-Jan-2025, first
                               75-lot monthly 27-Feb-2025. Existing quarterly and half-yearly
                               contracts change on 26 Dec 2024 (EOD); the one named is 27-Mar-2025.
  NSE/FAOP/64672, 22 Oct 2024  Corrigendum to 64625's annexure (the same table).
  NSE/FAOP/64990, 8 Nov 2024   New 75-lot contracts from trade date 21 Nov 2024, not 20 Nov.
  NSE/FAOP/70616, 3 Oct 2025   NIFTY 75 -> 65. Last 75-lot weekly 23-Dec-2025, first 65-lot weekly
                               06-Jan-2026, last 75-lot monthly 30-Dec-2025, first 65-lot monthly
                               27-Jan-2026. Existing quarterly and half-yearly contracts change
                               on 30 Dec 2025 (EOD); the one named is 31-Mar-2026.

Hand arithmetic for the quantities used: 975 = 13 x 75 = 15 x 65, and 150 = 2 x 75 = 6 x 25.

Far-month contracts (from the first existing quarterly or half-yearly the annexure names,
27-Mar-2025 and 31-Mar-2026) follow from the same circulars, read three ways by trade date:

  before 21 Nov 2024   no 75-lot contract has been introduced, so every contract on sale is an
                       existing one and carries 25 (64625, 64990).
  21 Nov to 26 Dec     a contract is either an existing quarterly or half-yearly (25 until the
                       26 Dec 2024 EOD switch) or a new monthly (75). Only its cycle says which.
  after 26 Dec 2024    75, whatever its cycle.

and the same for 75 -> 65 with 29 Oct 2025 (in effect from 28 Oct EOD) and 30 Dec 2025 EOD (70616).
"""

from __future__ import annotations

import re
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import select

from services.production.ctr.adapters import dhan_tradebook
from services.production.ctr.profiles import registry as reg
from services.production.db import models as m
from services.production.db.session import make_session
from services.production.mirror import loader
from tests.helpers.upload import upload, upload_client, upload_engine

ALL = reg.load_all(loader.PROFILE_DIR)
NIFTY = ALL[("NSE", "NIFTY")]


@pytest.fixture()
def client(engine):
    return upload_client(engine)


@pytest.fixture()
def engine():
    return upload_engine()


def lot(expiry: date, traded: date | None = None, cycle: str | None = None):
    """The size as a number, or the miss itself: a miss must never be read as a number."""
    found = NIFTY.lot_for_contract(expiry, traded, cycle)
    return found.units if isinstance(found, reg.LotFound) else found


def lots(quantity: int, expiry: date, traded: date, cycle: str | None = None) -> int:
    return loader.lots_for(quantity, NIFTY, "units", on=traded, expiry=expiry, cycle=cycle)


# ---------- ruling 3, the five required cases ----------


def test_case_1_the_weekly_either_side_of_the_75_to_65_change():
    assert lot(date(2025, 12, 23), date(2025, 12, 10)) == Decimal(75)
    # Traded on 29 Dec 2025, before 65 had a trade-date key: the contract decides, not the day.
    assert lot(date(2026, 1, 6), date(2025, 12, 29)) == Decimal(65)
    assert lots(975, date(2025, 12, 23), date(2025, 12, 29)) == 13
    assert lots(975, date(2026, 1, 6), date(2025, 12, 29)) == 15


def test_case_2_the_january_2025_weekly_and_monthly_where_the_cycle_is_readable():
    assert lot(date(2025, 1, 23), date(2025, 1, 7), cycle="weekly") == Decimal(75)
    assert lot(date(2025, 1, 30), date(2025, 1, 7), cycle="monthly") == Decimal(25)
    assert lots(150, date(2025, 1, 23), date(2025, 1, 7), cycle="weekly") == 2
    assert lots(150, date(2025, 1, 30), date(2025, 1, 7), cycle="monthly") == 6


def test_case_3_a_january_2025_expiry_reads_its_own_lot_with_no_cycle_named():
    """Founder's ruling, 13 Dec 2026, replacing 17886's named miss for January 2025.

    64625's annexure names that month's contracts, so a row that gives only an expiry reads:
    the weeklies of 2, 9, 16 and 23 Jan 2025 are 75, and 30 Jan 2025 is the monthly at 25.
    No weekly shares the monthly's day (the annexure's weeklies run 19 Dec 2024, then
    2 Jan 2025, with none on the December monthly's 26 Dec). Hand arithmetic: 150 = 2 x 75,
    75 = 3 x 25, and 50 is no whole number of 75s.
    """
    for weekly in (date(2025, 1, 2), date(2025, 1, 9), date(2025, 1, 16), date(2025, 1, 23)):
        assert lot(weekly, date(2025, 1, 2)) == Decimal(75), weekly
    assert lot(date(2025, 1, 30), date(2025, 1, 7)) == Decimal(25)
    assert lots(150, date(2025, 1, 23), date(2025, 1, 7)) == 2
    assert lots(75, date(2025, 1, 30), date(2025, 1, 7)) == 3
    with pytest.raises(loader.MisdeclaredQuantityUnit) as raised:
        lots(50, date(2025, 1, 23), date(2025, 1, 7))
    assert not isinstance(raised.value, loader.LotSizeNotReady)


def test_case_4_a_quarterly_reads_its_old_lot_then_its_new_one_across_the_switch_date():
    mar_2025 = date(2025, 3, 27)  # 64625's annexure: revised from 26 Dec 2024, EOD
    assert lot(mar_2025, date(2024, 12, 26)) == Decimal(25)
    assert lot(mar_2025, date(2024, 12, 27)) == Decimal(75)
    mar_2026 = date(2026, 3, 31)  # 70616's annexure: revised from 30 Dec 2025, EOD
    assert lot(mar_2026, date(2025, 12, 30)) == Decimal(75)
    assert lot(mar_2026, date(2025, 12, 31)) == Decimal(65)
    assert lots(150, mar_2025, date(2024, 12, 26)) == 6
    assert lots(150, mar_2025, date(2024, 12, 27)) == 2


def test_case_5_an_expiry_before_the_earliest_entry_is_a_miss_never_the_nearest_value():
    """Nothing before 1 Jan 2018 is stated (TICKET-1286), so an earlier expiry is a named miss."""
    for expiry in (date(2017, 12, 28), date(2017, 6, 29), date(2015, 1, 29)):
        found = lot(expiry, date(2017, 6, 1))
        assert isinstance(found, reg.LotMiss), expiry
        assert not isinstance(found, Decimal), expiry
        assert found.reason == reg.MISS_BEFORE_EARLIEST, expiry
    with pytest.raises(loader.LotSizeNotReady):
        lots(75, date(2017, 12, 28), date(2017, 6, 1))


def test_the_first_50_lot_expiries_are_the_monthly_and_the_august_weekly():
    """47854 names July 2021's monthly and August 2021's weekly; the days are calendar expiries."""
    monthly = NIFTY.lot_for_contract(date(2021, 7, 29), date(2021, 7, 1), "monthly")
    assert isinstance(monthly, reg.LotFound) and monthly.units == Decimal(50)
    assert "NSE/FAOP/47854, 31 Mar 2021" in monthly.source
    weekly = NIFTY.lot_for_contract(date(2021, 8, 5), date(2021, 7, 20), "weekly")
    assert isinstance(weekly, reg.LotFound) and weekly.units == Decimal(50)
    assert lots(100, date(2021, 7, 29), date(2021, 7, 1)) == 2
    assert lots(100, date(2021, 8, 5), date(2021, 7, 20)) == 2


def test_a_weekly_expiring_in_july_2021_before_the_first_50_expiry_is_75():
    """47854: the first 50-lot weekly is August 2021's, so the July 2021 weeklies keep 75."""
    for day in (date(2021, 7, 1), date(2021, 7, 8), date(2021, 7, 15), date(2021, 7, 22)):
        assert lot(day, date(2021, 7, 1), cycle="weekly") == Decimal(75), day


def test_the_last_50_lot_expiry_and_the_first_25_lot_weekly_meet_at_61415():
    last = lot(date(2024, 4, 25), date(2024, 4, 10))
    assert last == Decimal(50)  # the April 2024 monthly: 61415 does not revise it
    assert lot(date(2024, 4, 25), date(2024, 4, 10), cycle="weekly") == Decimal(50)
    assert lot(date(2024, 5, 2), date(2024, 4, 29), cycle="weekly") == Decimal(25)
    assert lot(date(2024, 5, 30), date(2024, 5, 6), cycle="monthly") == Decimal(25)
    assert lots(100, date(2024, 4, 25), date(2024, 4, 10)) == 2
    assert lots(100, date(2024, 5, 2), date(2024, 4, 29)) == 4


def test_no_expiry_is_claimed_by_both_the_50_and_the_25_entry_and_none_is_left_to_a_guess():
    fifty, twenty_five = NIFTY.lot_sizes[1:3]
    assert (fifty.units, twenty_five.units) == (Decimal(50), Decimal(25))
    assert fifty.expiries_until < twenty_five.expiries_from
    assert fifty.cycle is None and twenty_five.cycle is None
    for day in (date(2024, 4, 26), date(2024, 4, 30), date(2024, 5, 1)):  # no NIFTY expiry here
        found = lot(day, None)
        assert isinstance(found, reg.LotMiss), day
        assert found.reason == reg.MISS_NO_ENTRY, day


def test_a_trade_before_26_jun_2021_in_a_50_lot_contract_is_a_named_miss_not_a_guess():
    """47854 moves existing far-month contracts 75 -> 50 after 25 Jun 2021; with no 75 entry an
    old far-month contract cannot be told from a new one, so every earlier trade is a miss."""
    for expiry in (date(2021, 7, 29), date(2021, 9, 30), date(2021, 12, 30), date(2022, 3, 31)):
        for traded in (date(2021, 4, 30), date(2021, 6, 10), date(2021, 6, 25)):
            found = lot(expiry, traded)
            assert isinstance(found, reg.LotMiss), (expiry, traded)
            assert found.reason == reg.MISS_TRADED_EARLY, (expiry, traded)
    with pytest.raises(loader.LotSizeNotReady):
        lots(50, date(2021, 9, 30), date(2021, 6, 10))
    assert lot(date(2021, 9, 30), date(2021, 6, 26)) == Decimal(50)  # the first day it is stated


def test_a_trade_before_26_apr_2024_in_a_contract_expiring_after_1_may_2024_reads_50():
    """61415 lists the 25 lot on the day it takes effect (26 Apr 2024), so up to 25 Apr 2024 every
    contract is 50, a far one too. This was a named miss until TICKET-1189 wrote the 50 -> 25
    switch from 61415's own words."""
    for expiry in (date(2024, 5, 2), date(2024, 5, 30), date(2024, 6, 27), date(2024, 9, 26)):
        assert lot(expiry, date(2024, 4, 10)) == Decimal(50), expiry
        assert lots(100, expiry, date(2024, 4, 10)) == 2, expiry
    assert lot(date(2024, 5, 30), date(2024, 4, 26)) == Decimal(25)


def test_a_nifty_quantity_no_lot_divides_names_its_instrument_for_the_page():
    """Main's record page names the instrument from this field (TICKET-1103); a by-expiry
    read must set it too, or a NIFTY file shows the page with no instrument named."""
    with pytest.raises(loader.MisdeclaredQuantityUnit) as raised:
        lots(30, date(2024, 1, 25), date(2024, 1, 2))
    assert not isinstance(raised.value, loader.LotSizeNotReady)
    assert raised.value.instrument == "NIFTY"


def test_a_named_miss_names_its_instrument_and_is_a_lot_data_fault_not_a_quantity_problem():
    """TICKET-1164 (rikk, 18032, Q3 a): every miss uses the "Scope is missing the lot size"
    sentence, which names the instrument. It was None while the page had no sentence of its own."""
    with pytest.raises(loader.LotSizeNotReady) as raised:
        lots(50, date(2017, 12, 28), date(2017, 12, 1))
    assert isinstance(raised.value, loader.LotDataFault)
    assert raised.value.instrument == "NIFTY"


def test_a_jan_2024_contract_as_the_shared_fixtures_use_reads_50_and_is_ready():
    """tests/helpers/read_again.py trades 'NIFTY 25 JAN' on 2-4 Jan 2024, 50 units a lot."""
    for traded in (date(2024, 1, 2), date(2024, 1, 3), date(2024, 1, 4)):
        assert lot(date(2024, 1, 25), traded) == Decimal(50), traded
        assert lots(50, date(2024, 1, 25), traded) == 1, traded
        assert lots(100, date(2024, 1, 25), traded) == 2, traded


# ---------- the table: boundary expiries written in from the circulars ----------


def test_no_expiry_is_covered_by_two_entries_so_no_nifty_entry_needs_a_cycle():
    """A broker's row never says weekly or monthly, so the table must not need to be told."""
    assert all(ls.cycle is None for ls in NIFTY.lot_sizes)
    day = date(2021, 7, 1)
    while day <= date(2026, 12, 31):
        assert sum(not ls.rules_out(day) for ls in NIFTY.lot_sizes) <= 1, day
        day += timedelta(days=1)


def test_the_series_starts_at_75_in_2018_then_50_from_47854():
    units = [ls.units for ls in NIFTY.lot_sizes]
    assert units == [
        Decimal(75),
        Decimal(50),
        Decimal(25),
        Decimal(75),
        Decimal(25),
        Decimal(75),
        Decimal(65),
    ]
    oldest = NIFTY.lot_sizes[0]
    assert oldest.from_day == oldest.expiries_from == date(2018, 1, 1)  # where the table starts
    assert oldest.expiries_until == date(2021, 7, 28)  # the day before 47854's first 50 expiry
    assert "NSE/FAOP/30449, 7 Aug 2015" in (oldest.source or "")
    first, second = NIFTY.lot_sizes[1:3]
    assert first.from_day == date(2021, 6, 26)  # the day after 47854's 25 Jun 2021 far-month switch
    assert first.until_day == date(2024, 4, 25)
    assert first.expiries_from == date(2021, 7, 29)  # 47854: the July 2021 monthly
    assert first.expiries_until == date(2024, 4, 25)  # 61415: the April 2024 monthly, not revised
    assert second.from_day == date(2024, 4, 26)  # 61415: available for trading from this trade date
    assert second.expiries_from == date(2024, 5, 2)  # 61415: the first 25-lot weekly expires here
    assert all(ls.rules_out(date(2017, 12, 28)) for ls in NIFTY.lot_sizes)  # nothing before 2018


def test_the_two_wrong_values_are_corrected():
    assert len(NIFTY.lot_sizes) == 7
    seventy_five = NIFTY.lot_sizes[3]
    assert NIFTY.lot_sizes[5].from_day == seventy_five.from_day  # both 75 entries: 64990
    assert seventy_five.from_day == date(2024, 11, 21)  # 64990, not 20 Nov
    sixty_five = NIFTY.lot_sizes[-1]
    assert sixty_five.from_day != date(2025, 12, 29)  # a trade date no circular gives
    assert sixty_five.expiries_from == date(2026, 1, 6)  # 70616: the first 65-lot weekly
    assert sixty_five.expiries_until is None


def test_the_65_entry_starts_on_the_first_trade_date_a_65_lot_contract_exists():
    """70616: "This circular shall come into effect from October28, 2025 (EOD)."

    In effect at the end of 28 Oct, so the first trade date a 65-lot contract exists is
    29 Oct 2025, the day the 65 lot_switches entry already names as its new_contracts_from.
    The 75 entry works the same way: its from is 64990's new-contracts trade date.
    """
    sixty_five = NIFTY.lot_sizes[-1]
    assert sixty_five.from_day == date(2025, 10, 29)
    assert sixty_five.from_day == NIFTY.lot_switches[1].new_contracts_from
    weekly = date(2026, 1, 6)  # the first 65-lot weekly
    found = NIFTY.lot_for_contract(weekly, date(2025, 10, 28))
    assert isinstance(found, reg.LotMiss), (
        "a 28 Oct 2025 trade is before any 65-lot contract existed"
    )
    assert found.reason == reg.MISS_TRADED_EARLY
    assert lot(weekly, date(2025, 10, 29)) == Decimal(65)


def test_the_boundary_expiries_are_the_circulars():
    assert len(NIFTY.lot_sizes) == 7
    _, fifty, twenty_five, jan_weeklies, jan_monthly, seventy_five, sixty_five = NIFTY.lot_sizes
    assert fifty.expiries_from == date(2021, 7, 29)  # 47854: first 50-lot monthly (calendar day)
    assert fifty.expiries_until == date(2024, 4, 25)  # 61415: last 50-lot monthly
    assert twenty_five.expiries_from == date(2024, 5, 2)  # 61415: first 25-lot weekly
    assert twenty_five.expiries_until == date(2024, 12, 26)  # December 2024 monthly (calendar)
    assert jan_weeklies.units == Decimal(75)
    assert jan_weeklies.expiries_from == date(2025, 1, 2)  # 64625: first 75-lot weekly
    assert jan_weeklies.expiries_until == date(2025, 1, 23)  # last January weekly (calendar)
    assert jan_monthly.units == Decimal(25)
    assert jan_monthly.expiries_from == date(2025, 1, 30)  # 64625: last 25-lot monthly
    assert jan_monthly.expiries_until == date(2025, 1, 30)
    assert seventy_five.expiries_from == date(2025, 2, 6)  # first weekly after it (calendar day)
    assert seventy_five.expiries_until == date(2025, 12, 30)  # last 75-lot monthly
    assert sixty_five.expiries_from == date(2026, 1, 6)  # first 65-lot weekly


@pytest.mark.parametrize(
    ("expiry", "expected"),
    [
        (date(2021, 7, 29), 50),  # first 50-lot monthly (47854; the month's calendar expiry)
        (date(2021, 8, 5), 50),  # first 50-lot weekly (47854; the month's first calendar weekly)
        (date(2024, 4, 25), 50),  # last 50-lot expiry (61415: the April 2024 monthly)
        (date(2024, 5, 2), 25),  # first 25-lot weekly (61415)
        (date(2024, 12, 19), 25),  # last 25-lot weekly (64625)
        (date(2024, 12, 26), 25),  # the December 2024 monthly, the last 25-lot expiry of 2024
        (date(2025, 1, 2), 75),  # first 75-lot weekly (64625)
        (date(2025, 1, 9), 75),  # a January 2025 weekly
        (date(2025, 1, 16), 75),  # a January 2025 weekly
        (date(2025, 1, 23), 75),  # the last weekly before the January monthly
        (date(2025, 1, 30), 25),  # last 25-lot monthly (64625); no weekly shares its day
        (date(2025, 2, 6), 75),  # the first weekly after the January monthly
        (date(2025, 2, 27), 75),  # first 75-lot monthly (64625)
        (date(2025, 12, 30), 75),  # last 75-lot monthly (70616)
        (date(2026, 1, 27), 65),  # first 65-lot monthly (70616)
        (date(2026, 11, 26), 65),  # nothing newer supersedes 70616
    ],
)
def test_the_expiry_alone_decides_whatever_cycle_a_row_names_or_does_not(expiry, expected):
    assert lot(expiry, None) == Decimal(expected)
    assert lot(expiry, None, cycle="weekly") == Decimal(expected)
    assert lot(expiry, None, cycle="monthly") == Decimal(expected)


@pytest.mark.parametrize(
    "day",
    [
        date(2024, 12, 27),
        date(2025, 1, 1),
        date(2025, 1, 24),
        date(2025, 1, 29),
        date(2025, 1, 31),
        date(2025, 2, 5),
    ],
)
def test_a_day_no_contract_expires_on_around_january_2025_is_a_named_miss_not_the_nearest_lot(day):
    found = lot(day, None)
    assert isinstance(found, reg.LotMiss)
    assert found.reason == reg.MISS_NO_ENTRY


def test_an_expiry_between_the_two_75_and_65_boundaries_is_a_miss():
    """No weekly or monthly expiry falls in 31 Dec 2025 to 5 Jan 2026, and no circular names one."""
    found = lot(date(2025, 12, 31), None)
    assert isinstance(found, reg.LotMiss)
    assert found.reason == reg.MISS_NO_ENTRY


def test_an_unreadable_expiry_is_a_named_miss():
    found = NIFTY.lot_for_contract(None, date(2025, 6, 1))
    assert isinstance(found, reg.LotMiss)
    assert found.reason == reg.MISS_EXPIRY_UNREADABLE


def test_a_quarterly_with_no_trade_date_is_a_named_miss():
    found = lot(date(2025, 3, 27), None)
    assert isinstance(found, reg.LotMiss)
    assert found.reason == reg.MISS_TRADE_DATE_NEEDED


# ---------- the source travels with the value ----------

CIRCULAR = re.compile(
    r"NSE/FAOP/\d{5}, \d{1,2} (?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec) \d{4}"
)


def test_every_entry_and_every_switch_names_its_circular_and_its_date():
    assert NIFTY.lot_sizes and NIFTY.lot_switches
    for entry in (*NIFTY.lot_sizes, *NIFTY.lot_switches):
        assert entry.source and CIRCULAR.search(entry.source), entry
    cited = " ".join(e.source for e in (*NIFTY.lot_sizes, *NIFTY.lot_switches))
    for circular in ("47854", "61415", "64625", "64672", "64990", "70616"):
        assert f"NSE/FAOP/{circular}" in cited


def test_the_50_entry_says_the_days_are_calendar_days_for_the_months_the_circular_names():
    source = NIFTY.lot_sizes[1].source
    assert "NSE/FAOP/47854, 31 Mar 2021" in source and "NSE/FAOP/61415, 2 Apr 2024" in source
    assert "calendar" in source and "29 Jul 2021" in source and "5 Aug 2021" in source


def test_a_found_size_carries_its_source():
    found = NIFTY.lot_for_contract(date(2026, 1, 6), date(2025, 12, 29))
    assert isinstance(found, reg.LotFound)
    assert "NSE/FAOP/70616, 3 Oct 2025" in found.source


def test_the_index_profiles_are_the_ones_keyed_on_expiry():
    """TICKET-1286 keyed the other five index profiles by expiry too."""
    assert NIFTY.lot_rule == reg.BY_EXPIRY
    assert sorted(p.key for p in ALL.values() if p.lot_rule is not None) == [
        ("BSE", "BANKEX"),
        ("BSE", "SENSEX"),
        ("NSE", "BANKNIFTY"),
        ("NSE", "FINNIFTY"),
        ("NSE", "MIDCPNIFTY"),
        ("NSE", "NIFTY"),
    ]


# ---------- the generic shape: any instrument whose specification changes ----------

HEAD = """exchange: NSE
symbol: WIDGETIDX
version: "1"
contract_multiplier: "20"
tick_size: "0.05"
currency_per_point: "20"
currency: INR
timezone: Asia/Kolkata
session_start: "09:15"
session_end: "15:30"
expiry_rule: from_instrument_name
lot_rule: by_expiry
lot_sizes:
"""
OLD = (
    '  - {units: "10", from: "2024-01-01", until: "2024-12-31", expiries_from: "2024-01-01", '
    'expiries_until: "2024-12-31", source: "NSE/FAOP/10001, 1 Jan 2024"%s}\n'
)
NEW = (
    '  - {units: "20", from: "2024-06-01", expiries_from: "2025-01-01", '
    'source: "NSE/FAOP/10002, 1 Jun 2024"%s}\n'
)


def _widget(tmp_path: Path, *rows: str) -> Path:
    path = tmp_path / "NSE_WIDGETIDX.yaml"
    path.write_text(HEAD + "".join(rows))
    return path


def test_a_profile_states_its_series_and_gets_values_with_sources(tmp_path):
    widget = reg.load_one(_widget(tmp_path, OLD % "", NEW % ""))
    found = widget.lot_for_contract(date(2024, 9, 26), date(2024, 8, 1))
    assert isinstance(found, reg.LotFound)
    assert (found.units, found.source) == (Decimal(10), "NSE/FAOP/10001, 1 Jan 2024")
    after = widget.lot_for_contract(date(2025, 2, 27), date(2024, 8, 1))
    assert isinstance(after, reg.LotFound) and after.units == Decimal(20)
    early = widget.lot_for_contract(date(2023, 12, 28), date(2023, 12, 1))
    assert isinstance(early, reg.LotMiss) and early.reason == reg.MISS_BEFORE_EARLIEST


def test_an_entry_with_no_source_is_refused(tmp_path):
    bare = OLD.replace(', source: "NSE/FAOP/10001, 1 Jan 2024"', "")
    with pytest.raises(reg.InvalidProfile):
        reg.load_one(_widget(tmp_path, bare % "", NEW % ""))


def test_an_entry_with_no_expiry_start_is_refused(tmp_path):
    """Without it the entry would quietly cover every earlier expiry: the nearest-value mistake."""
    open_below = NEW.replace('expiries_from: "2025-01-01", ', "")
    with pytest.raises(reg.InvalidProfile):
        reg.load_one(_widget(tmp_path, OLD % "", open_below % ""))


def test_two_entries_covering_one_expiry_must_each_name_a_cycle(tmp_path):
    overlap = NEW.replace('"2025-01-01"', '"2024-11-01"')
    with pytest.raises(reg.InvalidProfile):
        reg.load_one(_widget(tmp_path, OLD % "", overlap % ""))
    with pytest.raises(reg.InvalidProfile):  # the same cycle on both is no answer either
        reg.load_one(_widget(tmp_path, OLD % ', cycle: "monthly"', overlap % ', cycle: "monthly"'))


def test_an_overlap_with_a_cycle_on_each_reads_the_cycle_and_misses_without_it(tmp_path):
    overlap = NEW.replace('"2025-01-01"', '"2024-11-01"')
    widget = reg.load_one(
        _widget(tmp_path, OLD % ', cycle: "monthly"', overlap % ', cycle: "weekly"')
    )
    inside = date(2024, 11, 28)
    assert widget.lot_for_contract(inside, None, "monthly").units == Decimal(10)
    assert widget.lot_for_contract(inside, None, "weekly").units == Decimal(20)
    assert widget.lot_for_contract(inside, None).reason == reg.MISS_CYCLE_UNREADABLE


def test_a_cycle_that_is_neither_weekly_nor_monthly_is_refused(tmp_path):
    with pytest.raises(reg.InvalidProfile):
        reg.load_one(_widget(tmp_path, OLD % ', cycle: "daily"', NEW % ""))


# ---------- through the loader and a real upload: a gap is sized in units ----------


def _tradebook(rows: list[tuple[str, str, str]]) -> bytes:
    """(time, expiry as the export names it, quantity): one NIFTY round trip each, 7 Jan 2025."""
    lines = []
    for time, expiry, quantity in rows:
        for side, clock in (("BUY", time), ("SELL", time.replace(":00:", ":30:", 1))):
            lines.append(
                f"2025-01-07,{clock},NIFTY {expiry} 20000 CALL,{side},INTRADAY,NSE,Derivative,"
                f"{quantity},10.00,{10 * int(quantity)}.00,Traded"
            )
    return ("\n".join([",".join(dhan_tradebook.HEADER), *lines]) + "\n").encode()


def _load(client, engine, content: bytes):
    assert upload(client, content=content).status_code == 303
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader)).one()
        return loader.load_for(sess, trader)


def test_a_contract_outside_the_window_reads_through_a_real_upload(client, engine):
    trips, _ = _load(client, engine, _tradebook([("10:00:00", "6 FEB", "75")]))
    assert [t.lots for t in trips] == [1]


def test_a_january_2025_weekly_reads_through_a_real_upload_with_no_cycle_named(client, engine):
    """The file that stopped on staging, 13 Dec 2026: a Dhan row names "23 JAN" and no cycle."""
    trips, _ = _load(client, engine, _tradebook([("10:00:00", "23 JAN", "75")]))
    assert [t.lots for t in trips] == [1]
    assert "Your record is not ready yet" not in client.get("/mirror").text


def test_the_january_2025_monthly_reads_through_a_real_upload_at_its_own_lot(client, engine):
    """30 Jan 2025 is the monthly, 25 a lot: 75 units is three lots, not one."""
    trips, _ = _load(client, engine, _tradebook([("10:00:00", "30 JAN", "75")]))
    assert [t.lots for t in trips] == [3]


def test_a_dhan_contract_no_entry_covers_is_sized_in_units_not_refused(client, engine):
    """31 Jan 2025 is a day no NIFTY contract expires, so no entry states a lot for it. Since
    TICKET-1286 such a trade is sized in units (75 units), never the not-ready page."""
    landed = upload(client, content=_tradebook([("10:00:00", "31 JAN", "75")]))
    assert landed.status_code == 303
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader)).one()
        trips, _ = loader.load_for(sess, trader)
    assert [(t.lots, t.units, t.lot_read) for t in trips] == [(0, 75, "units")]
    assert "Your record is not ready yet" not in client.get("/mirror").text


def test_the_page_for_a_units_trade_carries_no_circular_and_no_series(client, engine):
    """What must never appear on a trader's page: the profile's sources or its other lot sizes."""
    upload(client, content=_tradebook([("10:00:00", "31 JAN", "75")]))
    page = client.get("/mirror").text
    assert "Your record is not ready yet" not in page
    for leak in ("FAOP", "circular", "Oct 2025", "Nov 2024"):
        assert leak not in page, leak


# ---------- far-month contracts: the existing quarterlies and half-yearlies, by trade date ----------

NOT_NAMED = date(2025, 6, 26)  # a June 2025 expiry: no circular names it
NOT_NAMED_2026 = date(2026, 6, 30)  # a June 2026 expiry: no circular names it
QUARTERLY_OR_MONTHLY = "quarterly_or_monthly_unreadable"


def test_far_month_before_any_new_lot_contract_existed_is_the_old_lot():
    for traded in (date(2024, 10, 15), date(2024, 11, 20)):
        assert lot(NOT_NAMED, traded) == Decimal(25), traded
    for traded in (date(2025, 10, 1), date(2025, 10, 28)):
        assert lot(NOT_NAMED_2026, traded) == Decimal(75), traded
    assert lots(150, NOT_NAMED, date(2024, 10, 15)) == 6


def test_far_month_after_its_switch_date_is_the_new_lot_whatever_its_cycle():
    for cycle in (None, "monthly", "quarterly", "half_yearly"):
        assert lot(NOT_NAMED, date(2024, 12, 27), cycle) == Decimal(75), cycle
        assert lot(NOT_NAMED_2026, date(2025, 12, 31), cycle) == Decimal(65), cycle
    assert lots(150, NOT_NAMED, date(2024, 12, 27)) == 2


def test_far_month_between_the_first_new_contract_and_the_switch_date_reads_its_cycle():
    for traded in (date(2024, 11, 21), date(2024, 12, 10), date(2024, 12, 26)):
        assert lot(NOT_NAMED, traded, "quarterly") == Decimal(25), traded
        assert lot(NOT_NAMED, traded, "half_yearly") == Decimal(25), traded
        assert lot(NOT_NAMED, traded, "monthly") == Decimal(75), traded
    for traded in (date(2025, 10, 29), date(2025, 12, 10), date(2025, 12, 30)):
        assert lot(NOT_NAMED_2026, traded, "quarterly") == Decimal(75), traded
        assert lot(NOT_NAMED_2026, traded, "monthly") == Decimal(65), traded
    assert lots(150, NOT_NAMED, date(2024, 12, 10), cycle="quarterly") == 6
    assert lots(150, NOT_NAMED, date(2024, 12, 10), cycle="monthly") == 2


def test_far_month_in_that_stretch_with_no_readable_cycle_is_a_named_miss_not_a_value():
    """A Dhan row names no cycle, and 25 or 75 are both live for this contract on this day."""
    for traded in (date(2024, 11, 21), date(2024, 12, 10), date(2024, 12, 26)):
        found = lot(NOT_NAMED, traded)
        assert isinstance(found, reg.LotMiss), traded
        assert found.reason == QUARTERLY_OR_MONTHLY, traded
    found = lot(NOT_NAMED_2026, date(2025, 12, 10))
    assert isinstance(found, reg.LotMiss)
    assert found.reason == QUARTERLY_OR_MONTHLY
    with pytest.raises(loader.LotSizeNotReady):
        lots(150, NOT_NAMED, date(2024, 12, 10))


def test_the_far_month_rule_leaves_contracts_inside_the_old_range_alone():
    """Weeklies and monthlies up to 30 Jan 2025 are decided by the table, as before."""
    assert lot(date(2024, 12, 26), date(2024, 12, 10)) == Decimal(25)
    assert lot(date(2025, 1, 23), date(2024, 12, 10), cycle="weekly") == Decimal(75)
    assert lot(date(2025, 12, 23), date(2025, 12, 10)) == Decimal(75)


def test_the_named_quarterly_needs_no_cycle():
    """64625 names 27 Mar 2025 as an existing quarterly, so its cycle is known."""
    assert lot(date(2025, 3, 27), date(2024, 12, 10)) == Decimal(25)
    assert lot(date(2026, 3, 31), date(2025, 12, 10)) == Decimal(75)


SWITCHED = (
    "lot_switches:\n"
    '  - {through: "2024-09-30", before: "10", after: "20", '
    'new_contracts_from: "2024-06-01", quarterly_from: "2025-03-27", '
    'source: "NSE/FAOP/10003, 1 Jun 2024"%s}\n'
)


def _widget_with(tmp_path: Path, switch: str) -> Path:
    path = tmp_path / "NSE_WIDGETIDX.yaml"
    path.write_text(HEAD + (OLD % "") + (NEW % "") + switch)
    return path


def test_the_far_month_rule_is_part_of_the_generic_shape(tmp_path):
    widget = reg.load_one(_widget_with(tmp_path, SWITCHED % ""))
    far = date(2025, 6, 26)  # after the named quarterly (27 Mar 2025), so its cycle is not known

    def read(traded, cycle=None):
        found = widget.lot_for_contract(far, traded, cycle)
        return found.units if isinstance(found, reg.LotFound) else found

    assert read(date(2024, 5, 1)) == Decimal(10)
    assert read(date(2024, 7, 1), "quarterly") == Decimal(10)
    assert read(date(2024, 7, 1), "monthly") == Decimal(20)
    unreadable = read(date(2024, 7, 1))
    assert isinstance(unreadable, reg.LotMiss)
    assert unreadable.reason == QUARTERLY_OR_MONTHLY
    assert read(date(2024, 10, 1)) == Decimal(20)


def test_a_far_month_rule_with_no_source_is_refused(tmp_path):
    bare = (SWITCHED % "").replace(', source: "NSE/FAOP/10003, 1 Jun 2024"', "")
    with pytest.raises(reg.InvalidProfile):
        reg.load_one(_widget_with(tmp_path, bare))


def test_a_far_month_rule_naming_a_size_the_series_lacks_is_refused(tmp_path):
    odd = (SWITCHED % "").replace('before: "10"', 'before: "15"')
    with pytest.raises(reg.InvalidProfile):
        reg.load_one(_widget_with(tmp_path, odd))
