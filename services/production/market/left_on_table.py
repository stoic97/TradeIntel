"""Left on table (TICKET-1297): stub, built in the next commit."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

NO_BARS = "No minute bars for this trade, so nothing to show"


@dataclass(frozen=True)
class Left:
    rupees: Decimal | None
    reason: str | None


def of_position(position, prices, *, closed=None) -> Left:
    return Left(rupees=None, reason=None)
