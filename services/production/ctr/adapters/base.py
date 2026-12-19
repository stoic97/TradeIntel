"""Shared types for broker adapters.

One adapter per broker, selected by matching the export's header exactly. Every
adapter returns a :class:`ParseResult`, never a bare list of fills, so that

    rows_in == len(fills) + len(rejected)

holds for every import. A row that cannot be parsed is recorded with its line
number and the reason; it is never dropped (Methodology §2 Rule 1 — "no silent
drops"; Research Spec §4.2).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal

from services.shared.schemas.ctr_v1 import Fill


@dataclass(frozen=True)
class Rejection:
    """A row the adapter refused, and why."""

    row: int
    reason: str
    raw: str


@dataclass(frozen=True)
class ParseResult:
    """What an adapter produced from one raw export.

    ``fees_available`` is False when the export carries no charges column. Every
    currency figure derived from such a file is **gross**, and the diagnosis must
    say so: fees are never estimated into a number presented as exact
    (Research Spec §4.5 — typed missingness, never imputed).
    """

    format_id: str
    rows_in: int
    fills: list[Fill] = field(default_factory=list)
    rejected: list[Rejection] = field(default_factory=list)
    fees_available: bool = False
    rows_read: int | None = None
    """Rows that became fills, where one row can give more than one (a day-level file's row
    is that day's buys and that day's sells). None means one fill per row, as before."""
    fill_charges: dict[str, Decimal] = field(default_factory=dict)
    """The broker's own charges per fill, by ``fill_id``, where the file states them per row
    (Dhan's Global Transactions). Empty everywhere else: charges are then worked out."""

    def __post_init__(self) -> None:
        read = len(self.fills) if self.rows_read is None else self.rows_read
        accounted = read + len(self.rejected)
        if accounted != self.rows_in:
            raise AssertionError(
                f"{self.rows_in} rows in but {accounted} accounted for — "
                "every row must be mapped or rejected"
            )

    @property
    def rejection_summary(self) -> dict[str, int]:
        """Counts by reason, for the data-quality score (§4.5)."""
        out: dict[str, int] = {}
        for r in self.rejected:
            out[r.reason] = out.get(r.reason, 0) + 1
        return out
