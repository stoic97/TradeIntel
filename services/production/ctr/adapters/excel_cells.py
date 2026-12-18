"""Dates and times as a workbook stores them.

``intake.workbook`` keeps each cell's stored text, so a date typed as text arrives as text
("17-11-2026") and a date Excel holds as a date arrives as its serial number: whole days
since Excel's day zero, with the time of day as the fraction. A broker's export can hold
either, so a reader asks here and never guesses which it got.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from decimal import Decimal, InvalidOperation

EXCEL_DAY_ZERO = date(1899, 12, 30)  # Excel day zero (noqa: figure)
_SECONDS_A_DAY = 24 * 60 * 60


def serial(text: str) -> Decimal | None:
    """The cell as an Excel serial, or None when it is not a plain number."""
    try:
        value = Decimal(text.strip())
    except (InvalidOperation, ValueError):
        return None
    return value if value.is_finite() and value > 0 else None


def day_of(text: str, formats: tuple[str, ...]) -> date | None:
    """A date from a serial's whole days, or from text in one of ``formats``."""
    number = serial(text)
    if number is not None:
        return EXCEL_DAY_ZERO + timedelta(days=int(number))
    for form in formats:
        try:
            # A date with no clock: no zone is needed or attached.
            return datetime.strptime(text.strip(), form).date()  # noqa: DTZ007
        except ValueError:
            continue
    return None


def clock_of(number: Decimal) -> time | None:
    """The time of day in a serial's fraction, to the second; None when it has none."""
    seconds = int(((number - int(number)) * _SECONDS_A_DAY).to_integral_value())
    if seconds == 0:
        return None
    seconds = min(seconds, _SECONDS_A_DAY - 1)
    return time(seconds // 60 // 60, seconds // 60 % 60, seconds % 60)
