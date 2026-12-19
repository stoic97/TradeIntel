"""A broker file's ``read:`` section: how its columns become fills, declared as data.

Each ``*_filemap.yaml`` that a map reads carries this section. It is checked against the
schema below when the map loads, which is at start-up (``outcomes`` builds its registry on
import), so a bad map stops the app with the field named and never fails on a trader's upload.
What the section declares:

* **header**: the columns, in the order the record's text is written in. Every one is
  required unless it is ``optional``. Names are matched after :func:`normalise` (case, spaces,
  punctuation), column order is free, extra columns are allowed and left out. ``aliases`` are
  other names the broker's own files use for a column.
* **rows**: rows refused with a reason before anything is read (``refuse``), and the rows kept
  (``keep``), each by a column's value.
* **not_a_trade**: the broker's own lines under the header, a note or an offsetting entry. They
  are counted and set aside with ``table.NOT_A_TRADE``, never read as fills.
* **timestamp**: one column, or a date and a time column; the formats; the time zone.
* **side**, **quantity**, **price**, **exchange**, **product**: the columns and their words.
* **instrument**: one named symbol decoder (``symbols.DECODERS``, the only code) and the columns
  it reads, by role.
* **trade_id** or **overlap**: how files of the same record are read together.
* **fixture** and **golden**: the made-up file every map ships with, and the committed output
  it gives. A map without them does not load.

A reason is a template filled from the row: ``{raw}`` is the step's cell as written, ``{cell}``
the same stripped, ``{label}`` stripped and upper case, ``{cells[Name]}`` and ``{labels[Name]}``
any column's; a price step adds ``{price}``, ``{value}``, ``{quantity}``, ``{each}``,
``{column}`` and ``{side}``, a timestamp step ``{error}``. A broker's own words stay its own.
"""

from __future__ import annotations

import re
import string
from collections.abc import Iterable, Mapping
from typing import Any, Literal, get_args

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

Step = Literal["side", "exchange", "timestamp", "instrument", "quantity", "price"]
STEPS: tuple[Step, ...] = get_args(Step)
"""What a row is read for, in the default order: the first that fails gives the row's reason."""

_PUNCTUATION = re.compile(r"[^0-9a-z]+")


def normalise(name: str) -> str:
    """A column name as selection compares it: lower case, every run of anything that is
    not a letter or a digit one space, no space at either end."""
    return _PUNCTUATION.sub(" ", name.lstrip("﻿").lower()).strip()


class _Section(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Header(_Section):
    columns: tuple[str, ...] = Field(min_length=1)
    optional: tuple[str, ...] = ()
    aliases: dict[str, str] = Field(default_factory=dict)
    strip: bool = False
    """Whether every cell is read with the spaces around it taken off, so a reason quotes it
    so; otherwise a reason quotes a cell as the file wrote it."""

    @model_validator(mode="after")
    def _names(self) -> Header:
        seen = [normalise(c) for c in self.columns]
        if len(set(seen)) != len(seen):
            raise ValueError("two columns are the same name once normalised")
        for name in self.optional:
            if name not in self.columns:
                raise ValueError(f"optional column {name!r} is not one of the columns")
        for alias, column in self.aliases.items():
            if column not in self.columns:
                raise ValueError(f"alias {alias!r} names {column!r}, which is not a column")
            if normalise(alias) in seen:
                raise ValueError(f"alias {alias!r} is already a column's own name")
        return self

    @property
    def required(self) -> tuple[str, ...]:
        return tuple(c for c in self.columns if c not in self.optional)


class Condition(_Section):
    """A test of one column's cell, stripped; text is compared in upper case."""

    column: str
    equals: str | None = None
    starts_with: str | None = None
    ends_with: str | None = None
    one_of: tuple[str, ...] | None = None
    empty: bool | None = None
    positive_number: bool | None = None

    @model_validator(mode="after")
    def _one_test(self) -> Condition:
        tests = [self.equals, self.starts_with, self.ends_with, self.one_of, self.empty,
                 self.positive_number]  # fmt: skip
        if sum(t is not None for t in tests) != 1:
            raise ValueError("a condition makes exactly one test")
        return self


class NotATrade(_Section):
    """One kind of line the broker writes that is not a trade: every test must hold."""

    fewer_filled_cells_than: int | None = None
    all: tuple[Condition, ...] = ()

    @model_validator(mode="after")
    def _something(self) -> NotATrade:
        if self.fewer_filled_cells_than is None and not self.all:
            raise ValueError("a not_a_trade rule needs a test")
        return self


class Refusal(_Section):
    when: Condition
    reason: str


class Keep(_Section):
    column: str
    one_of: tuple[str, ...] = Field(min_length=1)
    otherwise: str


class Rows(_Section):
    refuse: tuple[Refusal, ...] = ()
    keep: Keep | None = None


class Clock(_Section):
    column: str
    formats: tuple[str, ...] = Field(min_length=1)
    unreadable: str


class Timestamp(_Section):
    """One column holding date and time, or ``date`` plus ``time`` columns."""

    column: str | None = None
    formats: tuple[str, ...] = ()
    day_formats: tuple[str, ...] = ()
    """Formats of the day alone, used only to place a row on its trading day (``overlap``)."""
    excel_serial: bool = False
    """A workbook may store the moment as Excel's day number, its time as the fraction."""
    serial_without_time: Literal["midnight", "refuse"] = "refuse"
    empty: str | None = None
    unreadable: str | None = None
    date: Clock | None = None
    time: Clock | None = None
    zone: str = "Asia/Kolkata"

    @model_validator(mode="after")
    def _one_way(self) -> Timestamp:
        if (self.column is None) == (self.date is None or self.time is None):
            raise ValueError("give either column (with formats) or both date and time")
        if self.column is not None and (not self.formats or self.unreadable is None):
            raise ValueError("a timestamp column needs its formats and an unreadable reason")
        return self


class SideSpec(_Section):
    column: str
    buy: tuple[str, ...] = Field(min_length=1)
    sell: tuple[str, ...] = Field(min_length=1)
    unknown: str


class Quantity(_Section):
    column: str
    unit: Literal["units", "lots"] = "units"
    """``lots``: the column counts lots; the reader multiplies each by its contract's lot size
    from the instrument profiles, so a fill's quantity is always in units."""


class Price(_Section):
    """The trade's price: one column, or one per side; with or without the trade's total."""

    column: str | None = None
    by_side: dict[Literal["buy", "sell"], str] | None = None
    value: str | None = None
    """The trade's total, where the broker writes one."""
    positive: tuple[Literal["price", "value"], ...] = ("price",)
    not_positive: str
    agree: Literal["paisa", "rounds_to_price"] | None = None
    """How the total and the price must agree: within a paisa of quantity x price, or the
    total over the quantity rounding to the price."""
    disagree: str | None = None
    fill_price: Literal["price", "value_over_quantity"] = "price"
    quoted: bool = False
    """Whether the price as the broker quoted it is kept beside the one the fill is read at."""

    @model_validator(mode="after")
    def _shape(self) -> Price:
        if (self.column is None) == (self.by_side is None):
            raise ValueError("give either column or by_side")
        if self.by_side is not None and set(self.by_side) != {"buy", "sell"}:
            raise ValueError("by_side names a column for buy and for sell")
        if self.value is None and (
            "value" in self.positive or self.agree or self.fill_price != "price"
        ):
            raise ValueError("a check on the trade's total needs its value column")
        if (self.agree is None) != (self.disagree is None):
            raise ValueError("agree and disagree come together")
        return self


class Exchange(_Section):
    """The exchange from one column, or from several read together (joined by a space)."""

    columns: tuple[str, ...] = Field(min_length=1)
    aliases: dict[str, str] = Field(min_length=1)
    unknown: str


class Instrument(_Section):
    decoder: str
    columns: dict[str, str] = Field(default_factory=dict)


class TradeId(_Section):
    """A broker whose rows carry a trade id: a repeat is provably the same trade."""

    column: str
    identity: tuple[str, ...] = Field(min_length=1)
    """The row's identity, column by column; ``:upper`` upper-cases a cell, ``:day`` reads it
    as a day, ISO text or a workbook's day number (its ISO date, or the cell when it is none)."""


class Overlap(_Section):
    """A broker that gives one file per period: a row's trading day and this column."""

    by: Literal["trading_day"] = "trading_day"
    with_: str = Field(alias="with")


class ReadMap(_Section):
    """A ``read:`` section, checked."""

    broker_id: str
    """The broker as a fill records it (``zerodha``)."""
    file: tuple[Literal["csv", "xlsx"], ...] = Field(min_length=1)
    header: Header
    order: tuple[Step, ...] = STEPS
    rows: Rows = Rows()
    not_a_trade: tuple[NotATrade, ...] = ()
    timestamp: Timestamp
    side: SideSpec
    quantity: Quantity
    price: Price
    exchange: Exchange | None = None
    product: str | None = None
    instrument: Instrument
    trade_id: TradeId | None = None
    overlap: Overlap | None = None
    fixture: str
    golden: str

    adapter_id: str = ""
    """Filled from the map's own ``adapter_id``; not written in the section."""

    @model_validator(mode="after")
    def _steps_once(self) -> ReadMap:
        if sorted(self.order) != sorted(set(self.order)):
            raise ValueError("order names a step twice")
        if self.trade_id is not None and self.overlap is not None:
            raise ValueError("give trade_id or overlap, not both")
        return self


def _columns_named(rm: ReadMap) -> Iterable[tuple[str, str]]:
    """Every (field, column) the section names, for the check that each is a column."""
    if rm.timestamp.column is not None:
        yield "read.timestamp.column", rm.timestamp.column
    for part in ("date", "time"):
        clock = getattr(rm.timestamp, part)
        if clock is not None:
            yield f"read.timestamp.{part}.column", clock.column
    yield "read.side.column", rm.side.column
    yield "read.quantity.column", rm.quantity.column
    if rm.price.column is not None:
        yield "read.price.column", rm.price.column
    for side, column in (rm.price.by_side or {}).items():
        yield f"read.price.by_side.{side}", column
    if rm.price.value is not None:
        yield "read.price.value", rm.price.value
    if rm.exchange is not None:
        for column in rm.exchange.columns:
            yield "read.exchange.columns", column
    if rm.product is not None:
        yield "read.product", rm.product
    for role, column in rm.instrument.columns.items():
        yield f"read.instrument.columns.{role}", column
    for i, refusal in enumerate(rm.rows.refuse):
        yield f"read.rows.refuse.{i}.when.column", refusal.when.column
    if rm.rows.keep is not None:
        yield "read.rows.keep.column", rm.rows.keep.column
    for i, rule in enumerate(rm.not_a_trade):
        for condition in rule.all:
            yield f"read.not_a_trade.{i}.all.column", condition.column
    if rm.trade_id is not None:
        yield "read.trade_id.column", rm.trade_id.column
        for part in rm.trade_id.identity:
            yield "read.trade_id.identity", part.split(":", 1)[0]
    if rm.overlap is not None:
        yield "read.overlap.with", rm.overlap.with_


_PLACES = {
    "raw": "",
    "cell": "",
    "label": "",
    "error": "",
    "price": 0,
    "value": 0,
    "quantity": 0,
    "each": 0,
    "column": "",
    "side": "",
}


def _templates(rm: ReadMap) -> Iterable[tuple[str, str]]:
    yield "read.side.unknown", rm.side.unknown
    yield "read.price.not_positive", rm.price.not_positive
    if rm.price.disagree is not None:
        yield "read.price.disagree", rm.price.disagree
    if rm.exchange is not None:
        yield "read.exchange.unknown", rm.exchange.unknown
    for name in ("empty", "unreadable"):
        if getattr(rm.timestamp, name) is not None:
            yield f"read.timestamp.{name}", getattr(rm.timestamp, name)
    for part in ("date", "time"):
        clock = getattr(rm.timestamp, part)
        if clock is not None:
            yield f"read.timestamp.{part}.unreadable", clock.unreadable
    for i, refusal in enumerate(rm.rows.refuse):
        yield f"read.rows.refuse.{i}.reason", refusal.reason
    if rm.rows.keep is not None:
        yield "read.rows.keep.otherwise", rm.rows.keep.otherwise


def _check_template(field: str, template: str, columns: tuple[str, ...]) -> str | None:
    """Fill the template with stand-ins; the field's error, or None when it fills."""
    cells = dict.fromkeys(columns, "")
    try:
        template.format_map({**_PLACES, "cells": cells, "labels": cells})
    except (KeyError, IndexError, ValueError, AttributeError) as exc:
        return f"{field}: the reason {template!r} cannot be filled ({type(exc).__name__}: {exc})"
    for _, name, _, _ in string.Formatter().parse(template):
        if name and name.split("[", 1)[0] in ("cells", "labels"):
            inside = name.split("[", 1)[1].rstrip("]")
            if inside not in columns:
                return f"{field}: the reason names {inside!r}, which is not a column"
    return None


def parse_section(raw: Any, *, where: str, adapter_id: str) -> ReadMap:
    """The ``read:`` section of the map at ``where``, checked, or :class:`InvalidFileMap` with the
    field named. The decoder must be in the registry and given every column it reads."""
    from services.production.ctr.adapters import symbols
    from services.production.ctr.adapters.filemap import InvalidFileMap

    if not isinstance(raw, Mapping):
        raise InvalidFileMap(f"{where}: read: expected a mapping")
    try:
        rm = ReadMap.model_validate({**raw, "adapter_id": adapter_id})
    except ValidationError as exc:
        first = exc.errors()[0]
        field = ".".join(["read", *(str(p) for p in first["loc"])])
        raise InvalidFileMap(f"{where}: {field}: {first['msg']}") from exc

    columns = rm.header.columns
    for field, column in _columns_named(rm):
        if column not in columns:
            raise InvalidFileMap(f"{where}: {field}: {column!r} is not one of the header's columns")
    for field, template in _templates(rm):
        problem = _check_template(field, template, columns)
        if problem is not None:
            raise InvalidFileMap(f"{where}: {problem}")
    if rm.quantity.unit == "lots" and (
        "instrument" not in rm.order
        or "quantity" not in rm.order
        or rm.order.index("instrument") > rm.order.index("quantity")
    ):
        raise InvalidFileMap(
            f"{where}: read.order: a quantity in lots is read after the instrument, whose lot "
            "size it is multiplied by"
        )
    decoder = symbols.DECODERS.get(rm.instrument.decoder)
    if decoder is None:
        raise InvalidFileMap(
            f"{where}: read.instrument.decoder: {rm.instrument.decoder!r} is not in the registry "
            f"({', '.join(sorted(symbols.DECODERS))})"
        )
    missing = [r for r in decoder.roles if r not in rm.instrument.columns]
    unknown = [r for r in rm.instrument.columns if r not in decoder.roles]
    if missing or unknown:
        raise InvalidFileMap(
            f"{where}: read.instrument.columns: {rm.instrument.decoder} reads "
            f"{', '.join(decoder.roles)}; missing {missing}, not its own {unknown}"
        )
    if rm.exchange is None and not decoder.gives_exchange:
        raise InvalidFileMap(
            f"{where}: read.exchange: {rm.instrument.decoder} does not give the exchange, "
            "so the map must"
        )
    return rm


def resolve(rm: ReadMap, found: Iterable[str]) -> list[str | None]:
    """Each found column as the map's own column, or None for one the map does not have.
    A column named twice (by its name and an alias) is read from its first."""
    own = {normalise(c): c for c in rm.header.columns}
    own.update({normalise(a): c for a, c in rm.header.aliases.items()})
    taken: set[str] = set()
    out: list[str | None] = []
    for name in found:
        column = own.get(normalise(name))
        if column is None or column in taken:
            out.append(None)
            continue
        taken.add(column)
        out.append(column)
    return out


def matches(rm: ReadMap, found: Iterable[str]) -> bool:
    """Whether a header holds every column the map requires, in any order, among others."""
    return set(rm.header.required) <= {c for c in resolve(rm, found) if c is not None}


def own_shapes(rm: ReadMap) -> list[tuple[str, ...]]:
    """The headers the broker's own files carry: every column, and the required ones only;
    each also under every alias the map knows."""
    shapes = [rm.header.columns, rm.header.required]
    for alias, column in rm.header.aliases.items():
        shapes += [tuple(alias if c == column else c for c in s) for s in list(shapes)]
    return list(dict.fromkeys(shapes))


def overlaps(maps: Iterable[ReadMap]) -> list[tuple[str, str]]:
    """Pairs (a, b) where a file in b's own shape holds every column a requires, so the two
    could match the same broker's file. Empty is the rule: selection is never a coin toss."""
    listed = list(maps)
    found: list[tuple[str, str]] = []
    for i, a in enumerate(listed):
        for j, b in enumerate(listed):
            if i != j and any(matches(a, shape) for shape in own_shapes(b)):
                found.append((a.adapter_id, b.adapter_id))
    return found
