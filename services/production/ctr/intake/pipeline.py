"""The import pipeline, as a pure decision (PRD 5.2-5.4, 9).

``plan_import`` takes the file's text and what already exists, and returns everything
that should happen: the outcome, every row with its status and flag, the day diffs,
the reconstruction, and the versions that produced it. It touches no database and no
disk.

Why a plan rather than a procedure: methodology Rule 2 wants every transformation to
be a pure function of its versioned inputs. A function that reads a file, writes rows
and returns nothing cannot be compared with itself, so reproducibility becomes a
database crawl. ``ImportPlan.digest()`` is the comparison instead -- a content hash
over everything decision-relevant, and over nothing that moves with the clock.

Persistence writes the plan; it decides nothing.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal
from typing import cast

from services.production.charges import brokerage as brokerage_presets
from services.production.charges import compute as charges
from services.production.charges import rates
from services.production.ctr import reconstruct as rc
from services.production.ctr.adapters import dhan_joined, filemap, table
from services.production.ctr.adapters import read_map as rmap
from services.production.ctr.intake import confirmed as cf
from services.production.ctr.intake import day_versions as dv
from services.production.ctr.intake import duplicates as dup
from services.production.ctr.intake import outcomes as oc
from services.production.ctr.intake import workbook
from services.production.ctr.profiles import registry as profiles
from services.shared.positions import Position, group_positions
from services.shared.schemas import scope_v1 as s
from services.shared.schemas.ctr_v1 import Fill, RoundTrip, Segment
from services.shared.schemas.ctr_v2 import RiskUnitSource as RiskUnitSourceV2
from services.shared.schemas.ctr_v2 import RoundTrip as RoundTripV2

SET_ASIDE = frozenset({table.NOT_A_TRADE, dhan_joined.COVERED})
"""The reasons a row is set aside with, counted and kept but never read as a trade: the
broker's own line, and a Global row on a day Dhan's trade-level file covers."""

PROFILE_DIR = oc.ADAPTER_DIR.parent / "profiles"


def text_of(content: bytes, reader: oc.Adapter | None = None) -> str:
    """An upload's bytes as the text ``plan_import`` reads (TICKET-895).

    A CSV is decoded as it always was. A workbook (Groww) becomes CSV from its header
    down, leaving its preamble's name and client code behind. A file that claims to be
    a workbook and is not one comes back decoded as it is, and the format check
    rejects it like any file we do not recognise. ``reader`` is the trader's confirmed
    columns (``intake.confirmed``), where his file is read from them: its header is found
    the same way, under any preamble.
    """
    is_header = oc.is_header
    if reader is not None:
        confirmed = reader

        def is_header(cells: tuple[str, ...]) -> bool:
            return oc.is_header(cells) or confirmed.matches(cells)

    try:
        return _trade_lines(workbook.text_of(content, is_header), reader)
    except workbook.UnreadableWorkbook:
        return content.decode("utf-8-sig", errors="replace")


def reader_of(text: str, reader: oc.Adapter | None = None) -> oc.Adapter | None:
    """The adapter that reads this text. A checked reader (a verified map) chosen by the
    header comes first, always: when one lands for a broker, its files are read by it. Then
    the trader's confirmed columns, where given and the header holds them. Otherwise the
    registry's choice, as for every upload."""
    found = oc.select_adapter(text)
    if reader is None or (found is not None and found.file_map().verified):
        return found
    return reader if reader.matches(oc.header_cells(text)) else found


def _cells(line: str) -> list[str]:
    return next(csv.reader([line]), [])


def _row(header: tuple[str, ...] | list[str], line: str) -> dict[str, str]:
    return dict(zip(header, _cells(line), strict=False))


def _trade_lines(text: str, reader: oc.Adapter | None = None) -> str:
    """The text as its reader reads it: under the reader's own header. Every line stays,
    the broker's own lines that are not trades too: the reader counts those and sets them
    aside with their reason (``table.NOT_A_TRADE``). A file under its reader's own header
    comes back unchanged, byte for byte.

    A broker read from a map is chosen by its columns' names, in any order and among others
    (``read_map``); its file is written here under the map's own header, its columns in the
    map's order, a column the map has no place for left out. That is the text every row's
    raw line is kept in, so a row reads the same whichever order the broker wrote it in.
    The trader's confirmed columns are written so too: only the columns he confirmed are kept."""
    adapter = reader_of(text, reader)
    if adapter is None or adapter.read_map is None:
        return text
    lines = text.splitlines()
    found = tuple(c.strip().lstrip("\ufeff") for c in _cells(lines[0]))
    named = rmap.resolve(adapter.read_map, found)
    have = {c for c in named if c is not None}
    # The map's own columns this file has, in the map's order; an optional one it lacks is
    # left out, so a header the reader takes as its own (Zerodha's equity file) stands.
    header = tuple(c for c in adapter.read_map.header.columns if c in have)
    if found == header:
        return text
    at = [named.index(c) for c in header]
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(header)
    for line in lines[1:]:
        cells = _cells(line)
        writer.writerow([cells[i] if i < len(cells) else "" for i in at])
    return out.getvalue()


SHARES, DERIVATIVES = "shares", "F&O"


def _fills_of(text: str, reader: oc.Adapter | None = None) -> list[Fill]:
    """A file's readable fills, read and not kept. Empty for a file we can't read."""
    adapter = reader_of(text, reader)
    if adapter is None:
        return []
    return list(adapter.parse(text.splitlines(), trader_id="kinds", raw_hash="0" * 64).fills)


def days_in(text: str, reader: oc.Adapter | None = None) -> tuple[date, date] | None:
    """The first and last day a file's readable trades fall on; None for a file we can't read."""
    days = [f.ts.date() for f in _fills_of(text, reader)]
    return (min(days), max(days)) if days else None


def kinds_in(text: str, reader: oc.Adapter | None = None) -> frozenset[str]:
    """What a file's readable rows hold: shares, F&O, or both. Empty for a file we can't read."""
    adapter = reader_of(text, reader)
    if adapter is None:
        return frozenset()
    parsed = adapter.parse(
        text.splitlines(), trader_id="kinds", raw_hash="0" * 64
    )  # read, not kept
    return frozenset(SHARES if f.segment is Segment.EQ else DERIVATIVES for f in parsed.fills)


def closes_needed(text: str, reader: oc.Adapter | None = None) -> set[tuple[str, date]]:
    """Which underlyings' closes could settle an option this file held to expiry,
    so a caller reads just those from what it has stored. Empty for a file we can't read."""
    adapter = reader_of(text, reader)
    if adapter is None:
        return set()
    parsed = adapter.parse(text.splitlines(), trader_id="closes", raw_hash="0" * 64)
    return rc.closes_needed(parsed.fills)


def files_kept(record: list[str], new: str, reader: oc.Adapter | None = None) -> list[int]:
    """Which of the record's files a new upload is read together with (TICKET-926).

    Groww gives stocks and F&O as two downloads under one header, so a trader's record can
    need both. A file of the record stays when it is the same broker's format and holds
    nothing of the kinds the new file holds, or when its trades fall on days wholly before
    or after the new file's (a broker that limits the dates gives one file per year, and an
    earlier year is never a newer download of a later one). Anything it shares a kind and a
    span of days with, the new file replaces, as a newer download of the same thing. A file
    of another format, or a new file with nothing readable, replaces the whole record, which
    is what happened before. ``reader`` is the trader's confirmed columns, where the new
    file is read from them: a file of the record read from the same stays by the same rules.
    """
    joined = _dhan_files_kept(record, new)
    if joined is not None:
        return joined
    adapter = reader_of(new, reader)
    new_kinds = kinds_in(new, reader)
    new_days = days_in(new, reader)
    if adapter is None or not new_kinds or new_days is None:
        return []
    if adapter.row_ids is not None:
        return _kept_by_trade_id(adapter.adapter_id, adapter.row_ids, record, new)
    if adapter.period_key is not None:
        return _kept_by_period(adapter, record, new, reader)
    kept: list[int] = []
    for at, text in enumerate(record):
        other = reader_of(text, reader)
        if other is None or other.adapter_id != adapter.adapter_id:
            return []
        kinds = kinds_in(text, reader)
        days = days_in(text, reader)
        apart = days is not None and (days[1] < new_days[0] or days[0] > new_days[1])
        if kinds and (not kinds & new_kinds or apart):
            kept.append(at)
    return kept


def _dhan_parts(text: str) -> dict[str, str] | None:
    """A file's text by Dhan format, where it is one of Dhan's two files or both joined;
    None for anything else."""
    adapter = oc.select_adapter(text)
    if adapter is None:
        return None
    if adapter.adapter_id == dhan_joined.FORMAT_ID:
        return dhan_joined.split(text)
    if adapter.adapter_id in dhan_joined.FORMATS:
        return {adapter.adapter_id: text}
    return None


def _dhan_files_kept(record: list[str], new: str) -> list[int] | None:
    """Dhan's two files make one record (``dhan_joined``): a file of the other Dhan format
    always stays, and among files of one format the usual rule decides. None where this is not
    a record of Dhan files of both formats, which ``files_kept`` then decides as before."""
    new_parts = _dhan_parts(new)
    if new_parts is None or not record:
        return None
    parts = [_dhan_parts(text) for text in record]
    if any(p is None for p in parts):
        return None
    formats = set(new_parts).union(*(cast(dict, p) for p in parts))
    if len(formats) < 2:
        return None
    kept: list[int] = []
    for fmt in dhan_joined.FORMATS:
        at = [i for i, p in enumerate(parts) if fmt in cast(dict, p)]
        if not at:
            continue
        if fmt in new_parts:
            stays = files_kept([cast(dict, parts[i])[fmt] for i in at], new_parts[fmt])
            kept.extend(at[j] for j in stays)
        else:
            kept.extend(at)
    return sorted(set(kept))


def _kept_by_trade_id(
    adapter_id: str,
    row_ids: Callable[[list[str]], list[str | None]],
    record: list[str],
    new: str,
) -> list[int]:
    """For a format whose rows carry trade ids (Zerodha's): a file of the record stays
    unless every trade in it is in the new file. A broker that gives a year and a segment
    per download needs them all read together; a re-download that covers a file replaces
    it, and a partial overlap is left to the duplicate tiers, which exclude the repeats."""
    new_ids = {i for i in row_ids(new.splitlines()) if i}
    kept: list[int] = []
    for at, text in enumerate(record):
        other = oc.select_adapter(text)
        if other is None or other.adapter_id != adapter_id:
            return []
        if not {i for i in row_ids(text.splitlines()) if i} <= new_ids:
            kept.append(at)
    return kept


def _days_of(adapter: oc.Adapter, text: str) -> set[str]:
    """The trading days (and segments) a file's trade lines fall on, by its reader's
    ``period_key``; the broker's own lines that are not trades are left out."""
    assert adapter.period_key is not None
    keys: set[str] = set()
    for line in text.splitlines()[1:]:
        if not line.strip():
            continue
        row = _row(adapter.header, line)
        if adapter.not_a_trade is not None and adapter.not_a_trade(row):
            continue
        key = adapter.period_key(row)
        if key is not None:
            keys.add(key)
    return keys


def _kept_by_period(
    adapter: oc.Adapter, record: list[str], new: str, reader: oc.Adapter | None = None
) -> list[int]:
    """For a format the broker gives one file per period (Upstox, Angel One, Fyers): a file
    of the record stays unless every day it holds is in the new file, a newer download of
    the same thing. A file the new one only partly overlaps stays, so a day of it the new
    file does not hold never leaves the record; ``combine`` reads an overlap's lines once."""
    new_days = _days_of(adapter, new)
    kept: list[int] = []
    for at, text in enumerate(record):
        other = reader_of(text, reader)
        if other is None or other.adapter_id != adapter.adapter_id:
            return []
        if not _days_of(adapter, text) <= new_days:
            kept.append(at)
    return kept


def combine(texts: list[str]) -> str:
    """Files of one format read as one: the header once, then each file's rows in turn.

    A row an earlier file already gave is not given again (two downloads that overlap hold
    the same trades): a line is taken from a file only as many more times as that file has it
    beyond the most any earlier file had. One file's own repeated lines are all kept, because
    within one export two identical rows can be two real fills (the duplicate check decides).
    A day split across two files (different trades in each) is read whole from both: lines
    are matched, never days.

    A format whose rows carry trade ids (Zerodha's) is the exception: every file's rows are
    given in turn, and the duplicate tier excludes a repeated trade id with its reason, so
    an overlap is counted and shown, and a CSV and a workbook of one trade are one trade.
    """
    if len(texts) == 1:
        return texts[0]
    dhan = [_dhan_parts(text) for text in texts]
    if all(p is not None for p in dhan):
        by_format: dict[str, list[str]] = {}
        for p in dhan:
            for fmt, part in cast(dict, p).items():
                by_format.setdefault(fmt, []).append(part)
        if len(by_format) > 1:
            trade, day_level = dhan_joined.FORMATS
            return dhan_joined.join(combine(by_format[trade]), combine(by_format[day_level]))
    bodies = [[line for line in text.splitlines()[1:] if line.strip()] for text in texts]
    lines = [texts[0].splitlines()[0]]
    adapter = oc.select_adapter(texts[0])
    if adapter is not None and adapter.row_ids is not None:
        for body in bodies:
            lines.extend(body)
        return "\n".join(lines) + "\n"
    most: dict[str, int] = {}
    for body in bodies:
        here: dict[str, int] = {}
        for line in body:
            here[line] = here.get(line, 0) + 1
            if here[line] > most.get(line, 0):
                lines.append(line)
        for line, n in here.items():
            most[line] = max(most.get(line, 0), n)
    return "\n".join(lines) + "\n"


@dataclass(frozen=True)
class ChargesInput:
    """What working out each trade's charges needs that is not in the file (TICKET-912).

    ``own_per_order`` is the trader's own brokerage per executed order; None reads his
    broker's published plan. ``as_of`` reads the rate table as it stood on a day; None
    reads it as shipped, and the import records which day that was, so the same file
    read later with the same inputs gives the same figures. ``statement_days`` are the
    day totals from his own charges file, which outrank ours (gate 6).
    """

    own_per_order: Decimal | None = None
    own_by_broker: dict[str, Decimal] = field(default_factory=dict)
    """His own brokerage per executed order, per broker: a broker's figure prices
    only that broker's trades. Where a broker has none, ``own_per_order`` then the plan."""
    own_declared_at: dict[str, str] = field(default_factory=dict)
    """When each of those figures was declared, as an ISO instant, for the provenance."""
    as_of: date | None = None
    statement_days: dict[str, Decimal] = field(default_factory=dict)


@dataclass(frozen=True)
class ImportContext:
    """What the pipeline needs to know that is not in the file.

    ``charges`` is None where the caller does not ask for charges to be worked out; the
    trips then carry only what the file says, as before TICKET-912.
    """

    trader_id: str
    source_account: str
    code_version: str
    existing_days: dict[str, int] = field(default_factory=dict)
    export_date: str | None = None
    export_date_source: str | None = None
    charges: ChargesInput | None = None
    closes: rc.Closes = field(default_factory=dict)
    """The underlyings' closes the caller holds, by (symbol, day), to settle an option held to
    expiry. Read from what is stored, never fetched for an upload."""
    reader: oc.Adapter | None = None
    """The trader's confirmed columns (``intake.confirmed``), where the file is from a broker
    with no checked reader. A checked reader that takes the file still comes first."""


@dataclass(frozen=True)
class PlannedRow:
    row_no: int
    raw_text: str
    status: str
    reason: str | None = None
    flag: s.RowFlag | None = None
    dup_group: str | None = None
    fill_id: str | None = None


@dataclass(frozen=True)
class ImportPlan:
    """Everything this upload should do. Nothing here has happened yet."""

    outcome: s.ImportOutcome
    rejection_text: str | None = None
    adapter_id: str | None = None
    adapter_version: str | None = None
    filemap_version: str | None = None
    profile_versions: dict[str, str] = field(default_factory=dict)
    code_version: str = ""
    reconstruction_version: str | None = None
    rows: tuple[PlannedRow, ...] = ()
    rows_in: int = 0
    rows_parsed: int = 0
    """The rows the record is built from. Set-aside and unreadable rows aren't among them."""
    rows_excluded: int = 0
    fees_available: bool = False
    missing_fields: tuple[str, ...] = ()
    instruments_without_profile: tuple[str, ...] = ()
    trips: tuple[RoundTrip, ...] = ()
    positions: tuple[Position, ...] = ()
    open_positions: int = 0
    held_unsettled: int = 0
    """Options held to expiry whose underlying's close was not held: counted, never open."""
    held_before: int = 0
    """Shares sold with no buy before them in the file, one per share: held before it starts."""
    skipped: tuple[str, ...] = ()
    day_diffs: tuple[dv.DayDiffResult, ...] = ()
    density_default_unit: str | None = None
    export_date: str | None = None
    export_date_source: str | None = None
    fees_source: str = "none"
    """Where the trips' charges came from: ``tradebook`` (the file carries them),
    ``calculated`` (worked out here, TICKET-912) or ``none`` (not worked out)."""
    trip_fees_source: tuple[str, ...] = ()
    """Per trip, in ``trips`` order: ``tradebook``, ``calculated``, ``statement`` (his day
    total shared across the day, ruled 14 Nov 2026 Q4), ``not_priced`` (the rate table
    doesn't reach it) or ``none``."""
    trips_not_priced: int = 0
    trip_not_priced_why: tuple[str | None, ...] = ()
    """Per trip, in ``trips`` order: why the pricing step could not price it
    (``compute.WHY``), None for every other source. Decided there, once, and stored with the
    trip, so no page infers it. Not in the digest: it follows from the trips and the rate
    table, as their sources do."""
    trip_fees_components: tuple[tuple[tuple[str, Decimal], ...], ...] = ()
    """Per trip, in ``trips`` order: what the charges were made of, by component, where they
    were calculated (TICKET-995); empty for every other source. Not in the digest: it is the
    total's breakdown, and the total already is."""
    trip_trading_days: tuple[str, ...] = ()
    """Per trip, in ``trips`` order: its trading day, the entry's date in the instrument
    profile's timezone (definitions_v1.md section 1). Worked out once, here, and stored as
    it is. Not in the digest: it follows from the trips and the profiles, and the day diffs
    that are in the digest are taken on the same days."""
    charges_provenance: str | None = None
    """JSON: the rate table's as-of day, the broker's plan and the day it was read, his own
    brokerage figure if he set one, and how orders were counted."""
    day_scales: tuple[tuple[str, str | None, str], ...] = ()
    """(trading day, our total that day or None, his total) for each day his own file covers."""

    def digest(self) -> str:
        """A content hash over what this plan decided.

        Covers the outcome, every row's status and flag, every trip's identity and
        money, and the day diffs. Excludes anything that moves with the clock, so the
        same file planned a year apart hashes the same (methodology Rule 4).
        """
        parts: list[str] = [
            self.outcome.value,
            self.rejection_text or "",
            self.adapter_id or "",
            self.adapter_version or "",
            self.filemap_version or "",
            ",".join(f"{k}={v}" for k, v in sorted(self.profile_versions.items())),
            f"{self.rows_in}/{self.rows_parsed}/{self.rows_excluded}",
            str(self.fees_available),
            ",".join(sorted(self.missing_fields)),
            self.density_default_unit or "",
            ",".join(self.instruments_without_profile),
        ]
        if self.charges_provenance is not None:
            # Only where charges were worked out (TICKET-912), so a plan without them hashes
            # byte for byte as it did before.
            parts += [self.fees_source, self.charges_provenance, ",".join(self.trip_fees_source)]
        parts.extend(
            f"{r.row_no}|{r.status}|{r.flag.value if r.flag else ''}|{r.dup_group or ''}"
            for r in self.rows
        )
        parts.extend(
            f"{t.trip_id}|{t.gross_pnl}|{t.fees}|{t.net_pnl}|{t.quantity}" for t in self.trips
        )
        parts.extend(
            f"{d.trading_day}|{d.rows_before}|{d.rows_after}|{d.diff.value}" for d in self.day_diffs
        )
        if self.held_unsettled:
            # Only where there is one, so every other plan hashes as before.
            parts.append(f"held unsettled {self.held_unsettled}")
        if self.held_before:  # the same: only where there is one
            parts.append(f"held before the file {self.held_before}")
        return hashlib.sha256("\x1f".join(parts).encode("utf-8")).hexdigest()


def _trading_day(
    trip: RoundTrip, profile_map: dict[tuple[str, str], profiles.InstrumentProfile]
) -> str:
    """The entry's calendar date in the instrument's own timezone.

    definitions_v1.md section 1. Indian exchanges share IST, so a trader on MCX and
    NSE gets one day; a US exchange's profile carries its own zone. With no profile
    the stored zone is used and the import records that no profile was found.
    """
    profile = profiles.lookup(profile_map, trip.exchange, trip.symbol, trip.segment)
    if profile is not None:
        return trip.entry_ts.astimezone(profile.timezone()).date().isoformat()
    return trip.entry_ts.date().isoformat()


def _fill_trading_day(
    fill: Fill, profile_map: dict[tuple[str, str], profiles.InstrumentProfile]
) -> str:
    """A fill's trading day, by the same rule as a trip's (definitions_v1.md s1)."""
    profile = profiles.lookup(profile_map, fill.exchange, fill.symbol, fill.segment)
    if profile is not None:
        return fill.ts.astimezone(profile.timezone()).date().isoformat()
    return fill.ts.date().isoformat()


def _density_default(trips: list[RoundTrip], days: list[str]) -> str:
    """PRD 2 and 7.2: the trading day unless the median eligible day is thin."""
    if not days:
        return s.JournalUnit.PER_N_TRIPS.value
    per_day: dict[str, int] = {}
    for day in days:
        per_day[day] = per_day.get(day, 0) + 1
    counts = sorted(per_day.values())
    median = counts[len(counts) // 2]
    return s.JournalUnit.DAY.value if median >= 2 else s.JournalUnit.PER_N_TRIPS.value


def out_of_date(imp, layout: tuple[str, ...] | None = None) -> bool:
    """Whether this code would read this stored import's file differently.

    Asks what reconstruction and the broker's file map say, never ``code_version``, which
    moves on every deploy. An import from before the version was stored has none, so it
    reads as out of date. Profile versions stay out of it: nothing stored comes from a
    profile's lot sizes, the pages read those live, so a new one needs no re-read.

    ``layout`` is the column names a reading made from his confirmed columns was read under
    (``confirmed.layout_of``); :func:`read_again_due` passes it.
    """
    if imp.reconstruction_version != rc.RECONSTRUCTION_VERSION:
        return True
    if cf.is_confirmed(imp.adapter_id):
        # Read from the columns he confirmed: out of date once a checked reader takes his
        # file, so it is read again by that reader and the record stops saying so. A checked
        # reader for his broker that does not take this export would read it from his columns
        # again and change nothing, so it is no reason to offer a read.
        return layout is not None and oc.checked_reader_takes(layout)
    adapter = oc.adapter_for(imp.adapter_id)
    return adapter is None or adapter.file_map().version != imp.adapter_version


def read_again_due(sess, imp) -> bool:
    """:func:`out_of_date`, asked with what the session holds about the reading: the column
    names a reading made from his confirmed columns was read under. The one check the
    read-again offer, the read-again route and the admin page ask."""
    return out_of_date(imp, layout=cf.layout_of(sess, imp))


def rebuilt_without_confirmed(imp) -> bool:
    """Whether this stored import's trips were built without the rows he confirmed."""
    return imp.reconstruction_version not in rc.BEFORE_CONFIRMED_ROWS_LEFT


def _orders(
    trip: RoundTrip, fills_by_id: dict[str, Fill], trips_per_fill: dict[str, int]
) -> tuple[charges.Orders | None, charges.Orders | None]:
    """The executed orders behind each side of a trip, where the file can say.

    Groww's export is one row per exchange order (``groww_orders``), so each side counts
    its own orders, and an order split across trips is shared between them. Dhan's has
    no order id: each side is one order, an approximation that understates brokerage when
    he placed more than one order to open or close (ruled 14 Nov 2026, Q2).
    """
    if trip.broker != "groww":
        return None, None
    opening = "BUY" if trip.direction.value == "LONG" else "SELL"
    entry: list[tuple[Decimal, Decimal]] = []
    exit_: list[tuple[Decimal, Decimal]] = []
    for fid in trip.fill_ids:
        fill = fills_by_id.get(fid)
        if fill is None:
            return None, None
        value = fill.trade_value if fill.trade_value is not None else fill.price * fill.quantity
        share = Decimal(1) / Decimal(trips_per_fill[fid])
        (entry if fill.side.value == opening else exit_).append((share, value))
    return entry, exit_


def _what_priced(broker: str, given: ChargesInput) -> dict[str, str | None] | None:
    """What priced one broker's brokerage: his declaration, or the plan and the day it was
    read."""
    if broker in given.own_by_broker:
        return {
            "own": str(given.own_by_broker[broker]),
            "declared_at": given.own_declared_at.get(broker),
        }
    plan = brokerage_presets.presets().get(broker)
    return {"plan": plan.name, "read_on": plan.read_on} if plan else None


def _priced_by_file(
    trips: list[RoundTrip], file_charges: dict[str, Decimal]
) -> tuple[
    list[RoundTrip],
    tuple[str, ...],
    int,
    str | None,
    tuple[tuple[str, str | None, str], ...],
    tuple[tuple[tuple[str, Decimal], ...], ...],
    tuple[str | None, ...],
]:
    """Each trip's charges from the broker's own figures per fill (Dhan's Global Transactions):
    a fill's charges go to the trips it belongs to, shared equally where a fill is split
    between trips. A record of the file, not a calculation: the source is "statement", his
    own figures, as a charges file's are (ruled 14 Nov 2026, Q4)."""
    trips_per_fill: dict[str, int] = {}
    for t in trips:
        for fid in t.fill_ids:
            trips_per_fill[fid] = trips_per_fill.get(fid, 0) + 1
    priced = []
    for t in trips:
        fees = sum(
            (file_charges.get(fid, Decimal(0)) / trips_per_fill[fid] for fid in t.fill_ids),
            Decimal(0),
        )
        priced.append(t.model_copy(update={"fees": fees}))
    none: tuple[tuple[str, Decimal], ...] = ()
    unsaid: tuple[str | None, ...] = (None,) * len(trips)  # every trip is priced: no reason owed
    return priced, ("statement",) * len(trips), 0, None, (), (none,) * len(trips), unsaid


def _price(
    trips: list[RoundTrip],
    fills: list[Fill],
    days: list[str],
    *,
    fees_in_file: bool,
    given: ChargesInput | None,
    file_charges: dict[str, Decimal] | None = None,
) -> tuple[
    list[RoundTrip],
    tuple[str, ...],
    int,
    str | None,
    tuple[tuple[str, str | None, str], ...],
    tuple[tuple[tuple[str, Decimal], ...], ...],
    tuple[str | None, ...],
]:
    """Each trip's charges (TICKET-912). Returns the trips, each one's source, how many the
    rate table doesn't reach, the provenance, his day totals against ours, each trip's
    components where they were calculated (TICKET-995), and why each unpriced one is."""
    none: tuple[tuple[str, Decimal], ...] = ()
    unsaid: tuple[str | None, ...] = (None,) * len(trips)
    if fees_in_file:
        return trips, ("tradebook",) * len(trips), 0, None, (), (none,) * len(trips), unsaid
    if file_charges:
        real = {f.fill_id for f in fills}
        by_file = [all(fid in file_charges for fid in t.fill_ids if fid in real) for t in trips]
        if all(by_file):
            return _priced_by_file(trips, file_charges)
        return _price_mixed(trips, fills, days, by_file, given=given, file_charges=file_charges)
    if given is None:
        return trips, ("none",) * len(trips), 0, None, (), (none,) * len(trips), unsaid
    fills_by_id = {f.fill_id: f for f in fills}
    trips_per_fill: dict[str, int] = {}
    for t in trips:
        for fid in t.fill_ids:
            trips_per_fill[fid] = trips_per_fill.get(fid, 0) + 1
    priced: list[RoundTrip] = []
    sources: list[str] = []
    ours: list[Decimal | None] = []
    parts: list[tuple[tuple[str, Decimal], ...]] = []
    why: list[str | None] = []
    for t in trips:
        entry_orders, exit_orders = _orders(t, fills_by_id, trips_per_fill)
        got = charges.trip_charges(
            broker=t.broker,
            exchange=t.exchange,
            segment=t.segment.value,
            direction=t.direction.value,
            entry_ts=t.entry_ts,
            exit_ts=t.exit_ts,
            quantity=t.quantity,
            entry_price=t.entry_price,
            exit_price=t.exit_price,
            own=given.own_by_broker.get(t.broker, given.own_per_order),
            as_of=given.as_of,
            entry_orders=entry_orders,
            exit_orders=exit_orders,
            settled_at_expiry=t.held_to_expiry,
            symbol=t.symbol,
        )
        why.append(got.why)
        if got.covered:
            priced.append(t.model_copy(update={"fees": got.total}))
            sources.append("calculated")
            ours.append(got.total)
            parts.append(tuple(sorted(got.by_component.items())))
        else:
            priced.append(t)
            sources.append("not_priced")
            ours.append(None)
            parts.append(none)

    scales: list[tuple[str, str | None, str]] = []
    for day in sorted(given.statement_days):
        at = [i for i, d in enumerate(days) if d == day]
        if not at:
            continue
        his = given.statement_days[day]
        known = [cast(Decimal, ours[i]) for i in at if ours[i] is not None]  # Nones left out
        mine = sum(known, Decimal(0)) if len(known) == len(at) else None
        for i, share in zip(at, charges.share_day(his, [ours[i] for i in at]), strict=True):
            priced[i] = priced[i].model_copy(update={"fees": share})
            sources[i] = "statement"
            parts[i] = none  # his total, shared: it has no breakdown
            why[i] = None
        scales.append((day, None if mine is None else str(mine), str(his)))

    start, table_rows, _raw = rates.load()
    as_of = max(r.added for r in table_rows if given.as_of is None or r.added <= given.as_of)
    brokers = sorted({t.broker for t in trips})
    provenance = json.dumps(
        {
            "rate_table_as_of": as_of.isoformat(),
            "rate_table_starts": start.isoformat(),
            "brokerage": {b: _what_priced(b, given) for b in brokers},
            "own_per_order": None if given.own_per_order is None else str(given.own_per_order),
            "orders_counted": {
                b: ("order id" if b == "groww" else "one per entry and one per exit")
                for b in brokers
            },
        },
        sort_keys=True,
    )
    return (
        priced,
        tuple(sources),
        sources.count("not_priced"),
        provenance,
        tuple(scales),
        tuple(parts),
        tuple(why),
    )


def _price_mixed(
    trips: list[RoundTrip],
    fills: list[Fill],
    days: list[str],
    by_file: list[bool],
    *,
    given: ChargesInput | None,
    file_charges: dict[str, Decimal],
):
    """A record of a file with the broker's own charges read with one without (Dhan's two
    files, ``dhan_joined``): a trade whose every fill came with charges is priced by the file;
    any other trade, including one opened in one file and closed in the other, is worked out
    from the rate table as the file without charges would be."""
    at_file = [i for i, f in enumerate(by_file) if f]
    at_rest = [i for i, f in enumerate(by_file) if not f]
    file_part = _priced_by_file([trips[i] for i in at_file], file_charges)
    rest_part = _price(
        [trips[i] for i in at_rest],
        fills,
        [days[i] for i in at_rest],
        fees_in_file=False,
        given=given,
        file_charges=None,
    )
    priced: list[RoundTrip] = list(trips)
    sources: list[str] = [""] * len(trips)
    parts: list[tuple[tuple[str, Decimal], ...]] = [()] * len(trips)
    why: list[str | None] = [None] * len(trips)
    for slot, (i, trip) in enumerate(zip(at_file, file_part[0], strict=True)):
        priced[i], sources[i], parts[i] = trip, file_part[1][slot], file_part[5][slot]
        why[i] = file_part[6][slot]
    for slot, (i, trip) in enumerate(zip(at_rest, rest_part[0], strict=True)):
        priced[i], sources[i], parts[i] = trip, rest_part[1][slot], rest_part[5][slot]
        why[i] = rest_part[6][slot]
    return (
        priced,
        tuple(sources),
        rest_part[2],
        rest_part[3],
        rest_part[4],
        tuple(parts),
        tuple(why),
    )


def _classify(
    raw_rows: list[str], fill_ids: list[str | None] | None, not_trades: set[int]
) -> dup.Classification:
    """The duplicate tiers over the trade rows only: a line the reader set aside as not a
    trade (``not_trades``, by row number) is never a suspected duplicate, so two identical
    offsetting entries ask him nothing. Every row keeps its own number."""
    if not not_trades:
        return dup.classify_rows(raw_rows, fill_ids)
    at = [i for i in range(1, len(raw_rows) + 1) if i not in not_trades]
    trades = dup.classify_rows(
        [raw_rows[i - 1] for i in at],
        None if fill_ids is None else [fill_ids[i - 1] for i in at],
    )
    by_no = {i: replace(row, row_no=i) for i, row in zip(at, trades.rows, strict=True)}
    return dup.Classification(
        tuple(
            by_no.get(i) or dup.ClassifiedRow(i, raw_rows[i - 1])
            for i in range(1, len(raw_rows) + 1)
        )
    )


def _v2_leg(trip: RoundTrip) -> RoundTripV2:
    """This trip as a ``ctr_v2`` leg, which positions are built from. A v2 trip is returned
    itself; a v1 trip carries the same fields and ids, with v2's enum for the risk source."""
    if isinstance(trip, RoundTripV2):
        return trip
    fields = {name: getattr(trip, name) for name in type(trip).model_fields}
    fields["risk_unit_source"] = RiskUnitSourceV2(trip.risk_unit_source.value)
    return RoundTripV2(**fields)


def plan_import(
    text: str,
    *,
    context: ImportContext,
    production: bool = False,
    confirmed_groups: Iterable[str] = (),
) -> ImportPlan:
    """Decide what this upload does. Writes nothing.

    ``confirmed_groups`` are the duplicate groups the trader has confirmed. The file can't
    say which they are, so every read of a stored file passes them here (``dup.confirm_group``).
    Their extra rows leave before pairing, because a row gone can change how later fills pair,
    so every figure below comes from what remains. Rows and trips are decided here together
    and nothing changes one without the other.
    """
    adapter = reader_of(text, context.reader)
    if adapter is not None and adapter.confirmed:
        # His confirmed columns are the check: he said which column is which. Charges for a
        # broker with no checked reader are never guessed, so none are worked out.
        decision = oc.FormatDecision(outcome=None, adapter_id=adapter.adapter_id)
        context = replace(context, charges=None)
    else:
        decision = oc.check_format(text)

    # A confirmed reading skips the verified-map check on purpose (founder's ruling, 19 Dec
    # 2026): an Upstox or Angel One file, whose maps stay unverified until a real export is read
    # for each, may be read in production from the columns he confirms, because every page then
    # says it was read from his confirmed columns, not a checked reader. Their unverified maps
    # themselves are still refused here.
    if production and adapter is not None and not adapter.confirmed:
        filemap.require_verified(adapter.file_map())

    if decision.outcome is s.ImportOutcome.REJECTED or adapter is None:
        if production and adapter is None:
            # Nothing to verify: the broker-neutral sentence names no export.
            pass
        return ImportPlan(
            outcome=s.ImportOutcome.REJECTED,
            rejection_text=oc.rejection_for(decision, adapter),
            code_version=context.code_version,
            reconstruction_version=rc.RECONSTRUCTION_VERSION,
            export_date=context.export_date,
            export_date_source=context.export_date_source,
        )

    file_map = adapter.file_map()
    raw_hash = hashlib.sha256(text.encode("utf-8")).hexdigest()
    lines = text.splitlines()
    parsed = adapter.parse(lines, trader_id=context.trader_id, raw_hash=raw_hash)

    classification = _classify(
        [line for line in lines[1:] if line.strip()],
        adapter.row_ids(lines) if adapter.row_ids is not None else None,
        {r.row - 1 for r in parsed.rejected if r.reason in SET_ASIDE},
    )
    for group in sorted(confirmed_groups):
        classification = dup.confirm_group(classification, group)

    rejected_by_row = {r.row: r.reason for r in parsed.rejected}
    rows: list[PlannedRow] = []
    for row in classification.rows:
        reason = rejected_by_row.get(row.row_no + 1)
        # The broker's own line, set aside with its reason: counted with the rows set
        # aside, never a row he must act on, so the record stays clean (no REJECTED row).
        if row.excluded or reason in SET_ASIDE:
            status = "EXCLUDED"
        elif reason is not None:
            status = "REJECTED"
        else:
            status = "PARSED"
        rows.append(PlannedRow(row.row_no, row.raw_text, status, reason, row.flag, row.dup_group))

    # The whole file above says what each row is; only what remains is read into fills.
    fills: list[Fill] = parsed.fills
    fill_charges = parsed.fill_charges
    rows_built = parsed.rows_read
    if classification.excluded:
        remaining = [r.raw_text for r in classification.rows if not r.excluded]
        reread = adapter.parse(
            [lines[0], *remaining], trader_id=context.trader_id, raw_hash=raw_hash
        )
        fills, fill_charges, rows_built = reread.fills, reread.fill_charges, reread.rows_read
    result = rc.reconstruct(
        fills, fees_available=parsed.fees_available, short_options=True, closes=context.closes
    )

    profile_map = profiles.load_all(PROFILE_DIR)
    resolved = {
        (t.exchange, t.symbol): profiles.lookup(profile_map, t.exchange, t.symbol, t.segment)
        for t in result.round_trips
    }
    # Keyed by the profile actually used, so a segment profile is recorded once as
    # NSE:* rather than once per share, and its version is what the import cites.
    used = {p.key: p for p in resolved.values() if p is not None}
    # An instrument with no profile has no multiplier, tick size or timezone of its
    # own (PRD 9: never hard-coded, never defaulted). The trips are still read -- a
    # missing profile is our gap, not the trader's error -- but it is recorded and
    # shown, never silent, and no figure that needs a multiplier may be derived.
    unprofiled = sorted(
        f"{exchange}:{symbol}"
        for (exchange, symbol), profile in resolved.items()
        if profile is None
    )
    days = [_trading_day(t, profile_map) for t in result.round_trips]
    trips, trip_sources, not_priced, provenance, day_scales, trip_parts, trip_why = _price(
        list(result.round_trips),
        fills,
        days,
        fees_in_file=parsed.fees_available,
        given=context.charges,
        file_charges=fill_charges,
    )
    fees_source = (
        "tradebook"
        if parsed.fees_available
        else "calculated"
        if any(x in ("calculated", "statement") for x in trip_sources)
        else "none"
    )

    # A day's size is its ROWS, not its trips. The trader can reconcile a row count
    # against his own file, and -- the reason this matters more -- a day whose rows
    # fell can reconstruct to the same number of trips, so a trip-based diff would
    # report IDENTICAL and hide the loss that day versioning exists to catch.
    fill_days = [_fill_trading_day(f, profile_map) for f in fills]
    day_diffs = dv.diff_against_existing(
        incoming=[
            dv.DayRows(trading_day=day, row_count=fill_days.count(day))
            for day in sorted(set(fill_days))
        ],
        existing=context.existing_days,
    )

    missing_fields: list[str] = [] if parsed.fees_available else ["fees"]
    if unprofiled:
        missing_fields.append("instrument profile")
    excluded_count = sum(1 for r in rows if r.status == "EXCLUDED")
    # The broker's own lines are set aside and counted, but they exclude no trade.
    not_trades = sum(1 for r in rows if r.status == "EXCLUDED" and r.reason == table.NOT_A_TRADE)
    outcome = oc.decide_outcome(
        excluded_count=excluded_count - not_trades,
        missing_fields=missing_fields,
        parsed_count=len(fills),
    )

    # Converted once: persistence finds a trip's position by the object itself.
    legs = [_v2_leg(t) for t in trips]
    return ImportPlan(
        outcome=outcome,
        adapter_id=adapter.adapter_id,
        adapter_version=file_map.version,
        filemap_version=file_map.version,
        profile_versions=profiles.versions_used(list(used.values())),
        code_version=context.code_version,
        reconstruction_version=rc.RECONSTRUCTION_VERSION,
        rows=tuple(rows),
        rows_in=parsed.rows_in,
        rows_parsed=len(fills) if rows_built is None else rows_built,
        rows_excluded=excluded_count,
        fees_available=parsed.fees_available,
        missing_fields=tuple(missing_fields),
        instruments_without_profile=tuple(unprofiled),
        trips=tuple(legs),
        positions=tuple(group_positions(legs)),
        open_positions=len(result.open_positions),
        held_unsettled=len(result.held_unsettled),
        held_before=len(result.held_before_file),
        skipped=tuple(sk.reason for sk in result.skipped),
        day_diffs=tuple(day_diffs),
        density_default_unit=_density_default(result.round_trips, days),
        export_date=context.export_date,
        export_date_source=context.export_date_source,
        fees_source=fees_source,
        trip_fees_source=trip_sources,
        trips_not_priced=not_priced,
        trip_not_priced_why=trip_why,
        trip_fees_components=trip_parts,
        trip_trading_days=tuple(days),
        charges_provenance=provenance,
        day_scales=day_scales,
    )
