"""My direction table equals the merged one, row for row [TICKET-898].

scripts/independent_count_898.py never imports project code, so it carries its own copy of
the spec s4.7.7 table and its own reading of s4.7.8 for a multi-leg position. This test is
the only place the two meet: if services/shared/option_direction.py ever changes a row or a
multi-leg answer, or this script does, the test fails.
"""

from __future__ import annotations

import importlib.util
import sys
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest

from services.shared.option_direction import TABLE, Underlying, of_legs
from services.shared.schemas.ctr_v1 import Direction, OptionType, Segment

_PATH = Path(__file__).resolve().parents[3] / "scripts" / "independent_count_898.py"
_NAME = "independent_count_898_table_check"


@pytest.fixture(scope="module")
def mine():
    spec = importlib.util.spec_from_file_location(_NAME, _PATH)
    module = importlib.util.module_from_spec(spec)
    sys.modules[_NAME] = module
    spec.loader.exec_module(module)
    yield module
    sys.modules.pop(_NAME, None)


def _kind(option_type) -> str:
    return "FUT" if option_type is None else {"CE": "CALL", "PE": "PUT"}[option_type.name]


def _side(direction) -> str:
    return "BUY" if direction is Direction.LONG else "SELL"


def test_every_row_of_the_merged_table_is_my_answer(mine):
    expected = {Underlying.LONG: mine.LONG, Underlying.SHORT: mine.SHORT}
    assert len(TABLE) == 6
    for (option_type, direction), underlying in TABLE.items():
        got = mine.direction(_kind(option_type), _side(direction))
        assert got == expected[underlying], (option_type, direction)


def test_a_share_takes_its_own_side_like_a_future(mine):
    for side in ("BUY", "SELL"):
        assert mine.direction("STOCK", side) == mine.direction("FUT", side)


# Multi-leg positions (s4.7.8), as (kind, side, strike, units, expiry) per leg.
SHAPES = [
    [("CALL", "BUY", 100, 1, "2026-01-27"), ("CALL", "SELL", 110, 1, "2026-01-27")],
    [("CALL", "SELL", 100, 1, "2026-01-27"), ("CALL", "BUY", 110, 1, "2026-01-27")],
    [("PUT", "BUY", 110, 1, "2026-01-27"), ("PUT", "SELL", 100, 1, "2026-01-27")],
    [("PUT", "SELL", 110, 1, "2026-01-27"), ("PUT", "BUY", 100, 1, "2026-01-27")],
    [("CALL", "BUY", 100, 2, "2026-01-27"), ("CALL", "SELL", 110, 1, "2026-01-27")],
    [("CALL", "BUY", 100, 1, "2026-01-27"), ("CALL", "SELL", 110, 2, "2026-01-27")],
    [("PUT", "BUY", 110, 1, "2026-01-27"), ("PUT", "SELL", 100, 3, "2026-01-27")],
    [("CALL", "BUY", 100, 1, "2026-01-27"), ("PUT", "SELL", 100, 1, "2026-01-27")],
    [("CALL", "BUY", 100, 1, "2026-01-27"), ("CALL", "SELL", 110, 1, "2026-02-24")],
    [
        ("CALL", "BUY", 100, 1, "2026-01-27"),
        ("CALL", "SELL", 110, 2, "2026-01-27"),
        ("CALL", "BUY", 120, 1, "2026-01-27"),
    ],
    [
        ("CALL", "BUY", 100, 2, "2026-01-27"),
        ("CALL", "SELL", 100, 1, "2026-01-27"),
        ("CALL", "SELL", 110, 1, "2026-01-27"),
    ],
]


def _merged(legs) -> Underlying:
    return of_legs(
        [
            SimpleNamespace(
                segment=Segment.OPT,
                option_type=OptionType.CE if k == "CALL" else OptionType.PE,
                direction=Direction.LONG if s == "BUY" else Direction.SHORT,
                strike=Decimal(strike),
                quantity=units,
                expiry=date.fromisoformat(expiry),
            )
            for k, s, strike, units, expiry in legs
        ]
    )


def _mine(mine, legs) -> Underlying:
    """My answer, read through my count: the prior minute rose, so long reads "with"."""
    trips = [
        mine.Trip(
            f"L{i}",
            "MCX_CRUDEOIL",
            k,
            s,
            datetime(2026, 1, 5, 9, 2, 10, tzinfo=mine.IST),
            "P",
            float(strike),
            units,
            expiry,
        )
        for i, (k, s, strike, units, expiry) in enumerate(legs)
    ]
    bars = {
        datetime(2026, 1, 5, 9, 0, tzinfo=mine.IST): (100.0, 100.0),
        datetime(2026, 1, 5, 9, 1, tzinfo=mine.IST): (100.0, 101.0),
    }
    got = mine.count(trips, {"CRUDE": mine.Series(bars)}, horizons=()).prior.per_trip
    assert list(got) == ["P"], got  # one position, one row
    return {
        "with": Underlying.LONG,
        "against": Underlying.SHORT,
        "no_single_direction": Underlying.NONE,
    }[got["P"]]


def test_every_multi_leg_shape_is_my_answer_and_the_merged_one(mine):
    for legs in SHAPES:
        assert _mine(mine, legs) == _merged(legs), legs
