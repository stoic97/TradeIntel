"""Dhan's two downloads read as one record: the trade-level file and Global Transactions.

A Dhan trader can have both: the trade-level file (``TRADE_HISTORY_CSV_…``, one row per trade
with its time, ``dhan_tradebook``) and Global Transactions (one row per contract per day, with
Dhan's own charges and no times, ``dhan_global``). Read together they make one record:

* **A day both files cover is read from the trade-level file.** That day's Global rows are
  set aside with ``COVERED``, counted and kept like every set-aside row, never dropped. The
  trade-level file has no charges, so each set-aside row's charges (Dhan's own, per contract per
  day) go to that day's trade-level fills of its contract, by their value, to the paisa, the
  last fill taking what rounding leaves (``fill_charges``). A fill a connection fetched carries
  its own charges (``dhan_tradebook.CHARGED_HEADER``); on a day Global covers, the Global row's
  win over them, contract by contract. A day only the trade-level file has keeps a fetched
  fill's own charges; a fill with none is priced by the rate table, as before.
* **A day only in Global keeps its day-level trades,** with their charges and no times.
* **A position opened in one file and closed in the other is one trade,** because every fill
  is paired together, oldest first, as one file's are.

``pipeline.combine`` writes the joined text: the line ``JOINED_LINE``, then every trade-level
row, then every Global row, each as the trader's file had it. The two kinds are told apart by
their shape (the trade-level file has 11 columns, or 17 with a fetched trade's charges; Global
16), so a stored record's rows read back the same way without their headings.
"""

from __future__ import annotations

import csv
from collections.abc import Iterable
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

from services.production.ctr.adapters import dhan_global, dhan_tradebook, table, units
from services.production.ctr.adapters.base import ParseResult, Rejection
from services.production.ctr.adapters.table import RowRejected
from services.shared.schemas.ctr_v1 import Fill

FORMAT_ID = "dhan_joined_v1"
JOINED_LINE = "Dhan files read together"
HEADER: tuple[str, ...] = (JOINED_LINE,)
FORMATS: tuple[str, ...] = (dhan_tradebook.FORMAT_ID, dhan_global.FORMAT_ID)
"""The two Dhan formats that make one record, the trade-level one first."""

COVERED = "Set aside: your trade-by-trade Dhan file has this day's trades."
"""The reason a Global row is set aside on a day the trade-level file covers. New words."""

TRADE_HEADER_LINE = ",".join(dhan_tradebook.HEADER)
CHARGED_HEADER_LINE = ",".join(dhan_tradebook.CHARGED_HEADER)
_TRADE_WIDTHS = (len(dhan_tradebook.HEADER), len(dhan_tradebook.CHARGED_HEADER))
GLOBAL_HEADER_LINE = ",".join(dhan_global.HEADER)
IST = ZoneInfo("Asia/Kolkata")

_TRADE, _GLOBAL, _HEADING = "trade", "global", "heading"
_CENT = Decimal("0.01")


def _cells(line: str) -> list[str]:
    return [c.strip().lstrip("\ufeff") for c in next(csv.reader([line]), [])]


def kind(line: str) -> str:
    """Which file a line belongs to, by its shape: a heading of either file, a trade-level
    row (11 columns, 17 with a fetched trade's charges), or a Global line (its rows, and Dhan's
    own lines under its table)."""
    cells = _cells(line)
    if tuple(cells) in (dhan_tradebook.HEADER, dhan_tradebook.CHARGED_HEADER, dhan_global.HEADER):
        return _HEADING
    row = dict(zip(dhan_global.HEADER, cells, strict=False))
    if len(cells) in _TRADE_WIDTHS and not dhan_global.not_a_trade(row):
        return _TRADE
    return _GLOBAL


def _body(text: str) -> list[str]:
    return [line for line in text.splitlines()[1:] if line.strip()]


def join(trade_text: str, global_text: str) -> str:
    """The joined text: ``JOINED_LINE``, the trade-level rows, then the Global rows."""
    return "\n".join([JOINED_LINE, *_body(trade_text), *_body(global_text)]) + "\n"


def split(text: str) -> dict[str, str]:
    """A joined text back into each file's own text, under its own heading."""
    lines = [line for line in text.splitlines()[1:] if line.strip()]
    trades = [line for line in lines if kind(line) == _TRADE]
    globals_ = [line for line in lines if kind(line) == _GLOBAL]
    out: dict[str, str] = {}
    if trades:
        charged = any(len(_cells(line)) == len(dhan_tradebook.CHARGED_HEADER) for line in trades)
        heading = CHARGED_HEADER_LINE if charged else TRADE_HEADER_LINE
        out[dhan_tradebook.FORMAT_ID] = "\n".join([heading, *trades]) + "\n"
    if globals_:
        out[dhan_global.FORMAT_ID] = "\n".join([GLOBAL_HEADER_LINE, *globals_]) + "\n"
    return out


def _day_of(cells: list[str]):
    """A Global row's trading day, or None for a line that is not a Global trade row."""
    if len(cells) != len(dhan_global.HEADER):
        return None
    row = dict(zip(dhan_global.HEADER, cells, strict=True))
    if dhan_global.not_a_trade(row):
        return None
    try:
        return dhan_global.trading_day(row["Date"])
    except RowRejected:
        return None


def _mapped(rejected: list[Rejection], offsets: list[int]) -> list[Rejection]:
    """A part's rejections, numbered as lines of the joined text: a part's line ``k`` (its
    heading is line 1) is ``offsets[k - 2]``."""
    return [Rejection(offsets[r.row - 2], r.reason, r.raw) for r in rejected]


def _value(fill: Fill) -> Decimal:
    return fill.trade_value if fill.trade_value is not None else fill.price * fill.quantity


def _covered_charges(
    fills: list[Fill], covered: list[str], *, trader_id: str, raw_hash: str
) -> dict[str, Decimal]:
    """The set-aside Global rows' charges given to the trade-level fills of their contract and
    day, shared by the fills' value; a row with no such fill gives its charges to none."""
    rows = dhan_global.parse([GLOBAL_HEADER_LINE, *covered], trader_id=trader_id, raw_hash=raw_hash)
    stated: dict[tuple[str, date], Decimal] = {}
    for g in rows.fills:
        key = (g.contract_key, g.ts.astimezone(IST).date())
        stated[key] = stated.get(key, Decimal(0)) + rows.fill_charges.get(g.fill_id, Decimal(0))
    groups: dict[tuple[str, date], list[Fill]] = {}
    for f in fills:
        key = (f.contract_key, f.ts.astimezone(IST).date())
        if key in stated:
            groups.setdefault(key, []).append(f)
    out: dict[str, Decimal] = {}
    for key, group in groups.items():
        group.sort(key=lambda f: (f.ts, f.side.value, f.fill_id))
        total, value = stated[key], sum((_value(f) for f in group), Decimal(0))
        if value <= 0:
            continue
        left = total
        for i, f in enumerate(group):
            last = i == len(group) - 1
            share = left if last else (total * _value(f) / value).quantize(_CENT, ROUND_HALF_UP)
            left -= share
            out[f.fill_id] = out.get(f.fill_id, Decimal(0)) + share
    return out


def parse(source: Iterable[str] | str | Path, *, trader_id: str, raw_hash: str) -> ParseResult:
    """Read the joined text: each line by its own file's reader, the trade-level file winning
    the days both cover."""
    lines = table.lines_of(source)
    if not lines:
        raise ValueError("empty file: no header row")
    found = tuple(_cells(lines[0]))
    if found != HEADER:
        raise ValueError(f"header does not match {FORMAT_ID}\n  found: {found}")
    data = [(at, line) for at, line in enumerate(lines[1:], start=2) if line.strip()]
    by_kind: dict[str, list[tuple[int, str]]] = {_TRADE: [], _GLOBAL: [], _HEADING: []}
    for at, line in data:
        by_kind[kind(line)].append((at, line))

    trades = by_kind[_TRADE]
    a = dhan_tradebook.parse(
        [TRADE_HEADER_LINE, *(line for _, line in trades)], trader_id=trader_id, raw_hash=raw_hash
    )
    covered = {f.ts.astimezone(IST).date() for f in a.fills}

    rejected = [Rejection(at, table.NOT_A_TRADE, line) for at, line in by_kind[_HEADING]]
    kept: list[tuple[int, str]] = []
    set_aside: list[str] = []
    for at, line in by_kind[_GLOBAL]:
        cells = _cells(line)
        if _day_of(cells) in covered:
            rejected.append(Rejection(at, COVERED, ",".join(cells)))
            set_aside.append(line)
        else:
            kept.append((at, line))
    b = dhan_global.parse(
        [GLOBAL_HEADER_LINE, *(line for _, line in kept)], trader_id=trader_id, raw_hash=raw_hash
    )
    rejected += _mapped(a.rejected, [at for at, _ in trades])
    rejected += _mapped(b.rejected, [at for at, _ in kept])

    fills = sorted([*a.fills, *b.fills], key=lambda f: (f.ts, f.contract_key, f.side.value))
    read_a = len(a.fills) if a.rows_read is None else a.rows_read
    read_b = len(b.fills) if b.rows_read is None else b.rows_read
    return ParseResult(
        format_id=FORMAT_ID,
        rows_in=len(data),
        fills=fills,
        rejected=sorted(rejected, key=lambda r: r.row),
        fees_available=False,
        rows_read=read_a + read_b,
        # a fetched fill's own charges, then Global's: on a day both cover, the Global row wins
        fill_charges={
            **a.fill_charges,
            **b.fill_charges,
            **_covered_charges(a.fills, set_aside, trader_id=trader_id, raw_hash=raw_hash),
        },
    )


def row_ids(source: Iterable[str]) -> list[str | None]:
    """Each data row's identity: a Global row's own (its bill, contract and day); a
    trade-level row has none, as in its own file."""
    out: list[str | None] = []
    for line in list(source)[1:]:
        if not line.strip():
            continue
        if kind(line) == _GLOBAL:
            out.append(dhan_global.row_ids([GLOBAL_HEADER_LINE, line])[0])
        else:
            out.append(None)
    return out


def unit(read: Iterable[str]) -> units.Unit:
    """What this record counts, from the lines it read (each a row read as a trade, not one set
    aside): trades only when every day came from the trade-level file. One Global row read means
    a day only Global has, and the whole record counts contract-days, with Global's own line, so
    every page of it says one noun (definitions_v1.md, "Both Dhan files in one record")."""
    return units.CONTRACT_DAY if any(kind(line) == _GLOBAL for line in read) else units.TRADE
