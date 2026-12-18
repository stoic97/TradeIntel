"""Every trading day by its result, one bar per rupee band (the worst-days page). Not built yet."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from services.production.mirror import metrics as mx

MIN_DAYS = 0


@dataclass(frozen=True)
class Band:
    lo: Decimal
    hi: Decimal
    sign: str
    days: tuple[mx.DayNet, ...]


@dataclass(frozen=True)
class DaysByBand:
    days: int
    green: int
    red: int
    flat: int
    step: Decimal
    bands: tuple[Band, ...]

    @property
    def enough(self) -> bool:
        return False


def by_band(series: list[mx.DayNet]) -> DaysByBand:
    return DaysByBand(0, 0, 0, 0, Decimal(0), ())


def label(band: Band) -> str:
    return ""
