"""Adapter selection, the format check, and the three outcomes (PRD 5.3).

**Selection is by exact header match.** A near-miss is a different export, not a bad
row. Treating it as a bad file produces a rejection naming the export we need;
treating it as rows would produce a screen full of parse errors that tells the trader
nothing he can act on.

**The format check runs before parsing**, because the highest-yield validation in the
product is telling someone his file is the wrong one. Of the first five histories
collected, three were unusable: two P&L statements with no prices or quantities, one
with dates but no times. Without an adapter there is nothing to parse with, so the
check reads the header for the three concepts a trade-level export must carry. It is
deliberately crude: it can only ever produce a rejection, never an acceptance.

**Three outcomes, never a fourth** (PRD 5.3), with the precedence from
definitions_v1.md section 4: exclusions beat partial fields, a clean file is
ACCEPTED_WITH_EXCLUSIONS with a count of zero, and rows with zero parsable fills
cannot proceed.
"""

from __future__ import annotations

import csv
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from services.production.ctr.adapters import (
    angelone_trades,
    dhan_global,
    dhan_tradebook,
    filemap,
    fyers_tradebook,
    groww_orders,
    upstox_trades,
    zerodha_tradebook,
)
from services.production.ctr.adapters.base import ParseResult
from services.production.ctr.intake import workbook
from services.shared.schemas import scope_v1 as s

ADAPTER_DIR = Path(__file__).resolve().parents[1] / "adapters"

_TIME_HINTS = ("time", "timestamp", "trade time", "order time")
_PRICE_HINTS = ("price", "rate", "trade price")
_QUANTITY_HINTS = ("quantity", "qty", "lot", "quantity/lot")


@dataclass(frozen=True)
class Adapter:
    """One broker format: how to recognise it, how to parse it, what to say."""

    adapter_id: str
    header: tuple[str, ...]
    filemap_path: Path
    parse: Callable[..., ParseResult]
    """The adapter's reader: CSV lines from its header down -> :class:`ParseResult`."""
    not_a_trade: Callable[[dict[str, str]], bool] | None = None
    """A line under the header that is the broker's own note or entry, never a trade. It
    is counted, and set aside with the reason ``table.NOT_A_TRADE`` (the import check counts
    it among the rows set aside, and says how many are not trades), never read as a fill.
    Given the line's cells by the header's names."""
    period_key: Callable[[dict[str, str]], str | None] | None = None
    """The trading day (and segment) a row belongs to, where the broker gives one file per
    period. A file of the record stays unless the new file holds every day it holds
    (``pipeline.files_kept``); files kept are read together, each line once."""
    other_headers: tuple[tuple[str, ...], ...] = ()
    """The same export under another header the public record shows for it. A file under
    one is read as if under ``header``: each of its columns renamed by ``renames`` (or kept
    by its own name), and a column ``header`` has no place for left out."""
    renames: tuple[tuple[str, str], ...] = ()
    also_headers: tuple[tuple[str, ...], ...] = ()
    """Other headers the same reader takes, for a broker whose downloads differ by segment
    (Zerodha's equity file has no expiry column). Files of either are read together."""
    row_ids: Callable[[list[str]], list[str | None]] | None = None
    """Each data row's own trade id, for a format that carries one: a
    repeat is then provably the same trade, and files that overlap make one record."""

    def file_map(self) -> filemap.FileMap:
        return filemap.load(self.filemap_path)


ADAPTERS: tuple[Adapter, ...] = (
    Adapter(
        adapter_id=dhan_tradebook.FORMAT_ID,
        header=dhan_tradebook.HEADER,
        filemap_path=ADAPTER_DIR / "dhan_filemap.yaml",
        parse=dhan_tradebook.parse,
    ),
    Adapter(
        adapter_id=dhan_global.FORMAT_ID,
        header=dhan_global.HEADER,
        filemap_path=ADAPTER_DIR / "dhan_global_filemap.yaml",
        parse=dhan_global.parse,
        not_a_trade=dhan_global.not_a_trade,
        row_ids=dhan_global.row_ids,
    ),
    Adapter(
        adapter_id=groww_orders.FORMAT_ID,
        header=groww_orders.HEADER,
        filemap_path=ADAPTER_DIR / "groww_filemap.yaml",
        parse=groww_orders.parse,
    ),
    Adapter(
        adapter_id=zerodha_tradebook.FORMAT_ID,
        header=zerodha_tradebook.HEADER,
        filemap_path=ADAPTER_DIR / "zerodha_filemap.yaml",
        parse=zerodha_tradebook.parse,
        also_headers=(zerodha_tradebook.EQUITY_HEADER,),
        row_ids=zerodha_tradebook.row_ids,
    ),
    Adapter(
        adapter_id=upstox_trades.FORMAT_ID,
        header=upstox_trades.HEADER,
        filemap_path=ADAPTER_DIR / "upstox_filemap.yaml",
        parse=upstox_trades.parse,
        not_a_trade=upstox_trades.not_a_trade,
        period_key=upstox_trades.period_key,
    ),
    Adapter(
        adapter_id=angelone_trades.FORMAT_ID,
        header=angelone_trades.HEADER,
        filemap_path=ADAPTER_DIR / "angelone_filemap.yaml",
        parse=angelone_trades.parse,
        not_a_trade=angelone_trades.not_a_trade,
        period_key=angelone_trades.period_key,
    ),
    Adapter(
        adapter_id=fyers_tradebook.FORMAT_ID,
        header=fyers_tradebook.HEADER,
        filemap_path=ADAPTER_DIR / "fyers_filemap.yaml",
        parse=fyers_tradebook.parse,
        not_a_trade=fyers_tradebook.not_a_trade,
        period_key=fyers_tradebook.period_key,
        other_headers=(fyers_tradebook.OBSERVED_HEADER,),
        renames=fyers_tradebook.RENAMES,
    ),
)

PDF = "a PDF"
# New words, pending D9: a PDF is refused, saying to choose XLSX.
PDF_REFUSAL = (
    "This is a PDF, and Scope can't read a PDF. Download the same report again and "
    "choose XLSX (or CSV) instead."
)

DHAN_PNL = "Dhan's profit-and-loss report"
# D9-signed by rikk, 19 Dec 2026, on TICKET-1301 (the comment ids are in its test).
DHAN_PNL_REFUSAL = (
    "This is Dhan's profit-and-loss report: one row for each instrument, not a list of your "
    "trades. Download Global Transactions instead, from Statements & Reports, then Equity & "
    "F&O, and upload that."
)
DHAN_PNL_COLUMNS = frozenset({"Scrip Name", "Realised P&L", "Unrealised P&L"})
"""Columns only Dhan's P&L report has together. Its header sits under a preamble of the
account holder's details, so it is looked for on every line near the top."""


def readable_brokers() -> tuple[str, ...]:
    """The brokers whose file Scope reads, by their own names, in the registry's order: one
    per verified file map. The upload page and the door say this list, so a new reader joins
    it by being added here and verified, with no page to edit."""
    names: list[str] = []
    for a in ADAPTERS:
        fm = a.file_map()
        if fm.verified and fm.broker not in names:
            names.append(fm.broker)
    return tuple(names)


def headers() -> tuple[tuple[str, ...], ...]:
    """Every header an adapter is selected by, for finding one under a preamble."""
    return tuple(h for a in ADAPTERS for h in (a.header, *a.other_headers, *a.also_headers))


@dataclass(frozen=True)
class FormatDecision:
    """What the format check concluded, before a single row is parsed."""

    outcome: s.ImportOutcome | None
    adapter_id: str | None = None
    looks_like: str = "a file we do not recognise"
    missing: str = ""


def _header_of(text: str) -> tuple[str, ...]:
    first = text.splitlines()[0] if text.splitlines() else ""
    return tuple(h.strip().lstrip("\ufeff") for h in first.split(","))


def adapter_for(adapter_id: str) -> Adapter | None:
    """The adapter an import recorded, by id.

    ``select_adapter`` matches a file being read; this answers for a file already
    read, which is what anything downstream of an import needs.
    """
    for adapter in ADAPTERS:
        if adapter.adapter_id == adapter_id:
            return adapter
    return None


def select_adapter(text: str) -> Adapter | None:
    """The adapter whose header matches exactly, or none."""
    header = _header_of(text)
    for adapter in ADAPTERS:
        if header == adapter.header or header in (*adapter.other_headers, *adapter.also_headers):
            return adapter
    return None


def _is_dhan_pnl(text: str) -> bool:
    """A Dhan P&L report: its header, on any line near the top. Never a value is read."""
    for line in text.splitlines()[: workbook.PREAMBLE_LIMIT]:
        try:
            cells = next(csv.reader([line]), [])
        except csv.Error:
            continue
        if DHAN_PNL_COLUMNS <= {c.strip().lstrip("\ufeff") for c in cells}:
            return True
    return False


def _describe(header: tuple[str, ...]) -> str:
    joined = " ".join(h.lower() for h in header)
    if "p&l" in joined or "profit" in joined:
        return "a profit-and-loss statement"
    if "capital gain" in joined or "tax" in joined:
        return "a tax statement"
    if "ledger" in joined or "narration" in joined:
        return "a funds ledger"
    return "a file we do not recognise"


def _first_missing(header: tuple[str, ...]) -> str:
    """Which required concept the header lacks. Prices first: it is the clearest."""
    lowered = [h.lower() for h in header]

    def has(hints: tuple[str, ...]) -> bool:
        return any(any(hint in column for hint in hints) for column in lowered)

    if not has(_PRICE_HINTS):
        return "prices"
    if not has(_QUANTITY_HINTS):
        return "quantities"
    if not has(_TIME_HINTS):
        return "time of day"
    return ""


def check_format(text: str) -> FormatDecision:
    """Decide before parsing whether this file can proceed at all."""
    adapter = select_adapter(text)
    if adapter is not None:
        return FormatDecision(outcome=None, adapter_id=adapter.adapter_id)
    if text.lstrip("\ufeff").startswith("%PDF-"):
        return FormatDecision(outcome=s.ImportOutcome.REJECTED, looks_like=PDF, missing="")
    if _is_dhan_pnl(text):
        return FormatDecision(outcome=s.ImportOutcome.REJECTED, looks_like=DHAN_PNL, missing="")

    header = _header_of(text)
    return FormatDecision(
        outcome=s.ImportOutcome.REJECTED,
        adapter_id=None,
        looks_like=_describe(header),
        missing=_first_missing(header) or "the trade-level detail we need",
    )


def decide_outcome(
    *, excluded_count: int, missing_fields: list[str], parsed_count: int | None = None
) -> s.ImportOutcome:
    """The outcome of an import that got past the format check.

    ``parsed_count`` of zero means the file had rows but none became a fill, which
    cannot proceed however the rows failed (definitions_v1.md section 4).
    """
    if parsed_count == 0:
        return s.ImportOutcome.REJECTED
    if excluded_count > 0:
        return s.ImportOutcome.ACCEPTED_WITH_EXCLUSIONS
    if missing_fields:
        return s.ImportOutcome.ACCEPTED_PARTIAL_FIELDS
    return s.ImportOutcome.ACCEPTED_WITH_EXCLUSIONS


def rejection_for(decision: FormatDecision, adapter: Adapter | None = None) -> str:
    """The sentence the trader reads, built from the broker's own file map.

    Falls back to a broker-neutral sentence when no adapter matched, because naming
    one broker's export to a trader who uses another is worse than naming none.
    """
    if decision.looks_like == PDF:
        return PDF_REFUSAL
    if decision.looks_like == DHAN_PNL:
        return DHAN_PNL_REFUSAL
    if adapter is None:
        return (
            f"This looks like {decision.looks_like}, and it has no {decision.missing}. "
            "We need the trade-level export: every executed trade, with the time of "
            "day, the price and the quantity."
        )
    return filemap.rejection_text(
        adapter.file_map(), looks_like=decision.looks_like, missing=decision.missing
    )
