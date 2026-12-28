"""TICKET-1338: from 1 November each year, the exchange calendar must hold the next year.

The after-close broker sync skips the holidays the calendar knows and syncs anyway on a weekday it
has no data for (the founder's change of 20 Dec 2026 on the PR), so a calendar that runs out no
longer stops anything. It does make the sync run on holidays and stop recording missed days. So
this test bites on the real date: from 1 November it fails for each exchange Scope keeps (NSE, BSE,
MCX) whose calendar does not reach 31 December of the next year.

It runs once per exchange. For 2027 only, MCX's case alone is expected to fail (xfail, not strict):
its 2027 list waits on its circular under TICKET-1485. NSE and BSE carry no marker. From 2028 on it
is a hard failure for all three.
"""

from __future__ import annotations

from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest

from services.shared.market import closures

KEPT = ("NSE", "BSE", "MCX")
REMIND_FROM = (11, 1)  # 1 November


def _today() -> date:
    return datetime.now(ZoneInfo("Asia/Kolkata")).date()


def _next_year(today: date) -> int | None:
    """The year that must be in the calendar by now, or None before 1 November."""
    return today.year + 1 if (today.month, today.day) >= REMIND_FROM else None


def missing(today: date, calendars: dict[str, closures.Calendar]) -> list[str]:
    """One message per exchange whose calendar does not hold the whole of the next year."""
    year = _next_year(today)
    if year is None:
        return []
    out = []
    for exchange in KEPT:
        calendar = calendars.get(exchange)
        if calendar is None or calendar.through < date(year, 12, 31):
            out.append(
                f"the exchange calendar has no data for {exchange} in {year}: add {exchange}'s "
                f"{year} trading holidays from its own circular before 31 Dec"
            )
    return out


@pytest.mark.parametrize(
    "exchange",
    [
        "NSE",
        "BSE",
        pytest.param(
            "MCX",
            marks=pytest.mark.xfail(
                condition=_next_year(_today()) == 2027,
                reason="MCX's 2027 holidays wait on its circular, under TICKET-1485",
                strict=False,
            ),
        ),
    ],
)
def test_the_calendar_holds_next_year_from_1_november(exchange):
    problems = [
        problem
        for problem in missing(_today(), closures.calendars())
        if f"no data for {exchange} in " in problem
    ]
    assert problems == [], "\n".join(problems)


# ---------- the rule itself, on made-up calendars, so it is checked whatever today is ----------


def _calendar(exchange: str, through: date) -> closures.Calendar:
    return closures.Calendar(exchange, date(2017, 1, 1), through, {}, frozenset(), ())


def test_before_1_november_nothing_is_asked():
    short = {x: _calendar(x, date(2026, 12, 31)) for x in KEPT}
    assert missing(date(2026, 10, 31), short) == []


def test_from_1_november_each_exchange_without_next_year_is_named():
    held = {
        "NSE": _calendar("NSE", date(2027, 12, 31)),
        "BSE": _calendar("BSE", date(2026, 12, 31)),
    }
    assert missing(date(2026, 11, 1), held) == [
        "the exchange calendar has no data for BSE in 2027: add BSE's 2027 trading holidays "
        "from its own circular before 31 Dec",
        "the exchange calendar has no data for MCX in 2027: add MCX's 2027 trading holidays "
        "from its own circular before 31 Dec",
    ]


def test_a_calendar_through_the_whole_next_year_passes():
    full = {x: _calendar(x, date(2028, 12, 31)) for x in KEPT}
    assert missing(date(2027, 12, 20), full) == []
