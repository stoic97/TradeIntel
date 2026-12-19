"""A lot size belongs to the contract's expiry, not to the day it traded [TICKET-835].

At a changeover two sizes are live at once: expiries already listed keep the old one, new
ones get the new. A quantity both divide could be either, and the trade date cannot say
which. The expiry can, wherever the profile states which expiries a size covers.

Synthetic, worked by hand. All traded 15 Oct 2026, when SENSEX has 20 and 25 live and
HDFCBANK has 650 and 750:

  SENSEX    100 units. 100 / 20 = 5 lots, 100 / 25 = 4 lots.
  HDFCBANK  9,750 units. 9,750 / 650 = 15 lots, 9,750 / 750 = 13 lots.
  SENSEX    40 units fits 20 only, 50 units fits 25 only.

A profile that states no expiry boundary (here a synthetic one with 20 and 25 live) stays at the
largest size that divides, as before. NIFTY now states its boundaries by expiry and is read in
tests/unit/shared/test_lot_series_by_expiry.py.

TICKET-1286 keyed the shipped SENSEX profile by expiry from BSE's notices, so the windowed rules
here are read on SENSEX_WINDOWED, a synthetic copy of the windowed SENSEX table this file was
written against (20 to 31 Dec 2026 expiries, 25 from Jan 2027). The uploads still read the
shipped SENSEX, whose November and January answers are the same.
"""

from __future__ import annotations

import tempfile
from datetime import date
from pathlib import Path

import pytest
from sqlalchemy import select

from services.production.ctr.adapters import dhan_tradebook
from services.production.ctr.profiles import registry as profiles
from services.production.db import models as m
from services.production.db.session import make_session
from services.production.mirror import loader
from tests.helpers.upload import upload, upload_client, upload_engine


@pytest.fixture()
def client(engine):
    return upload_client(engine)


@pytest.fixture()
def engine():
    return upload_engine()


TRADED = date(2026, 10, 15)
NOV_2026 = date(2026, 11, 19)
DEC_2026 = date(2026, 12, 17)
JAN_2027 = date(2027, 1, 21)

ALL = profiles.load_all(loader.PROFILE_DIR)
WINDOWED_HEAD = """exchange: BSE
symbol: SENSEX
version: "3"
contract_multiplier: "25"
tick_size: "0.05"
currency_per_point: "25"
currency: INR
timezone: Asia/Kolkata
session_start: "09:15"
session_end: "15:30"
expiry_rule: from_instrument_name
"""
WINDOWED_ROWS = (
    '  - {units: "10", from: "2000-01-01", until: "2024-12-31"}',
    '  - {units: "25", from: "2026-10-01", expiries_from: "2027-01-01"}',
    '  - {units: "20", from: "2024-11-20", until: "2026-12-31", expiries_until: "2026-12-31"}',
)


def _windowed(directory: Path, rows: tuple[str, ...]) -> Path:
    path = directory / "BSE_SENSEX.yaml"
    path.write_text(WINDOWED_HEAD + "lot_sizes:\n" + "\n".join(rows) + "\n")
    return path


SENSEX = profiles.load_one(_windowed(Path(tempfile.mkdtemp()), WINDOWED_ROWS))
HDFCBANK = ALL[("NSE", "HDFCBANK")]
CRUDEOIL = ALL[("MCX", "CRUDEOIL")]


def lots(profile, quantity: int, expiry: date | None, on: date = TRADED) -> int:
    return loader.lots_for(quantity, profile, "units", on=on, expiry=expiry)


# ---------- The gate ----------


def test_a_near_expiry_reads_the_size_it_was_listed_with():
    assert lots(SENSEX, 100, NOV_2026) == 5


def test_a_far_expiry_reads_the_new_size():
    assert lots(SENSEX, 100, JAN_2027) == 4


def test_the_last_expiry_of_the_old_size_still_reads_it():
    """The profile's Fyers line has 20 on every expiry through December 2026."""
    assert lots(SENSEX, 100, DEC_2026) == 5


def test_the_other_stated_changeover_reads_by_expiry_too():
    assert lots(HDFCBANK, 9750, DEC_2026) == 15
    assert lots(HDFCBANK, 9750, JAN_2027) == 13


# ---------- What no one can read keeps today's answer ----------


def test_a_trade_with_no_readable_expiry_keeps_the_largest_that_divides():
    assert lots(SENSEX, 100, None) == 4
    assert loader.lots_for(100, SENSEX, "units", on=TRADED) == 4


def test_a_changeover_with_no_stated_boundary_keeps_the_largest_that_divides(tmp_path):
    unstated = profiles.load_one(
        _profile(
            tmp_path,
            (
                '  - {units: "20", from: "2024-11-20", until: "2026-12-31"}',
                '  - {units: "25", from: "2026-10-01"}',
            ),
        )
    )
    assert lots(unstated, 100, date(2026, 11, 19)) == 4
    assert lots(unstated, 100, date(2027, 1, 21)) == 4


def test_a_profile_with_one_size_ignores_the_expiry():
    assert lots(CRUDEOIL, 700, NOV_2026) == 7


def test_with_no_date_the_current_size_is_still_the_only_one():
    assert loader.lots_for(100, SENSEX, "units", expiry=NOV_2026) == 4


def test_a_gap_between_stated_boundaries_keeps_the_largest_that_divides(tmp_path):
    """Nothing says which size December takes here, so it reads as it did without them."""
    gapped = profiles.load_one(
        _profile(
            tmp_path,
            (
                '  - {units: "20", from: "2024-11-20", until: "2026-12-31", expiries_until: "2026-11-30"}',
                '  - {units: "25", from: "2026-10-01", expiries_from: "2027-01-01"}',
            ),
        )
    )
    assert lots(gapped, 100, NOV_2026) == 5
    assert lots(gapped, 100, DEC_2026) == 4
    assert lots(gapped, 100, JAN_2027) == 4


# ---------- The expiry settles a tie, it does not start a refusal ----------


def test_a_quantity_only_the_other_size_divides_is_not_a_new_refusal():
    """50 on a November expiry fits 25, not 20. Today that reads 2 lots and shows the
    record; a stated boundary is no reason to take the whole Mirror away over one trade."""
    assert lots(SENSEX, 50, NOV_2026) == 2
    assert lots(SENSEX, 40, JAN_2027) == 2


def test_a_quantity_no_live_size_divides_is_still_refused():
    with pytest.raises(loader.MisdeclaredQuantityUnit):
        lots(SENSEX, 7, NOV_2026)


def test_lots_counted_by_the_broker_are_still_the_quantity():
    assert loader.lots_for(3, SENSEX, "lots", on=TRADED, expiry=NOV_2026) == 3


# ---------- The profile states it, and a mistake there is refused ----------


def _profile(tmp_path: Path, rows: tuple[str, ...]) -> Path:
    return _windowed(tmp_path, rows)


def test_a_stated_boundary_must_be_a_date(tmp_path):
    path = _profile(
        tmp_path,
        (
            '  - {units: "20", from: "2024-11-20", until: "2026-12-31", expiries_until: "soon"}',
            '  - {units: "25", from: "2026-10-01"}',
        ),
    )
    with pytest.raises(profiles.InvalidProfile):
        profiles.load_one(path)


def test_a_stated_range_cannot_end_before_it_starts(tmp_path):
    path = _profile(
        tmp_path,
        (
            '  - {units: "20", from: "2024-11-20", until: "2026-12-31"}',
            '  - {units: "25", from: "2026-10-01", expiries_from: "2027-01-01", expiries_until: "2026-01-01"}',
        ),
    )
    with pytest.raises(profiles.InvalidProfile):
        profiles.load_one(path)


def test_a_misspelt_boundary_is_refused_rather_than_ignored(tmp_path):
    """Ignored, it would read as no boundary, and every figure would still look right."""
    path = _profile(
        tmp_path,
        (
            '  - {units: "20", from: "2024-11-20", until: "2026-12-31", expiry_until: "2026-12-31"}',
            '  - {units: "25", from: "2026-10-01"}',
        ),
    )
    with pytest.raises(profiles.InvalidProfile):
        profiles.load_one(path)


# ---------- Through a real upload, as every page reads it ----------


def _tradebook(rows: list[tuple[str, str, str, str, str]]) -> bytes:
    """(time, name, side, exchange and segment, quantity), all on the trade date, at 10."""
    lines = [
        f"2026-10-15,{time},{name},{side},INTRADAY,{where},{quantity},10.00,"
        f"{10 * int(quantity)}.00,Traded"
        for time, name, side, where, quantity in rows
    ]
    return ("\n".join([",".join(dhan_tradebook.HEADER), *lines]) + "\n").encode()


def _round_trip(opened: str, closed: str, name: str, quantity: str = "100") -> list[tuple]:
    return [
        (opened, f"SENSEX {name} 5000 CALL", "BUY", "BSE,Derivative", quantity),
        (closed, f"SENSEX {name} 5000 CALL", "SELL", "BSE,Derivative", quantity),
    ]


def _lots_by_hour(client, engine, content: bytes) -> dict[int, int]:
    assert upload(client, content=content).status_code == 303
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader)).one()
        trips, _ = loader.load_for(sess, trader)
    return {t.entry_ts.hour: t.lots for t in trips}


def test_the_record_reads_each_contract_at_its_own_expirys_size(client, engine):
    content = _tradebook(
        [
            *_round_trip("10:00:00", "10:30:00", "19 NOV"),
            *_round_trip("11:00:00", "11:30:00", "21 JAN"),
        ]
    )
    assert _lots_by_hour(client, engine, content) == {10: 5, 11: 4}


def test_a_share_on_the_same_day_keeps_its_answer(client, engine):
    content = _tradebook(
        [
            *_round_trip("10:00:00", "10:30:00", "19 NOV"),
            ("11:00:00", "Widget ETF", "BUY", "NSE,Equity", "100"),
            ("11:30:00", "Widget ETF", "SELL", "NSE,Equity", "100"),
        ]
    )
    assert _lots_by_hour(client, engine, content) == {10: 5, 11: 100}


def test_one_contract_at_one_instant_under_two_expiries_is_sized_in_units(client, engine):
    """The stored row cannot be told apart from its twin, so its expiry is not read. SENSEX is
    keyed by expiry since TICKET-1286, and on 15 Oct 2026 both 20 and 25 are alive, so the day
    cannot name the lot either: each trade is sized in units (100), never the larger lot."""
    content = _tradebook(
        [
            *_round_trip("10:00:00", "10:30:00", "19 NOV"),
            *_round_trip("10:00:00", "10:45:00", "21 JAN"),
        ]
    )
    assert upload(client, content=content).status_code == 303
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader)).one()
        trips, _ = loader.load_for(sess, trader)
    assert {(t.lots, t.units, t.lot_read) for t in trips} == {(0, 100, "units")}


def test_a_quantity_only_one_size_divides_does_not_read_the_raw_file(client, engine, monkeypatch):
    """Every page loads the record, and parsing the whole file each time would be waste."""
    # HDFCBANK keeps windowed sizes: on 15 Oct 2026 650 and 750 are live, and 1,300 = 2 x 650
    # fits 650 only. (SENSEX is keyed by expiry since TICKET-1286 and always reads it.)
    name = "HDFCBANK 29 DEC 1500 CALL"
    content = _tradebook(
        [
            ("10:00:00", name, "BUY", "NSE,Derivative", "1300"),
            ("10:30:00", name, "SELL", "NSE,Derivative", "1300"),
        ]
    )
    assert upload(client, content=content).status_code == 303

    def refuse(*_args):
        raise AssertionError("the expiry cannot change this trade's lots")

    monkeypatch.setattr(loader, "expiries_for", refuse)
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader)).one()
        trips, _ = loader.load_for(sess, trader)
    assert [t.lots for t in trips] == [2]
