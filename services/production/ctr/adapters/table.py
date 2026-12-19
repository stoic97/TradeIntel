"""The loop every header-matched reader runs, written once.

Dhan's and Groww's readers each carry this loop; the Upstox, Angel One and Fyers readers
share it here. Selection is by exact header; each row becomes a fill or a recorded
rejection with its reason, never a lost row (s4.2), and an unforeseen failure is recorded
the same way rather than aborting the import.
"""

from __future__ import annotations

import csv
from collections.abc import Callable, Iterable
from decimal import Decimal, InvalidOperation
from pathlib import Path

from services.production.ctr.adapters.base import ParseResult, Rejection
from services.shared.schemas.ctr_v1 import Fill


class RowRejected(Exception):
    """This row cannot be parsed, for the reason given."""


NOT_A_TRADE = "Not a trade: the broker's own line."
"""The reason a line the broker writes under its header (a note under the table, a charges
line, an offsetting entry) is set aside with. It is counted like any row and kept with this
reason, never dropped: if a reader's test for such a line is ever too wide, the trades it
caught are on the import check, not gone. New words, pending D9."""


def lines_of(source: Iterable[str] | str | Path) -> list[str]:
    """A path's lines, or the lines given.

    A str or a Path is a path, never the file's text; anything else is the lines. Raises
    ``ValueError``, naming the path, for a file that does not exist."""
    if not isinstance(source, (str, Path)):
        return list(source)
    if not Path(source).exists():
        raise ValueError(f"no such file: {source}")
    with Path(source).open(newline="", encoding="utf-8-sig") as handle:
        return handle.read().splitlines()


def number(raw: str, field_name: str) -> Decimal:
    """A figure as the broker wrote it, thousands separators and all."""
    try:
        value = Decimal(raw.strip().replace(",", ""))
    except (InvalidOperation, ValueError) as exc:
        raise RowRejected(f"{field_name} is not a number: {raw!r}") from exc
    if not value.is_finite():
        raise RowRejected(f"{field_name} is not a number: {raw!r}")
    return value


def whole_quantity(raw: str, field_name: str) -> int:
    value = number(raw, field_name)
    if value != value.to_integral_value():
        raise RowRejected(f"quantity is not whole: {value}")
    if value <= 0:
        raise RowRejected(f"quantity must be positive, got {value}")
    return int(value)


def read(
    source: Iterable[str] | str | Path,
    *,
    format_id: str,
    header: tuple[str, ...],
    parse_row: Callable[[dict[str, str]], Fill],
    not_a_trade: Callable[[dict[str, str]], bool] | None = None,
) -> ParseResult:
    """Read CSV lines from the header down into fills. Raises ``ValueError`` on another header.

    A line ``not_a_trade`` names is recorded as a rejection with the reason
    :data:`NOT_A_TRADE`, before its width is checked (a note under the table is one cell);
    the import sets it aside with that reason."""
    lines = lines_of(source)
    if not lines:
        raise ValueError("empty file: no header row")
    reader = csv.reader(lines)
    found = tuple(h.strip().lstrip("﻿") for h in next(reader))
    if found != header:
        raise ValueError(
            f"header does not match {format_id}\n  expected: {header}\n  found:    {found}"
        )

    fills: list[Fill] = []
    rejected: list[Rejection] = []
    rows_in = 0
    for offset, values in enumerate(reader, start=2):
        if not any(v.strip() for v in values):
            continue
        rows_in += 1
        raw = ",".join(values)
        if not_a_trade is not None and not_a_trade(dict(zip(header, values, strict=False))):
            rejected.append(Rejection(offset, NOT_A_TRADE, raw))
            continue
        if len(values) != len(header):
            rejected.append(
                Rejection(offset, f"expected {len(header)} columns, found {len(values)}", raw)
            )
            continue
        try:
            fills.append(parse_row(dict(zip(header, values, strict=True))))
        except RowRejected as exc:
            rejected.append(Rejection(offset, str(exc), raw))
        # As Dhan's: an unforeseen failure becomes a recorded rejection, never a lost row.
        except Exception as exc:  # noqa: BLE001
            rejected.append(Rejection(offset, f"{type(exc).__name__}: {exc}", raw))

    fills.sort(key=lambda f: (f.ts, f.contract_key, f.side.value))
    return ParseResult(
        format_id=format_id, rows_in=rows_in, fills=fills, rejected=rejected, fees_available=False
    )
