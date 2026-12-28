"""TICKET-1372, gate 1: NSE's and BSE's 2027 trading holidays are held, each from its own circular.

The days are typed here from the circulars, not read back from the file: NSE's 173/2026 (capital
market) and 179/2026 (futures and options), and BSE's notice 20261222-8, all dated 22 Dec 2026.
Both exchanges list the same ten weekday holidays. MCX had not published its 2027 list on
26 Dec 2026, so nothing is held for it past 2026.
"""

from __future__ import annotations

from datetime import date, timedelta

import pytest
import yaml

from services.shared.market import closures

WEEKDAY_HOLIDAYS = {
    date(2027, 1, 26),
    date(2027, 3, 10),
    date(2027, 3, 22),
    date(2027, 3, 26),
    date(2027, 4, 14),
    date(2027, 4, 15),
    date(2027, 4, 19),
    date(2027, 5, 17),
    date(2027, 6, 16),
    date(2027, 10, 29),
}
CIRCULARS = {
    "NSE": ("NSE/CMTR/78111", "173/2026", "NSE/FAOP/78112", "179/2026"),
    "BSE": ("20261222-8",),
}


def announced(exchange: str) -> dict:
    return yaml.safe_load(closures.CLOSURES.read_text(encoding="utf-8"))["announced"][exchange]


@pytest.mark.parametrize("exchange", CIRCULARS)
def test_the_2027_block_names_its_circular_and_ends_on_31_december(exchange):
    block = announced(exchange)
    assert block["through"] == date(2027, 12, 31)
    named = [s for s in block["sources"] if s["year"] == 2027]
    assert len(named) == 1
    assert named[0]["date"] == date(2026, 12, 22)
    for number in CIRCULARS[exchange]:
        assert number in named[0]["circular"], number


@pytest.mark.parametrize("exchange", CIRCULARS)
def test_every_2027_weekday_is_open_but_the_ten_the_circular_lists(exchange):
    calendar = closures.calendars()[exchange]
    days = [date(2027, 1, 1) + timedelta(days=n) for n in range(365)]
    said = {d: calendar.is_open(d) for d in days if d.weekday() < 5}
    assert None not in said.values(), "a 2027 weekday the calendar can't speak for"
    assert {d for d, is_open in said.items() if not is_open} == WEEKDAY_HOLIDAYS


@pytest.mark.parametrize("exchange", CIRCULARS)
def test_the_muhurat_day_is_shut_and_says_its_timings_are_not_out(exchange):
    diwali = [e for e in announced(exchange)["shut"] if e["day"] == date(2027, 10, 29)]
    assert [e["shut"] for e in diwali] == ["day"]
    assert "Muhurat timings to be notified" in diwali[0]["reason"]


@pytest.mark.parametrize("exchange", CIRCULARS)
def test_the_rest_of_2026_is_still_held(exchange):
    calendar = closures.calendars()[exchange]
    assert calendar.is_open(date(2026, 12, 25)) is False
    assert calendar.is_open(date(2026, 12, 28)) is True
