"""The one generic reader: a broker's map plus its file -> :class:`ParseResult` and fills.

Every broker read from a map (``read_map``) is read here, by the loop the hand-written readers
each ran: each row becomes a fill or a recorded rejection with its reason, never a lost row
(s4.2), and an unforeseen failure is recorded the same way rather than aborting the import.
The broker's own lines that are not trades are counted and set aside with
``table.NOT_A_TRADE``. A row is read step by step in the map's ``order``; the first step that
fails gives its reason, in the broker's map's own words.

The header is matched by name (``read_map.normalise``), so column order is free and extra
columns are left out. The import itself always reads the text under the map's own header
(``pipeline._trade_lines`` writes it so), which is the text every row's raw line is kept in.
"""

from __future__ import annotations

import csv
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime, time
from decimal import ROUND_HALF_UP, Decimal
from functools import cache
from pathlib import Path
from zoneinfo import ZoneInfo

from services.production.ctr.adapters import excel_cells, symbols, table
from services.production.ctr.adapters.base import ParseResult, Rejection
from services.production.ctr.adapters.read_map import Condition, ReadMap, Timestamp, resolve
from services.production.ctr.adapters.table import RowRejected
from services.production.ctr.profiles import registry as profiles
from services.shared.schemas.ctr_v1 import Fill, Side

_SERIAL_LIMIT = 10**5
"""A workbook's day number is a few tens of thousands; a larger number is not a day."""
_PAISA = Decimal("0.01")
_PROFILE_DIR = Path(__file__).resolve().parents[1] / "profiles"


class _Cells(dict[str, str]):
    """A row's cells by the map's column names; a column the row lacks reads as empty."""

    def __missing__(self, key: str) -> str:
        return ""


@dataclass
class _Row:
    raw: _Cells
    stripped: _Cells = field(init=False)
    labels: _Cells = field(init=False)

    def __post_init__(self) -> None:
        self.stripped = _Cells({k: v.strip() for k, v in self.raw.items()})
        self.labels = _Cells({k: v.upper() for k, v in self.stripped.items()})

    def say(self, template: str, at: str | None = None, /, **more: object) -> str:
        """A reason from the map's template, filled from this row; ``at`` is the step's column."""
        own = {}
        if at is not None:
            own = {"raw": self.raw[at], "cell": self.stripped[at], "label": self.labels[at]}
        return template.format_map({**own, "cells": self.stripped, "labels": self.labels, **more})


# ---------- the header ----------


@dataclass(frozen=True)
class Layout:
    """How a file's rows are read: the column each cell is, by the row's width."""

    by_width: dict[int, tuple[str | None, ...]]
    expected: int


def layout(rm: ReadMap, found: Iterable[str]) -> Layout:
    """The file's header as the map's columns. Raises ``ValueError`` when it lacks one the map
    requires: selection is by the map's required columns, so this is another broker's file.

    Under the map's own header (or the one without its optional columns), a row as wide as
    either is read as that one: a broker whose downloads differ by a column (Zerodha's equity
    file has no expiry) gives files that are read together under the first file's header."""
    names = [n.strip().lstrip("﻿") for n in found]
    columns = resolve(rm, names)
    have = {c for c in columns if c is not None}
    missing = [c for c in rm.header.required if c not in have]
    if missing:
        raise ValueError(
            f"header does not match {rm.adapter_id}\n  expected: {rm.header.columns}\n"
            f"  found:    {tuple(names)}\n  missing:  {tuple(missing)}"
        )
    own = tuple(names)
    shapes = (rm.header.columns, rm.header.required)
    if own in shapes:
        by_width: dict[int, tuple[str | None, ...]] = {len(s): s for s in shapes}
        by_width[len(own)] = own
        return Layout(by_width, len(rm.header.columns))
    return Layout({len(columns): tuple(columns)}, len(columns))


def cells_of(lay: Layout, values: list[str]) -> _Cells | None:
    """A row by column, or None when its width is none the layout reads."""
    names = lay.by_width.get(len(values))
    if names is None:
        return None
    return _Cells({n: v for n, v in zip(names, values, strict=True) if n is not None})


# ---------- the broker's own lines ----------


def _holds(condition: Condition, cells: Mapping[str, str]) -> bool:
    text = cells.get(condition.column, "").strip()
    upper = text.upper()
    if condition.equals is not None:
        return upper == condition.equals.upper()
    if condition.starts_with is not None:
        return upper.startswith(condition.starts_with.upper())
    if condition.ends_with is not None:
        return upper.endswith(condition.ends_with.upper())
    if condition.one_of is not None:
        return upper in {v.upper() for v in condition.one_of}
    if condition.empty is not None:
        return (not text) is condition.empty
    number = excel_cells.serial(text)
    return (number is not None) is condition.positive_number


def not_a_trade(rm: ReadMap, row: Mapping[str, str]) -> bool:
    """Whether a line under the header is the broker's own (a note, an offsetting entry, an
    order's brokerage line), by the map's rules. Given the line's cells by column name."""
    for rule in rm.not_a_trade:
        if rule.fewer_filled_cells_than is not None and (
            sum(1 for c in row.values() if c.strip()) >= rule.fewer_filled_cells_than
        ):
            continue
        if all(_holds(c, row) for c in rule.all):
            return True
    return False


# ---------- the steps ----------


def _serial(text: str) -> Decimal | None:
    number = excel_cells.serial(text)
    return number if number is not None and number < _SERIAL_LIMIT else None


def _strptime(text: str, formats: tuple[str, ...]) -> tuple[datetime | None, str]:
    error = ""
    for form in formats:
        try:
            # The file carries no offset; the map's zone is attached by the caller, once.
            return datetime.strptime(text, form), ""  # noqa: DTZ007
        except ValueError as exc:
            error = str(exc)
    return None, error


def _moment(ts: Timestamp, row: _Row) -> datetime:
    zone = ZoneInfo(ts.zone)
    if ts.date is not None and ts.time is not None:
        day = excel_cells.day_of(row.raw[ts.date.column], ts.date.formats)
        if day is None:
            raise RowRejected(row.say(ts.date.unreadable, ts.date.column))
        return datetime.combine(day, _clock(ts, row), tzinfo=zone)
    assert ts.column is not None and ts.unreadable is not None  # read_map checks it
    text = row.stripped[ts.column]
    if not text and ts.empty is not None:
        raise RowRejected(row.say(ts.empty, ts.column, error=""))
    number = _serial(text) if ts.excel_serial else None
    if number is not None:
        clock = excel_cells.clock_of(number)
        if clock is None and ts.serial_without_time == "refuse":
            raise RowRejected(row.say(ts.unreadable, ts.column, error=""))
        day = excel_cells.day_of(text, ())
        assert day is not None  # a serial always gives its day
        return datetime.combine(day, clock or time(0), tzinfo=zone)
    stamped, error = _strptime(text, ts.formats)
    if stamped is None:
        raise RowRejected(row.say(ts.unreadable, ts.column, error=error))
    return stamped.replace(tzinfo=zone)


def _clock(ts: Timestamp, row: _Row) -> time:
    assert ts.time is not None
    raw = row.raw[ts.time.column]
    number = excel_cells.serial(raw)
    if number is not None and number < 1:
        found = excel_cells.clock_of(number)
        if found is not None:
            return found
    stamped, _ = _strptime(raw.strip(), ts.time.formats)
    if stamped is None:
        raise RowRejected(row.say(ts.time.unreadable, ts.time.column))
    return stamped.time()


def trading_day(rm: ReadMap, row: Mapping[str, str]) -> date | None:
    """The day a row was traded on, read leniently: None where it can't be read."""
    ts = rm.timestamp
    if ts.date is not None:
        return excel_cells.day_of(row.get(ts.date.column, ""), ts.date.formats)
    assert ts.column is not None
    raw = row.get(ts.column, "")
    if ts.excel_serial and excel_cells.serial(raw) is not None:
        return excel_cells.day_of(raw, ())
    stamped, _ = _strptime(raw.strip(), ts.formats)
    if stamped is not None:
        return stamped.date()
    if ts.day_formats:
        return excel_cells.day_of(raw, ts.day_formats) or excel_cells.day_of(
            raw.split(" ")[0], ts.day_formats
        )
    return None


def period_key(rm: ReadMap, row: Mapping[str, str]) -> str | None:
    """The trading day and segment a row belongs to, for reading several periods as one."""
    assert rm.overlap is not None
    day = trading_day(rm, row)
    with_ = row.get(rm.overlap.with_, "").strip().upper()
    return None if day is None else f"{day.isoformat()}|{with_}"


def _day_text(cell: str) -> str:
    """A day as its ISO date, whether written as ISO text or as a workbook's day number; the
    cell as it is when it is neither."""
    try:
        day = symbols.read_day(cell)
    except RowRejected:
        day = None
    return day.isoformat() if day else cell


def row_ids(rm: ReadMap, source: Iterable[str]) -> list[str | None]:
    """Each data row's trade identity, in file order, None where the row has no trade id.

    One per non-blank line after the header, as the intake's duplicate tiers number them.
    A day is read, not copied, so a CSV and a workbook of the same trade agree."""
    assert rm.trade_id is not None
    lines = list(source)
    if not lines:
        return []
    lay = layout(rm, next(csv.reader([lines[0]]), []))
    out: list[str | None] = []
    for line in lines[1:]:
        if not line.strip():
            continue
        cells = cells_of(lay, next(csv.reader([line]), []))
        if cells is None or not cells[rm.trade_id.column].strip():
            out.append(None)
            continue
        parts: list[str] = []
        for part in rm.trade_id.identity:
            column, _, how = part.partition(":")
            cell = cells[column].strip()
            if how == "upper":
                parts.append(cell.upper())
            elif how == "day":
                parts.append(_day_text(cell))
            else:
                parts.append(cell)
        out.append("|".join(parts))
    return out


@dataclass
class _Read:
    side: Side | None = None
    exchange: str | None = None
    ts: datetime | None = None
    contract: symbols.Contract | None = None
    quantity: int = 0
    price: Decimal = Decimal(0)
    quoted: Decimal | None = None
    value: Decimal = Decimal(0)


def _side(rm: ReadMap, row: _Row, got: _Read) -> None:
    label = row.labels[rm.side.column]
    if label in {w.upper() for w in rm.side.buy}:
        got.side = Side.BUY
    elif label in {w.upper() for w in rm.side.sell}:
        got.side = Side.SELL
    else:
        raise RowRejected(row.say(rm.side.unknown, rm.side.column))


def _exchange(rm: ReadMap, row: _Row, got: _Read) -> None:
    spec = rm.exchange
    assert spec is not None
    key = " ".join(row.labels[c] for c in spec.columns)
    found = {k.upper(): v for k, v in spec.aliases.items()}.get(key)
    if found is None:
        raise RowRejected(row.say(spec.unknown, spec.columns[0]))
    got.exchange = found


def _timestamp(rm: ReadMap, row: _Row, got: _Read) -> None:
    got.ts = _moment(rm.timestamp, row)


def _instrument(rm: ReadMap, row: _Row, got: _Read) -> None:
    assert got.ts is not None  # read_map's order puts the timestamp before the instrument
    decoder = symbols.DECODERS[rm.instrument.decoder]
    by_role = {role: row.raw[column] for role, column in rm.instrument.columns.items()}
    got.contract = decoder.decode(by_role, got.exchange, got.ts)


@cache
def _profiles() -> dict[tuple[str, str], profiles.InstrumentProfile]:
    return profiles.load_all(_PROFILE_DIR)


def lot_size(contract: symbols.Contract, day: date) -> Decimal:
    """The lot size of this contract on the day it was traded, from the instrument profiles, or
    ``RowRejected`` with the reason none can be named. Never the nearest or the largest size: a
    contract with no profile, or one whose lot the profile can't name for that day, is refused.
    A share's lot is one share (the exchange's cash-equity profile)."""
    name = f"{contract.exchange}:{contract.symbol}"
    profile = profiles.lookup(_profiles(), contract.exchange, contract.symbol, contract.segment)
    if profile is None:
        raise RowRejected(f"no lot size is known for {name}, so a quantity in lots can't be read")
    if profile.lot_rule == profiles.BY_EXPIRY:
        found = profile.lot_for_contract(contract.expiry, day)
        if isinstance(found, profiles.LotMiss) and found.reason == profiles.MISS_EXPIRY_UNREADABLE:
            found = profile.lot_for_trading_day(day)
        if isinstance(found, profiles.LotMiss):
            raise RowRejected(
                f"no lot size is known for {name}: {found.detail}, so a quantity in lots can't "
                "be read"
            )
        return found.units
    by_expiry = profile.lot_sizes_for_expiry(day, contract.expiry) if contract.expiry else ()
    sizes = (by_expiry if profile.lot_sizes else ()) or profile.lot_sizes_on(day)
    if len(sizes) != 1 or sizes[0] <= 0:
        raise RowRejected(
            f"no one lot size is known for {name} on {day:%d %b %Y}, so a quantity in lots "
            "can't be read"
        )
    return sizes[0]


def _quantity(rm: ReadMap, row: _Row, got: _Read) -> None:
    count = table.whole_quantity(row.raw[rm.quantity.column], rm.quantity.column)
    if rm.quantity.unit == "lots":
        # A file that counts lots: every fill is kept in units, the contract's lot size from its
        # profile times the lots, so the trade's value (price x quantity) is in rupees.
        # read_map puts the instrument before the quantity for such a map.
        assert got.contract is not None and got.ts is not None
        count *= int(lot_size(got.contract, got.ts.date()))
    got.quantity = count


def _price(rm: ReadMap, row: _Row, got: _Read) -> None:
    spec = rm.price
    if spec.by_side is not None:
        assert got.side is not None  # read_map's order puts the side before the price
        column = spec.by_side["buy" if got.side is Side.BUY else "sell"]
    else:
        assert spec.column is not None
        column = spec.column
    price = table.number(row.raw[column], column)
    value = table.number(row.raw[spec.value], spec.value) if spec.value else price * got.quantity
    each = value / got.quantity
    figures = {
        "price": price,
        "value": value,
        "quantity": got.quantity,
        "each": each,
        "column": column,
        "side": got.side.value if got.side else "",
    }
    if any((price if which == "price" else value) <= 0 for which in spec.positive):
        raise RowRejected(row.say(spec.not_positive, column, **figures))
    if spec.agree == "paisa" and abs(price * got.quantity - value) > _PAISA:
        raise RowRejected(row.say(spec.disagree or "", column, **figures))
    if spec.agree == "rounds_to_price" and (
        each.quantize(_PAISA, rounding=ROUND_HALF_UP) != price.quantize(_PAISA)
    ):
        raise RowRejected(row.say(spec.disagree or "", column, **figures))
    got.price = each if spec.fill_price == "value_over_quantity" else price
    got.quoted = price if spec.quoted else None
    got.value = value


_STEPS = {
    "side": _side,
    "exchange": _exchange,
    "timestamp": _timestamp,
    "instrument": _instrument,
    "quantity": _quantity,
    "price": _price,
}


def _kept(rm: ReadMap, row: _Row) -> None:
    for refusal in rm.rows.refuse:
        if _holds(refusal.when, row.stripped):
            raise RowRejected(row.say(refusal.reason, refusal.when.column))
    keep = rm.rows.keep
    if keep is not None and row.labels[keep.column] not in {v.upper() for v in keep.one_of}:
        raise RowRejected(row.say(keep.otherwise, keep.column))


def read_row(rm: ReadMap, cells: _Cells, *, trader_id: str, raw_hash: str) -> Fill:
    """One row into a fill, or ``RowRejected`` with the first failing step's reason."""
    row = _Row(_Cells({k: v.strip() for k, v in cells.items()}) if rm.header.strip else cells)
    _kept(rm, row)
    got = _Read()
    for step in rm.order:
        if step == "exchange" and rm.exchange is None:
            continue
        _STEPS[step](rm, row, got)
    assert got.side is not None and got.ts is not None and got.contract is not None
    contract = got.contract
    return Fill(
        trader_id=trader_id,
        broker=rm.broker_id,
        ts=got.ts,
        exchange=contract.exchange,
        segment=contract.segment,
        symbol=contract.symbol,
        expiry=contract.expiry,
        option_type=contract.option_type,
        strike=contract.strike,
        side=got.side,
        quantity=got.quantity,
        price=got.price,
        quoted_price=got.quoted,
        trade_value=got.value,
        product=(row.stripped[rm.product] or None) if rm.product else None,
        raw_hash=raw_hash,
    )


def parse(
    rm: ReadMap, source: Iterable[str] | str | Path, *, trader_id: str, raw_hash: str
) -> ParseResult:
    """Read a file under its map, as CSV lines from its header down, into fills.

    ``source`` is a path to such text, or any iterable of its lines. Raises ``ValueError``
    when the header lacks a column the map requires."""
    lines = table.lines_of(source)
    if not lines:
        raise ValueError("empty file: no header row")
    reader = csv.reader(lines)
    lay = layout(rm, next(reader))
    names = lay.by_width.get(lay.expected) or next(iter(lay.by_width.values()))

    fills: list[Fill] = []
    rejected: list[Rejection] = []
    rows_in = 0
    for offset, values in enumerate(reader, start=2):
        if not any(v.strip() for v in values):
            continue
        rows_in += 1
        raw = ",".join(values)
        loose = {n: v for n, v in zip(names, values, strict=False) if n is not None}
        if not_a_trade(rm, loose):
            rejected.append(Rejection(offset, table.NOT_A_TRADE, raw))
            continue
        cells = cells_of(lay, values)
        if cells is None:
            rejected.append(
                Rejection(offset, f"expected {lay.expected} columns, found {len(values)}", raw)
            )
            continue
        try:
            fills.append(read_row(rm, cells, trader_id=trader_id, raw_hash=raw_hash))
        except RowRejected as exc:
            rejected.append(Rejection(offset, str(exc), raw))
        # As Dhan's and Groww's: an unforeseen failure is a recorded rejection, never a lost row.
        except Exception as exc:  # noqa: BLE001
            rejected.append(Rejection(offset, f"{type(exc).__name__}: {exc}", raw))

    fills.sort(key=lambda f: (f.ts, f.contract_key, f.side.value))
    return ParseResult(
        format_id=rm.adapter_id,
        rows_in=rows_in,
        fills=fills,
        rejected=rejected,
        fees_available=False,  # no mapped broker's file carries charges a fill can hold
    )
