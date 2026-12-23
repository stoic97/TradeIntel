"""A NIFTY trip whose expiry cannot be read takes its lot from the trading day when exactly one
lot can be alive that day, and says so [TICKET-1187].

Follow-up to the by-expiry lot series. The expected answers below are worked from NSE's own
circulars and files, not read back from the profile:

  NSE/FAOP/47854  every contract expiring 29 Jul 2021 or later is 50. The 23 Jul 2021 F&O
                  bhavcopy (fo23JUL2021bhav.csv.zip) lists NIFTY's earliest expiry as 29-Jul-2021;
                  the 22 Jul 2021 one still lists 22-Jul-2021. So 23 Jul 2021 is the first day
                  on which only 50 is alive, and 30 Apr to 22 Jul 2021 stays a named miss.
  NSE/FAOP/61415  25 for every contract from trade date 26 Apr 2024, listed earlier at 50 or not,
                  so 25 Apr 2024 is the last 50 day.
  NSE/FAOP/64625 (+ corrigendum 64672) and 64990  75 contracts listed from 21 Nov 2024; the last
                  25 contract is the 30 Jan 2025 monthly. 21 Nov 2024 to 30 Jan 2025 has 25 and
                  75 alive, so it is a miss; 31 Jan 2025 is the first 75-only day.
  NSE/FAOP/70616  65 contracts listed from 29 Oct 2025 (the UDiFF bhavcopy of 29 Oct 2025 shows
                  NIFTY NewBrdLotQty 65 on its first rows, the 28 Oct file only 75); the last 75
                  contract expires 30 Dec 2025. 29 Oct to 30 Dec 2025 has 75 and 65 alive, so it
                  is a miss; 31 Dec 2025 is the first 65-only day.

Founder's ruling on the ticket: "A miss is better than a wrong lot", and a revised lot is alive
from the day its first contract was listed, not from its effective date.

Hand arithmetic for the quantities used: 100 = 2 x 50, 50 = 2 x 25, 150 = 2 x 75, 130 = 2 x 65.
"""

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import select

from services.production.ctr.adapters import dhan_tradebook
from services.production.ctr.profiles import registry as reg
from services.production.db import models as m
from services.production.db.session import make_session
from services.production.mirror import loader
from tests.helpers.trade_rows import text
from tests.helpers.upload import DUPES, upload, upload_client, upload_engine

ALL = reg.load_all(loader.PROFILE_DIR)
NIFTY = ALL[("NSE", "NIFTY")]

SENTENCE = "Lot size taken from the trading day, not read from the contract."
TWO_LOTS = "two_lots_alive_on_day"
NONE_ALIVE = "no_lot_alive_on_day"


@pytest.fixture()
def client(engine):
    return upload_client(engine)


@pytest.fixture()
def engine():
    return upload_engine()


def deduced(day: date, profile=NIFTY):
    """The profile's answer for a day: the lot as a number, or the miss itself."""
    ask = getattr(profile, "lot_for_trading_day", None)
    assert ask is not None, "the profile has no way to read a lot from the trading day"
    found = ask(day)
    return found.units if isinstance(found, reg.LotFound) else found


def _expect(day: date, want):
    got = deduced(day)
    if isinstance(want, str):
        assert isinstance(got, reg.LotMiss), f"{day}: expected a miss, got {got}"
        assert got.reason == want
    else:
        assert got == Decimal(want), f"{day}: expected {want}, got {got}"


# ---------- gate 2: the boundary days on both sides of every switch ----------


@pytest.mark.parametrize(
    ("day", "want"),
    [
        # the 22 Jul bhavcopy still lists a 22 Jul expiry; since TICKET-1286 states the 75 era,
        # that day has 75 and 50 alive, a miss either way
        (date(2021, 7, 22), TWO_LOTS),
        (date(2021, 7, 23), 50),  # the first 50-only day
    ],
)
def test_either_side_of_the_first_50_only_day(day, want):
    _expect(day, want)


@pytest.mark.parametrize(
    ("day", "want"),
    [
        (date(2024, 4, 25), 50),  # the last 50 day (the April 2024 monthly expires on it)
        (date(2024, 4, 26), 25),  # 25 for every contract from this trade date
    ],
)
def test_either_side_of_the_50_to_25_switch(day, want):
    _expect(day, want)


@pytest.mark.parametrize(
    ("day", "want"),
    [
        (date(2024, 11, 20), 25),
        (date(2024, 11, 21), TWO_LOTS),  # the first day a 75 contract is listed, 25 still alive
    ],
)
def test_either_side_of_the_day_75_is_first_listed(day, want):
    _expect(day, want)


@pytest.mark.parametrize(
    ("day", "want"),
    [
        (date(2025, 1, 30), TWO_LOTS),  # the last 25 contract expires
        (date(2025, 1, 31), 75),
    ],
)
def test_either_side_of_the_last_25_contract(day, want):
    _expect(day, want)


@pytest.mark.parametrize(
    ("day", "want"),
    [
        (date(2025, 10, 28), 75),  # 28 Oct 2025 bhavcopy: every NIFTY contract is 75
        (date(2025, 10, 29), TWO_LOTS),  # 29 Oct 2025 bhavcopy: 65 listed, 75 still alive
    ],
)
def test_either_side_of_the_day_65_is_first_listed(day, want):
    _expect(day, want)


@pytest.mark.parametrize(
    ("day", "want"),
    [
        (date(2025, 12, 30), TWO_LOTS),  # the last 75 contract expires
        (date(2025, 12, 31), 65),
    ],
)
def test_either_side_of_the_last_75_contract(day, want):
    _expect(day, want)


# ---------- gate 2: the three named cases ----------


def test_2_jan_2024_is_50():
    _expect(date(2024, 1, 2), 50)


def test_2_mar_2026_is_65():
    _expect(date(2026, 3, 2), 65)


def test_10_dec_2025_is_a_miss_because_75_and_65_are_both_alive():
    _expect(date(2025, 12, 10), TWO_LOTS)


def test_the_days_before_the_first_50_only_day_stay_a_named_miss():
    """TICKET-1286 states the 75 era, and 47854's 50-lot contracts list from 30 Apr 2021, so
    these days have two lots alive: still a miss. Before 30 Apr 2021 only 75 is alive."""
    for day in (date(2021, 4, 30), date(2021, 6, 26), date(2021, 7, 1), date(2021, 7, 22)):
        _expect(day, TWO_LOTS)
    _expect(date(2021, 4, 29), 75)
    _expect(date(2017, 12, 29), NONE_ALIVE)  # nothing before 1 Jan 2018 is stated


# ---------- gate 1 through the loader: expiry unreadable, one lot alive ----------


def test_an_unreadable_expiry_takes_the_lot_the_only_live_entry_names():
    assert loader.lots_for(100, NIFTY, "units", on=date(2024, 1, 2), expiry=None) == 2
    assert loader.lots_for(50, NIFTY, "units", on=date(2024, 6, 3), expiry=None) == 2
    assert loader.lots_for(150, NIFTY, "units", on=date(2025, 6, 2), expiry=None) == 2
    assert loader.lots_for(130, NIFTY, "units", on=date(2026, 3, 2), expiry=None) == 2


@pytest.mark.parametrize(
    "day", [date(2024, 11, 21), date(2025, 1, 30), date(2025, 12, 10), date(2021, 7, 22)]
)
def test_an_unreadable_expiry_in_a_switch_window_stays_the_named_miss_it_is_today(day):
    with pytest.raises(loader.LotSizeNotReady) as raised:
        loader.lots_for(150, NIFTY, "units", on=day, expiry=None)
    assert raised.value.miss.reason == "expiry_unreadable"
    assert raised.value.instrument == "NIFTY"


def test_a_nifty_future_is_read_the_same_way():
    """A future resolves to the NIFTY profile; with no expiry it takes the day's one lot."""
    future = reg.lookup(ALL, "NSE", "NIFTY", "FUT")
    assert future is NIFTY
    assert loader.lots_for(100, future, "units", on=date(2024, 1, 2), expiry=None) == 2


def test_a_quantity_the_deduced_lot_does_not_divide_is_still_not_a_whole_number_of_lots():
    with pytest.raises(loader.MisdeclaredQuantityUnit) as raised:
        loader.lots_for(75, NIFTY, "units", on=date(2024, 1, 2), expiry=None)
    assert not isinstance(raised.value, loader.LotSizeNotReady)


# ---------- gate 4: a readable expiry answers exactly as before ----------


def test_a_readable_expiry_gives_the_same_lot_as_it_did():
    assert loader.lots_for(75, NIFTY, "units", on=date(2025, 6, 1), expiry=date(2025, 6, 26)) == 1
    assert (
        loader.lots_for(150, NIFTY, "units", on=date(2025, 12, 10), expiry=date(2025, 12, 23)) == 2
    )
    assert loader.lots_for(130, NIFTY, "units", on=date(2025, 12, 10), expiry=date(2026, 1, 6)) == 2


def test_the_registry_still_calls_an_unreadable_expiry_a_miss_and_a_window_day_with_one_lot_stays_read_by_contract():
    miss = NIFTY.lot_for_contract(None, date(2024, 1, 2))
    assert isinstance(miss, reg.LotMiss) and miss.reason == reg.MISS_EXPIRY_UNREADABLE
    # In the window 21 Nov 2024 to 30 Jan 2025 a read expiry still names its own lot.
    assert NIFTY.lot_for_contract(date(2025, 1, 23), date(2025, 1, 7)).units == Decimal(75)
    assert NIFTY.lot_for_contract(date(2025, 1, 30), date(2025, 1, 7)).units == Decimal(25)


def test_the_far_contract_of_10_apr_2024_reads_50_as_the_deduced_path_does():
    """Was pinned as a miss for TICKET-1189 to change: 61415 says every contract was 50 until
    25 Apr 2024, so the read path now agrees with the deduced path on a quarterly traded 10 Apr 2024."""
    found = NIFTY.lot_for_contract(date(2026, 3, 31), date(2024, 4, 10))
    assert isinstance(found, reg.LotFound) and found.units == Decimal(50)
    assert NIFTY.lot_for_trading_day(date(2024, 4, 10)).units == Decimal(50)


# ---------- gate 3: a deduced lot says where it came from ----------


def test_the_listing_days_carry_the_nse_file_they_came_from():
    by_units = {}
    for entry in NIFTY.lot_sizes:
        by_units.setdefault(entry.units, []).append(entry)
    fifty = by_units[Decimal(50)][0]
    sixty_five = by_units[Decimal(65)][0]
    # TICKET-1286: with a 75 entry, the 50 lot is alive from its first listing (47854, in effect
    # 30 Apr 2021); the bhavcopies now date the 75 entry's last day.
    assert getattr(fifty, "listed_from", None) == date(2021, 4, 30)
    assert "NSE/FAOP/47854" in (getattr(fifty, "listed_source", None) or "")
    seventy_five = by_units[Decimal(75)][0]
    assert seventy_five.until_day == date(2021, 7, 22)
    assert getattr(sixty_five, "listed_from", None) == date(2025, 10, 29)
    for name in (
        "BhavCopy_NSE_FO_0_0_0_20251029_F_0000.csv.zip",
        "NSE_FO_contract_29102025.csv.gz",
    ):
        assert name in (getattr(sixty_five, "listed_source", None) or "")


def test_the_profile_version_moved_with_the_new_dates():
    assert NIFTY.version == "7"  # TICKET-1286 added the 75 entry


def test_the_read_path_still_uses_each_entrys_own_from_day():
    """The 50 entry's `from` is where the read path starts it; the listing day is a separate date."""
    fifty = next(e for e in NIFTY.lot_sizes if e.units == Decimal(50))
    assert fifty.from_day == date(2021, 6, 26)


# ---------- gate 3 and the D9 line: through a real upload and the pages ----------

DAY = "2024-06-03"
NEXT_DAY = "2024-06-04"


def _row(day, clock, name, side, qty):
    return f"{day},{clock},{name},{side},INTRADAY,NSE,Derivative,{qty},10.00,{10 * qty}.00,Traded"


def _file() -> bytes:
    """Three NIFTY round trips on 3 Jun 2024, the day only 25 is alive (50 units = 2 lots).

    A and B are the same strike bought in the same second under two expiries (6 and 13 Jun
    2024), so the file cannot say which expiry either was and the loader reads neither.
    C is another strike under one expiry (6 Jun 2024, a 25-lot weekly): its expiry is read.
    The next day has two trades, so a Journal is written for this one.
    """
    a, b = "NIFTY 6 JUN 22000 CALL", "NIFTY 13 JUN 22000 CALL"
    c = "NIFTY 6 JUN 22100 CALL"
    rows = [
        _row(DAY, "09:30:00", a, "BUY", 50),
        _row(DAY, "09:30:00", b, "BUY", 50),
        _row(DAY, "09:40:00", a, "SELL", 50),
        _row(DAY, "09:45:00", b, "SELL", 50),
        _row(DAY, "10:00:00", c, "BUY", 50),
        _row(DAY, "10:20:00", c, "SELL", 50),
        _row(NEXT_DAY, "09:30:00", c, "BUY", 50),
        _row(NEXT_DAY, "09:40:00", c, "SELL", 50),
        _row(NEXT_DAY, "10:00:00", c, "BUY", 50),
        _row(NEXT_DAY, "10:10:00", c, "SELL", 50),
    ]
    return ("\n".join([",".join(dhan_tradebook.HEADER), *rows]) + "\n").encode()


def _trips(client, engine):
    assert upload(client, content=_file()).status_code == 303
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader)).one()
        trips, _ = loader.load_for(sess, trader)
    return [t for t in trips if t.trading_day == DAY]


def test_the_trip_says_how_its_lot_was_read(client, engine):
    day = sorted(
        _trips(client, engine),
        key=lambda t: (t.entry_ts, t.lines[0].strike, t.lines[0].entry_price),
    )
    assert [t.lots for t in day] == [2, 2, 2]
    by_strike = sorted(day, key=lambda t: (str(t.lines[0].strike), t.exit_ts))
    read_as = [getattr(t, "lot_read", None) for t in by_strike]
    assert read_as == ["trading_day", "trading_day", "contract"], read_as


def test_the_trade_view_carries_how_the_lot_was_read(client, engine):
    from services.production.api import scope_map as S

    for trip in _trips(client, engine):
        assert S.trade(trip, 1).get("lot_read") == getattr(trip, "lot_read", "missing")
        assert S.trade(trip, 1).get("lot_read") in ("contract", "trading_day")


def test_the_journal_page_says_it_for_a_deduced_trip_and_not_for_a_read_one(client, engine):
    assert upload(client, content=_file()).status_code == 303
    with make_session(engine) as sess:
        journal = sess.scalars(
            select(m.Journal)
            .where(m.Journal.period_start == DAY)
            .order_by(m.Journal.version_no.desc())
        ).first()
        assert journal is not None, "the made-up day has a Journal"
        journal_id = journal.id
    # TICKET-1390: each trade is a row of the day's timeline, shown once the taps are skipped
    page = client.get(f"/journals/{journal_id}?then=day").text
    cards = [c.split("</li>", 1)[0] for c in re.split(r'<li class="jx-tl__trade"', page)[1:]]
    assert len(cards) == 3
    said = [SENTENCE in text(card) for card in cards]
    read_one = [card for card in cards if "22100" in text(card)]
    assert len(read_one) == 1 and SENTENCE not in text(read_one[0])
    assert said.count(True) == 2, said
    assert text(page).count(SENTENCE) == 2
    for leak in ("FAOP", "circular", "bhavcopy", "trading_day"):
        assert leak not in page, leak


def test_a_file_whose_expiries_are_all_read_shows_no_such_line(client, engine):
    clean = upload(client, path=DUPES / "clean.csv")
    assert clean.status_code == 303
    assert SENTENCE not in text(client.get("/mirror").text)
