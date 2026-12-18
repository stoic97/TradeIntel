"""All his trading days by result, for the worst-days page (stub, filled in by the next commit)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal


@dataclass(frozen=True)
class View:
    green: int = 0
    red: int = 0
    flat: int = 0
    step: Decimal = Decimal(0)
    bands: tuple = ()
    enough: bool = True


def view(days) -> View:
    return View()
