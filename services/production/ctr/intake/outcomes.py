"""Adapter selection, the format check, and the three outcomes (PRD 5.3).

**Selection is exact and deterministic.** Dhan's and Groww's readers are chosen by their
exact header. A broker read from a map (``read_map``) is chosen when the file's header, its
names normalised, holds every column the map requires, in any order and among others. A file
two adapters both match is refused, naming both: selection is never a coin toss, and a repo
test keeps any map's required columns from matching another broker's own file. A near-miss is
a different export, not a bad row. Treating it as a bad file produces a rejection naming the
export we need; treating it as rows would produce a screen full of parse errors that tells the
trader nothing he can act on.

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
import io
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import object_session

from services.production.ctr.adapters import (
    columns,
    dhan_global,
    dhan_joined,
    dhan_tradebook,
    filemap,
    groww_orders,
    units,
)
from services.production.ctr.adapters import read_map as rmap
from services.production.ctr.adapters.base import ParseResult
from services.production.ctr.intake import workbook
from services.production.db import models as m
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
    also_headers: tuple[tuple[str, ...], ...] = ()
    """Other headers the same reader takes as its own, for a broker whose downloads differ by
    segment (Zerodha's equity file has no expiry column). Files of either are read together."""
    row_ids: Callable[[list[str]], list[str | None]] | None = None
    """Each data row's own trade id, for a format that carries one: a
    repeat is then provably the same trade, and files that overlap make one record."""
    read_map: rmap.ReadMap | None = None
    """The broker's declared map, for a broker read by the generic reader (``columns``); None
    for a reader written by hand, chosen by its exact header."""
    unit: units.Unit = units.TRADE
    """What one line of a record read by it counts (``units``): a trade, unless it says not."""
    own_map: filemap.FileMap | None = None
    """The map itself, where it is not a file (a trader's confirmed columns)."""
    confirmed: bool = False
    """A trader's confirmed columns (``intake.confirmed``), not a broker's reader. Never in
    :data:`ADAPTERS`, so no other file is chosen by it: it reads only the files it was
    confirmed for, and prices no charges."""

    def file_map(self) -> filemap.FileMap:
        return self.own_map if self.own_map is not None else filemap.load(self.filemap_path)

    def matches(self, found: tuple[str, ...]) -> bool:
        """Whether a header (its cells stripped) is this adapter's file."""
        if self.read_map is None:
            return found == self.header or found in self.also_headers
        return rmap.matches(self.read_map, found)


def _mapped(name: str) -> Adapter:
    """A broker read from its map: the map is loaded, and checked, here, at start-up."""
    path = ADAPTER_DIR / f"{name}_filemap.yaml"
    rm = filemap.load(path).read
    if rm is None:
        raise filemap.InvalidFileMap(f"{path.name}: read: missing")
    return read_by(rm, path)


def read_by(
    rm: rmap.ReadMap, path: Path, own_map: filemap.FileMap | None = None, confirmed: bool = False
) -> Adapter:
    """The adapter that reads a map's files with the one generic reader (``columns``)."""
    return Adapter(
        adapter_id=rm.adapter_id,
        header=rm.header.columns,
        filemap_path=path,
        parse=lambda source, *, trader_id, raw_hash: columns.parse(
            rm, source, trader_id=trader_id, raw_hash=raw_hash
        ),
        not_a_trade=(lambda row: columns.not_a_trade(rm, row)) if rm.not_a_trade else None,
        period_key=(lambda row: columns.period_key(rm, row)) if rm.overlap else None,
        also_headers=(rm.header.required,) if rm.header.optional else (),
        row_ids=(lambda lines: columns.row_ids(rm, lines)) if rm.trade_id else None,
        read_map=rm,
        own_map=own_map,
        confirmed=confirmed,
    )


MAPPED = ("zerodha", "upstox", "angelone", "fyers")
"""The brokers read from their maps, in the registry's order (the order readable_brokers
names them in)."""

ADAPTERS: tuple[Adapter, ...] = (
    Adapter(
        adapter_id=dhan_tradebook.FORMAT_ID,
        header=dhan_tradebook.HEADER,
        filemap_path=ADAPTER_DIR / "dhan_filemap.yaml",
        parse=dhan_tradebook.parse,
        # a connection's fetch: the export's columns, then each trade's own charges
        also_headers=(dhan_tradebook.CHARGED_HEADER,),
    ),
    Adapter(
        adapter_id=dhan_global.FORMAT_ID,
        header=dhan_global.HEADER,
        filemap_path=ADAPTER_DIR / "dhan_global_filemap.yaml",
        parse=dhan_global.parse,
        not_a_trade=dhan_global.not_a_trade,
        row_ids=dhan_global.row_ids,
        unit=units.CONTRACT_DAY,  # one line per contract per day, its trades added together
    ),
    Adapter(
        # Both Dhan files read as one record: only ``pipeline.combine`` writes this heading.
        adapter_id=dhan_joined.FORMAT_ID,
        header=dhan_joined.HEADER,
        filemap_path=ADAPTER_DIR / "dhan_joined_filemap.yaml",
        parse=dhan_joined.parse,
        row_ids=dhan_joined.row_ids,
    ),
    Adapter(
        adapter_id=groww_orders.FORMAT_ID,
        header=groww_orders.HEADER,
        filemap_path=ADAPTER_DIR / "groww_filemap.yaml",
        parse=groww_orders.parse,
    ),
    *(_mapped(name) for name in MAPPED),
)

PDF = "a PDF"
# New words, pending D9: a PDF is refused, saying to choose XLSX.
PDF_REFUSAL = (
    "This is a PDF, and Scope can't read a PDF. Download the same report again and "
    "choose XLSX (or CSV) instead."
)
AMBIGUOUS = "a file two brokers' layouts both fit"
HOLDINGS = "a holdings statement"
CONTRACT_NOTE = "a contract note"
REPORTS = frozenset(
    {
        "a profit-and-loss statement",
        "a tax statement",
        "a funds ledger",
        HOLDINGS,
        CONTRACT_NOTE,
    }
)
"""A broker's report that is no list of trades: named as what it is, and refused."""
REPORT_TAIL = "It isn't a tradebook: export the tradebook from your broker instead."
"""Said after a report is named (D9-signed on the upload tab's ticket, 20 Dec 2026)."""


def ambiguous_refusal(brokers: tuple[str, ...]) -> str:
    """New words, pending D9: a file whose columns fit two brokers' files is not guessed at."""
    named = " and ".join(brokers)
    return (
        f"This file has the columns of more than one broker's trade file ({named}), so Scope "
        "can't tell which it is, and doesn't guess. Download the trade file again from your "
        "broker and add that."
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
    per verified file map. The upload page's "Works with" says this list, so a new reader joins
    it by being added here and verified, with no page to edit."""
    names: list[str] = []
    for a in ADAPTERS:
        fm = a.file_map()
        if fm.verified and fm.broker not in names:
            names.append(fm.broker)
    return tuple(names)


INDIA = ZoneInfo("Asia/Kolkata")
"""The zone a trade's day is read in, as every page reads it."""


def unit_of(record: m.Import | str | None) -> units.Unit:
    """What a record counts: decided here once, for every page. Given the record (its import),
    from its days (``units.of_days``): a day with a side that has no time came from a day-level
    file, whichever reader's name the record carries (a Dhan sync's record too). Given only a
    reader's id, or a record with no trades yet, it is that reader's own unit."""
    adapter_id = record if record is None or isinstance(record, str) else record.adapter_id
    if isinstance(record, m.Import):
        days = _days_of(record)
        if days is not None:
            return units.of_days(*days)
    for a in ADAPTERS:
        if a.adapter_id == adapter_id:
            return a.unit
    return units.TRADE


def _days_of(imp: m.Import) -> tuple[int, int] | None:
    """How many of a stored record's days are day-level, and how many days it has: each trade's
    open and close day in India, a day being day-level when a side on it has no time
    (``metrics.timeless``, the one rule every page reads). None with no trades to read."""
    from services.production.mirror import metrics as mx  # metrics imports nothing of intake

    sess = object_session(imp)
    if sess is None:
        return None
    every: set[date] = set()
    day_level: set[date] = set()
    sides = sess.execute(select(m.Trip.entry_ts, m.Trip.exit_ts).where(m.Trip.import_id == imp.id))
    for entry, exit_ in sides:
        for moment in (entry, exit_):
            if moment is None:
                continue
            day = moment.astimezone(INDIA).date()
            every.add(day)
            if mx.timeless(moment):
                day_level.add(day)
    return (len(day_level), len(every)) if every else None


def checked_reader_takes(header: tuple[str, ...]) -> bool:
    """Whether a checked reader (a verified map) takes a file under this header: the one
    adapter its column names choose is verified. The same choice a file's reading makes
    (``pipeline.reader_of``), so a reader that lands for a broker but reads another of its
    exports does not count."""
    line = io.StringIO()
    csv.writer(line).writerow(header)
    found = select_adapter(line.getvalue())
    return found is not None and not found.confirmed and found.file_map().verified


def is_header(cells: tuple[str, ...]) -> bool:
    """Whether a row (its cells stripped) is a header some adapter is selected by, for finding
    one under a preamble."""
    return any(a.matches(cells) for a in ADAPTERS)


@dataclass(frozen=True)
class FormatDecision:
    """What the format check concluded, before a single row is parsed."""

    outcome: s.ImportOutcome | None
    adapter_id: str | None = None
    looks_like: str = "a file we do not recognise"
    missing: str = ""
    brokers: tuple[str, ...] = ()
    """The brokers whose files it fits, where it fits more than one."""


def _header_of(text: str) -> tuple[str, ...]:
    first = text.splitlines()[0] if text.splitlines() else ""
    return tuple(h.strip().lstrip("\ufeff") for h in first.split(","))


def header_cells(text: str) -> tuple[str, ...]:
    """The first line's cells, read as CSV, stripped: the header a reader is chosen by."""
    return _cells_of(text)


def describe(header: tuple[str, ...]) -> str:
    """What a file's column names say it is: a P&L statement, a tax statement, a ledger, or a
    file we do not recognise."""
    return _describe(header)


def first_missing(header: tuple[str, ...]) -> str:
    """Which of prices, quantities and time of day the column names lack, or ''."""
    return _first_missing(header)


def _cells_of(text: str) -> tuple[str, ...]:
    """The first line's cells, read as CSV (a broker may quote a name), stripped."""
    first = text.splitlines()[0] if text.splitlines() else ""
    try:
        cells = next(csv.reader([first]), [])
    except csv.Error:
        return _header_of(text)
    return tuple(c.strip().lstrip("\ufeff") for c in cells)


def adapter_for(adapter_id: str) -> Adapter | None:
    """The adapter an import recorded, by id.

    ``select_adapter`` matches a file being read; this answers for a file already
    read, which is what anything downstream of an import needs.
    """
    for adapter in ADAPTERS:
        if adapter.adapter_id == adapter_id:
            return adapter
    return None


def matching_adapters(text: str) -> list[Adapter]:
    """Every adapter whose file this is, by its first line: one, or none, or (refused) more."""
    exact = _header_of(text)
    cells = _cells_of(text)
    return [a for a in ADAPTERS if a.matches(exact if a.read_map is None else cells)]


def select_adapter(text: str) -> Adapter | None:
    """The one adapter whose file this is; none when no adapter matches, or more than one."""
    found = matching_adapters(text)
    return found[0] if len(found) == 1 else None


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
    # A contract note's title names its tax invoice, and a holdings statement carries a P&L
    # column, so both are asked before the P&L and the tax statement.
    if "contract note" in joined:
        return CONTRACT_NOTE
    # Whole columns only, so a P&L file's "Holding period" column is not named a holdings
    # statement (review 20 Dec).
    columns = {h.strip().lower() for h in header}
    if columns & {"holding", "holdings", "cur. val", "current value"}:
        return HOLDINGS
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
    found = matching_adapters(text)
    if len(found) == 1:
        return FormatDecision(outcome=None, adapter_id=found[0].adapter_id)
    if found:
        brokers = tuple(a.file_map().broker for a in found)
        return FormatDecision(
            outcome=s.ImportOutcome.REJECTED, looks_like=AMBIGUOUS, brokers=brokers
        )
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
    if decision.looks_like == AMBIGUOUS:
        return ambiguous_refusal(decision.brokers)
    if decision.looks_like in REPORTS:
        return (
            f"This looks like {decision.looks_like}, and it has no {decision.missing}. "
            f"{REPORT_TAIL}"
        )
    if adapter is None:
        return (
            f"This looks like {decision.looks_like}, and it has no {decision.missing}. "
            "We need the trade-level export: every executed trade, with the time of "
            "day, the price and the quantity."
        )
    return filemap.rejection_text(
        adapter.file_map(), looks_like=decision.looks_like, missing=decision.missing
    )
