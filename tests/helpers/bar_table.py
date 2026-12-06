"""1-minute bars held in memory: the market a test hands ``prior_minute``.

Production reads bars through ``prior_minute.MinuteBars``; this is the in-memory one that
the prior-minute, replay and blind-moment tests build.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime

from services.production.mirror.prior_minute import Bar


@dataclass(frozen=True)
class BarTable:
    """Bars held in memory, each labelled by the minute it starts, in IST."""

    bars: Mapping[datetime, Bar]
    first_day: date
    last_day: date

    def covers(self, day: date) -> bool:
        return self.first_day <= day <= self.last_day

    def bar(self, minute: datetime) -> Bar | None:
        return self.bars.get(minute)
