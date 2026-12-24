"""Two figures a first mutation run showed nothing compared: Home's biggest drop, and the
small-sample flag on an entry hour.

``metrics.biggest_drop`` is the card Home prints and ``fall_from_peak`` is the money page's; the
definitions (section 13) say they are one figure, so both are held to the oracle's drop. The hour
flag is definitions section 6: an entry hour with fewer than 5 trips is flagged small.
"""

from __future__ import annotations

import json
import os
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

import pytest
from hypothesis import HealthCheck, given, settings

from services.production.mirror import metrics as mx
from tests.helpers import oracle_reading as reading
from tests.oracle import headline

CASES = json.loads(Path("tests/fixtures/oracle/headline_cases.json").read_text(encoding="utf-8"))
EXAMPLES = int(os.environ.get("ORACLE_EXAMPLES", "200"))
PAISA = Decimal("0.01")


def _given_an_instrument(trades: list[dict]) -> list[dict]:
    return [
        {**t, "broker": "B", "instrument": "NIFTY", "segment": "OPT", "lots": 1} for t in trades
    ]


def _drops(trades: list[dict]):
    trips = reading.trips_of(trades)
    ours = mx.biggest_drop(trips)
    theirs = headline.figures(trades)["drop"]
    return (
        (str(ours.value.quantize(PAISA, ROUND_HALF_UP)), ours.from_day, ours.to_day),
        (theirs["amount"], theirs["from"], theirs["to"]),
    )


@pytest.mark.parametrize("name", list(CASES["cases"]))
def test_the_biggest_drop_equals_the_oracle_on_the_hand_cases(name):
    ours, theirs = _drops(_given_an_instrument(CASES["cases"][name]["trades"]))
    assert ours == theirs


@settings(max_examples=EXAMPLES, deadline=None, suppress_health_check=list(HealthCheck))
@given(reading.books())
def test_the_biggest_drop_equals_the_oracle_on_generated_books(trades):
    ours, theirs = _drops(trades)
    assert ours == theirs


def _hour_with(n: int) -> list[dict]:
    """n trades opened between 9:00 and 9:59, all closed the same day."""
    return [
        {
            "id": f"H{i}",
            "broker": "B",
            "instrument": "NIFTY",
            "segment": "OPT",
            "lots": 1,
            "entry": f"2026-11-0{2 + i % 5}T09:{10 + i}:00+05:30",
            "exit": f"2026-11-0{2 + i % 5}T09:{40 + i}:00+05:30",
            "gross": "10.00",
            "charges": "1.00",
        }
        for i in range(n)
    ]


@pytest.mark.parametrize(("n", "small"), [(1, True), (4, True), (5, False), (6, False)])
def test_an_entry_hour_with_fewer_than_five_trips_is_flagged_small(n, small):
    (hour,) = mx.result_by_hour(reading.trips_of(_hour_with(n)))
    assert (hour.hour, hour.trips, hour.small_sample) == (9, n, small)
