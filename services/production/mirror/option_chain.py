"""Where in the option chain he traded (TICKET-1310). Stub until the build: no trade is placed."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from services.production.mirror import metrics as mx


@dataclass(frozen=True)
class Mark:
    trip_id: str
    kind: str | None = None
    money: str | None = None
    left: str | None = None
    from_close: bool = False

    @property
    def cell(self) -> str | None:
        return None


@dataclass(frozen=True)
class Cell:
    key: str
    label: str
    trades: int
    net: Decimal
    rate_percent: Decimal | None
    trip_ids: tuple[str, ...]


@dataclass(frozen=True)
class Chain:
    grid: tuple[tuple[Cell, ...], ...]
    left: tuple[Cell, ...]
    options: int
    placed: int
    timed: int
    from_close: int


def single_option(t: mx.Trip) -> mx.TradeLine | None:
    return None


def steps(strikes_by_underlying: dict[str, set[Decimal]]) -> dict[str, Decimal]:
    return {}


def moneyness(option_type: str, strike: Decimal, price: Decimal, step: Decimal) -> str:
    return ""


def weekdays_between(opened: date, expiry: date) -> int:
    return -1


def left_bucket(opened: date, expiry: date) -> str:
    return ""


def chain(trips: list[mx.Trip], marks: dict[str, Mark]) -> Chain:
    return Chain((), (), 0, 0, 0, 0)
