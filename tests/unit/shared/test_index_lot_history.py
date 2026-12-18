"""Index option lot history from 2018, from the exchanges' own circulars [TICKET-1286, gates 1, 2].

Gate 1: NIFTY, BANKNIFTY, FINNIFTY, MIDCPNIFTY (NSE) and SENSEX, BANKEX (BSE) carry every lot in
force from 1 Jan 2018, or the contract's launch, to today, each entry naming its circular (number
and date), keyed by expiry, no two entries covering one expiry. An era no circular in hand states
is left out and listed in LEFT_OUT below; a contract in it is sized in units (gate 3).

Gate 2: one trade per index per era, each expected lot typed from the circular, not read back
from the profile:

  NIFTY       75  NSE/FAOP/30449 (2015), unchanged by 35977/39012/44039, to the 22 Jul 2021 weekly
              50  NSE/FAOP/47854 (Jul 2021 monthly on) to the 25 Apr 2024 expiry
              25  NSE/FAOP/61415, 75 NSE/FAOP/64625, 65 NSE/FAOP/70616
  BANKNIFTY   40  NSE/FAOP/35977 (in force 2017), revised after the Oct 2018 expiry by 39012
              20  NSE/FAOP/39012, to the June 2020 monthly (44039)
              25  NSE/FAOP/44039 (July 2020 monthly on) to the July 2023 weeklies (56233)
              15  NSE/FAOP/56233 (July 2023 monthly on) to the 29 Jan 2025 monthly (64625)
              30  NSE/FAOP/64625 (first monthly 26 Feb 2025) to 26 Jun 2025 (67372)
              35  NSE/FAOP/67372 (first monthly 31 Jul 2025) to 30 Dec 2025 (70616)
              30  NSE/FAOP/70616 (first monthly 27 Jan 2026)
  FINNIFTY    40  NSE/FAOP/46603 (launch 11 Jan 2021); 25 61415; 65 64625; 60 70616
  MIDCPNIFTY  75  NSE/FAOP/50968 (launch 24 Jan 2022); 50 61415; 120 64625; 140 67372; 120 70616
  SENSEX      10  BSE notice 20230327-65 (from 15 May 2023); 20 BSE 20241021-13; 25 BSE 20260930-58
  BANKEX      15  BSE notice 20230327-65; 30 BSE 20241021-13

Each trade is three lots of its contract, so the quantity is 3 x the lot and the answer is 3.
"""

from __future__ import annotations

import re
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import pytest

from services.production.ctr.profiles import registry as reg
from services.production.mirror import loader

ALL = reg.load_all(loader.PROFILE_DIR)
SIX = [
    ("NSE", "NIFTY"),
    ("NSE", "BANKNIFTY"),
    ("NSE", "FINNIFTY"),
    ("NSE", "MIDCPNIFTY"),
    ("BSE", "SENSEX"),
    ("BSE", "BANKEX"),
]
# 1 Jan 2018, or the launch: FINNIFTY options from 11 Jan 2021 (NSE/FAOP/46603), MIDCPNIFTY from
# 24 Jan 2022 (NSE/FAOP/50968).
START = {
    "NIFTY": date(2018, 1, 1),
    "BANKNIFTY": date(2018, 1, 1),
    "FINNIFTY": date(2021, 1, 11),
    "MIDCPNIFTY": date(2022, 1, 24),
    "SENSEX": date(2018, 1, 1),
    "BANKEX": date(2018, 1, 1),
}
TODAY = date(2026, 12, 18)
# Expiries no circular in hand states, inclusive. Each is named in the PR.
LEFT_OUT = {
    # BANKNIFTY's July 2020 weeklies: 44039 names the monthlies only.
    "BANKNIFTY": [(date(2020, 6, 26), date(2020, 7, 29))],
    # BSE: no notice setting a lot before 15 May 2023 was found; and SENSEX's January 2025
    # weeklies, whose days a BSE notice not read here moved.
    "SENSEX": [(date(2018, 1, 1), date(2023, 5, 12)), (date(2025, 1, 4), date(2025, 1, 28))],
    "BANKEX": [(date(2018, 1, 1), date(2023, 5, 12))],
    # NIFTY's table, unchanged here, leaves out days on which no NIFTY contract expires, between
    # the circulars' own boundary expiries (see NSE_NIFTY.yaml): not eras, so nothing is lost.
    "NIFTY": [
        (date(2024, 4, 26), date(2024, 5, 1)),
        (date(2024, 12, 27), date(2025, 1, 1)),
        (date(2025, 1, 24), date(2025, 1, 29)),
        (date(2025, 1, 31), date(2025, 2, 5)),
        (date(2025, 12, 31), date(2026, 1, 5)),
    ],
}
NSE_CITE = re.compile(r"NSE/FAOP/\d+, \d{1,2} [A-Z][a-z]{2} \d{4}")
BSE_CITE = re.compile(r"BSE notice \d{8}-\d+, \d{1,2} [A-Z][a-z]{2} \d{4}")


def _days(first: date, last: date):
    day = first
    while day <= last:
        yield day
        day += timedelta(days=1)


def _left_out(symbol: str, day: date) -> bool:
    return any(a <= day <= b for a, b in LEFT_OUT.get(symbol, []))


# ---------- gate 1: the tables ----------


@pytest.mark.parametrize("key", SIX, ids=[s for _, s in SIX])
def test_the_profile_is_keyed_by_expiry_and_every_entry_names_its_circular(key):
    profile = ALL[key]
    assert profile.lot_rule == reg.BY_EXPIRY
    cite = NSE_CITE if key[0] == "NSE" else BSE_CITE
    for entry in profile.lot_sizes:
        assert entry.source and cite.search(entry.source), (key, entry.units, entry.source)
    for switch in profile.lot_switches:
        assert cite.search(switch.source), (key, switch.source)


@pytest.mark.parametrize("key", SIX, ids=[s for _, s in SIX])
def test_no_two_entries_cover_one_expiry(key):
    profile = ALL[key]
    for day in _days(date(2018, 1, 1), date(2027, 12, 31)):
        covering = [e.units for e in profile.lot_sizes if not e.rules_out(day)]
        assert len(covering) <= 1, (key, day, covering)


@pytest.mark.parametrize("key", SIX, ids=[s for _, s in SIX])
def test_every_expiry_from_the_start_to_today_is_stated_or_listed_as_left_out(key):
    profile, symbol = ALL[key], key[1]
    for day in _days(START[symbol], TODAY):
        stated = any(not e.rules_out(day) for e in profile.lot_sizes)
        assert stated != _left_out(symbol, day), (key, day, "stated" if stated else "a gap")


def test_the_earlier_broker_measured_windows_are_gone():
    """The BANKNIFTY and SENSEX tables were trade-date windows from 2000, measured on a broker's
    symbol master, not read from a circular."""
    for key in (("NSE", "BANKNIFTY"), ("BSE", "SENSEX")):
        assert all(e.from_day >= date(2018, 1, 1) for e in ALL[key].lot_sizes), key


# ---------- gate 2: one trade per index per era, three lots each ----------

ERAS = [
    # (symbol, expiry, traded, lot from the circular)
    ("NIFTY", date(2018, 6, 28), date(2018, 6, 20), 75),
    ("NIFTY", date(2021, 7, 22), date(2021, 7, 15), 75),
    ("NIFTY", date(2022, 3, 31), date(2022, 3, 1), 50),
    ("NIFTY", date(2024, 6, 6), date(2024, 6, 3), 25),
    ("NIFTY", date(2025, 3, 27), date(2025, 3, 3), 75),
    ("NIFTY", date(2026, 2, 24), date(2026, 2, 2), 65),
    ("BANKNIFTY", date(2018, 3, 28), date(2018, 3, 20), 40),
    ("BANKNIFTY", date(2019, 5, 30), date(2019, 5, 20), 20),
    ("BANKNIFTY", date(2021, 9, 30), date(2021, 9, 1), 25),
    ("BANKNIFTY", date(2023, 7, 20), date(2023, 7, 17), 25),
    ("BANKNIFTY", date(2024, 3, 27), date(2024, 3, 4), 15),
    ("BANKNIFTY", date(2025, 3, 26), date(2025, 3, 3), 30),
    ("BANKNIFTY", date(2025, 9, 30), date(2025, 9, 1), 35),
    ("BANKNIFTY", date(2026, 2, 24), date(2026, 2, 2), 30),
    ("FINNIFTY", date(2022, 5, 31), date(2022, 5, 2), 40),
    ("FINNIFTY", date(2024, 10, 29), date(2024, 10, 1), 25),
    ("FINNIFTY", date(2025, 5, 27), date(2025, 5, 2), 65),
    ("FINNIFTY", date(2026, 3, 30), date(2026, 3, 2), 60),
    ("MIDCPNIFTY", date(2023, 6, 26), date(2023, 6, 1), 75),
    ("MIDCPNIFTY", date(2024, 9, 30), date(2024, 9, 2), 50),
    ("MIDCPNIFTY", date(2025, 3, 27), date(2025, 3, 3), 120),
    ("MIDCPNIFTY", date(2025, 9, 30), date(2025, 9, 1), 140),
    ("MIDCPNIFTY", date(2026, 2, 24), date(2026, 2, 2), 120),
    ("SENSEX", date(2024, 6, 7), date(2024, 6, 3), 10),
    ("SENSEX", date(2025, 6, 24), date(2025, 6, 2), 20),
    ("SENSEX", date(2027, 1, 28), date(2026, 11, 2), 25),
    ("BANKEX", date(2024, 3, 25), date(2024, 3, 4), 15),
    ("BANKEX", date(2025, 4, 29), date(2025, 4, 2), 30),
]
EXCHANGE = dict((s, e) for e, s in SIX)


@pytest.mark.parametrize(("symbol", "expiry", "traded", "lot"), ERAS)
def test_a_trade_reads_its_lots_from_its_eras_circular(symbol, expiry, traded, lot):
    profile = ALL[(EXCHANGE[symbol], symbol)]
    found = profile.lot_for_contract(expiry, traded)
    assert isinstance(found, reg.LotFound), found
    assert found.units == Decimal(lot)
    # 3 x lot units is 3 lots.
    assert loader.lots_for(3 * lot, profile, "units", on=traded, expiry=expiry) == 3


def test_a_2018_nifty_trade_is_75_and_a_2019_banknifty_trade_is_20():
    """The ticket's two examples, by hand: 150 / 75 = 2 lots; 60 / 20 = 3 lots."""
    nifty, banknifty = ALL[("NSE", "NIFTY")], ALL[("NSE", "BANKNIFTY")]
    assert loader.lots_for(150, nifty, "units", on=date(2018, 8, 1), expiry=date(2018, 8, 30)) == 2
    assert (
        loader.lots_for(60, banknifty, "units", on=date(2019, 2, 4), expiry=date(2019, 2, 28)) == 3
    )


# ---------- far-month contracts that changed lot on a trade date ----------


def test_banknifty_open_contracts_moved_40_to_20_after_the_october_2018_expiry():
    """39012: every contract open after the October 2018 expiry carries 20; up to it, 40."""
    banknifty = ALL[("NSE", "BANKNIFTY")]
    november = date(2018, 11, 29)
    assert banknifty.lot_for_contract(november, date(2018, 10, 1)) == reg.LotFound(
        Decimal(40), banknifty.lot_switches[0].source
    )
    assert banknifty.lot_for_contract(november, date(2018, 10, 26)).units == Decimal(20)


def test_banknifty_quarterlies_moved_30_to_35_on_25_apr_2025():
    """67372: every quarterly available from trade date 25 Apr 2025 carries 35. Before it, a
    September 2025 quarterly carried 30 back to the day after 64625's quarterly switch."""
    banknifty = ALL[("NSE", "BANKNIFTY")]
    september = date(2025, 9, 30)
    assert banknifty.lot_for_contract(september, date(2025, 2, 3)).units == Decimal(30)
    assert banknifty.lot_for_contract(september, date(2025, 4, 25)).units == Decimal(35)
    # Before 64625's switch it was 15 as an old quarterly, or 30 as a new one: not stated.
    assert isinstance(banknifty.lot_for_contract(september, date(2024, 12, 1)), reg.LotMiss)


def test_sensex_long_dated_contracts_kept_10_until_27_dec_2024():
    """BSE 20241021-13: long-dated (March 2025 on) keep 10 until 27 Dec 2024 EOD, then 20."""
    sensex = ALL[("BSE", "SENSEX")]
    june = date(2025, 6, 24)
    assert sensex.lot_for_contract(june, date(2024, 10, 1)).units == Decimal(10)
    assert sensex.lot_for_contract(june, date(2024, 12, 30)).units == Decimal(20)


# ---------- before every entry and in a left-out window: a named miss, so units ----------


@pytest.mark.parametrize(
    ("symbol", "expiry", "traded"),
    [
        ("NIFTY", date(2017, 12, 28), date(2017, 12, 1)),
        ("BANKNIFTY", date(2017, 12, 28), date(2017, 12, 1)),
        ("BANKNIFTY", date(2020, 7, 9), date(2020, 7, 6)),
        ("FINNIFTY", date(2020, 12, 29), date(2020, 12, 1)),
        ("SENSEX", date(2019, 6, 27), date(2019, 6, 3)),
        ("SENSEX", date(2025, 1, 14), date(2025, 1, 6)),
        ("BANKEX", date(2022, 6, 27), date(2022, 6, 1)),
    ],
)
def test_an_expiry_no_circular_states_is_a_named_miss(symbol, expiry, traded):
    profile = ALL[(EXCHANGE[symbol], symbol)]
    assert isinstance(profile.lot_for_contract(expiry, traded), reg.LotMiss)
    with pytest.raises(loader.LotSizeNotReady):
        loader.lots_for(100, profile, "units", on=traded, expiry=expiry)


def test_a_trading_day_with_two_lots_alive_stays_a_miss_and_one_alive_names_it():
    """No expiry readable: 2019 has only BANKNIFTY's 20 alive; 15 Dec 2024 has 15 and 30."""
    banknifty = ALL[("NSE", "BANKNIFTY")]
    assert banknifty.lot_for_trading_day(date(2019, 5, 20)).units == Decimal(20)
    assert isinstance(banknifty.lot_for_trading_day(date(2024, 12, 15)), reg.LotMiss)
    nifty = ALL[("NSE", "NIFTY")]
    assert nifty.lot_for_trading_day(date(2019, 5, 20)).units == Decimal(75)
    # 47854's 50-lot contracts listed from 30 Apr 2021, so 75 and 50 are alive until 22 Jul 2021.
    assert isinstance(nifty.lot_for_trading_day(date(2021, 6, 1)), reg.LotMiss)


# ---------- gate 4: no answer NIFTY's table already gave moves ----------

BEFORE = Path(__file__).resolve().parents[2] / "fixtures" / "profiles_before_lot_history"


def test_every_nifty_lot_the_table_already_named_is_unchanged():
    """The NIFTY table as it stood before this ticket (a frozen copy) against today's: on a grid
    of expiries from 2018 to 2027, trade dates up to five years before each, and every cycle a row
    may name, each lot the old table named is named the same. Only misses became lots."""
    old = reg.load_one(BEFORE / "NSE_NIFTY.yaml")
    new = ALL[("NSE", "NIFTY")]
    named = 0
    expiry = date(2018, 1, 1)
    while expiry <= date(2027, 12, 31):
        for back in range(0, 1830, 29):
            traded = expiry - timedelta(days=back)
            for cycle in (None, "weekly", "monthly", "quarterly"):
                before = old.lot_for_contract(expiry, traded, cycle)
                if isinstance(before, reg.LotFound):
                    named += 1
                    after = new.lot_for_contract(expiry, traded, cycle)
                    assert isinstance(after, reg.LotFound), (expiry, traded, cycle, after)
                    assert after.units == before.units, (expiry, traded, cycle)
        expiry += timedelta(days=3)
    assert named > 10_000
    for day in _days(date(2018, 1, 1), TODAY):
        before = old.lot_for_trading_day(day)
        if isinstance(before, reg.LotFound):
            assert new.lot_for_trading_day(day) == before, day
