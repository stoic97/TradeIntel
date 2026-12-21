"""Fyers' fetched trades, written in the shape of the Trade Book CSV.

A fetch goes through exactly the intake an upload goes through, so the same trades give the same
record whichever way they arrive. As for Dhan and Zerodha, the way to make that true by
construction is to hand the pipeline the same thing in both cases: Fyers' trades are written as
the Trade Book's rows, under its header (the ``read`` header of ``fyers_filemap.yaml``), and read
by the same verified reader.

One row per trade, keyed by Fyers' ``orderNumber`` with its ``tradeNumber``, so a trade listed
twice is one row. A trade the reader can't read is still written: the reader records why, as it
does for a file (a Capital Market row, for one, is refused by name: the reader keeps Derivatives
and Commodity). Nothing is dropped here and nothing is guessed.

Field by field, from Fyers' trade book (https://fyers.in/api-docs/v3/api/trading/trade-book/
get-trades/ and the Appendix's segments, exchanges and symbol format, read 20 Dec 2026):

- Name: ``symbol`` without its exchange prefix (``NSE:NIFTY26N1724000CE`` is the Trade Book's
  ``NIFTY26N1724000CE``); a Capital Market symbol also loses its series (``NSE:SBIN-EQ``, SBIN).
- Date and time: ``orderDateTime``, in IST, written as the Trade Book writes it
  ("13 Nov 2026, 03:10:00 PM"). Fyers' table says DD-MM-YYYY and its sample says DD-Mon-YYYY, so
  both are read; a time neither reads is written as it came, and the reader says why.
- Side: ``side``, 1 is BUY and -1 is SELL.
- Product type: ``productType``, with INTRADAY written as the Trade Book writes it, "Intraday".
  This one matters: the reconstruction reads a product spelled "INTRADAY" as a same-day close,
  and an uploaded Trade Book never spells it so; any other product (MARGIN, CNC, MTF) is written
  as it came, and reads the same as the file's words for it.
- Qty, Traded price, Total value: ``tradedQty``, ``tradePrice``, ``tradeValue``.
- Segment: ``segment`` by Fyers' codes, in the Trade Book's words: 10 Capital Market,
  11 Derivatives, 12 Currency Derivatives, 20 Commodity.
- Exchange order ID: ``exchangeOrderNo``. FYERS order ID: ``orderNumber``.
"""

from __future__ import annotations

import csv
import io
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo

from services.production.ctr.intake import outcomes

_MAP = outcomes.adapter_for("fyers_tradebook_v1")
assert _MAP is not None and _MAP.read_map is not None  # the Fyers map is read at import
HEADER: tuple[str, ...] = _MAP.read_map.header.columns
"""The Trade Book's header, from the Fyers map."""
ALIASES: dict[str, str] = dict(_MAP.read_map.header.aliases)
"""Another spelling of a column the reader also reads (the header the public readers recorded)."""

IST = ZoneInfo("Asia/Kolkata")
STAMP = "%d %b %Y, %I:%M:%S %p"
"""How the Trade Book writes a trade's time: "13 Nov 2026, 03:10:00 PM"."""
_FYERS_STAMPS = ("%d-%b-%Y %H:%M:%S", "%d-%m-%Y %H:%M:%S")

_SEGMENTS = {10: "Capital Market", 11: "Derivatives", 12: "Currency Derivatives", 20: "Commodity"}
_CAPITAL_MARKET = 10
_SIDES = {1: "BUY", -1: "SELL"}
_PRODUCTS = {"INTRADAY": "Intraday"}
_NEVER = datetime.min.replace(tzinfo=IST)
"""Where a row whose time can't be read sorts: first."""


def _text(value: object) -> str:
    return "" if value is None else str(value).strip()


def _number(value: object) -> str:
    try:
        return format(Decimal(str(value)), "f")
    except (InvalidOperation, ValueError):
        return _text(value)


def _code(value: object) -> int | None:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return None


def _when(value: object) -> str:
    """Fyers' trade time as the Trade Book writes it; as it came where it can't be read."""
    if isinstance(value, int | float) and not isinstance(value, bool):
        return datetime.fromtimestamp(value, IST).strftime(STAMP)
    raw = _text(value)
    for form in _FYERS_STAMPS:
        try:
            return datetime.strptime(raw, form).replace(tzinfo=IST).strftime(STAMP)
        except ValueError:
            continue
    return raw


def _name(symbol: object, segment: int | None) -> str:
    name = _text(symbol).partition(":")[2] or _text(symbol)
    if segment == _CAPITAL_MARKET and "-" in name:
        name = name.rsplit("-", 1)[0]
    return name


def _row(trade: dict) -> list[str]:
    segment = _code(trade.get("segment"))
    side = _code(trade.get("side"))
    return [
        _name(trade.get("symbol"), segment),
        _when(trade.get("orderDateTime")),
        _SIDES.get(side, _text(trade.get("side"))) if side is not None else "",
        _PRODUCTS.get(_text(trade.get("productType")).upper(), _text(trade.get("productType"))),
        _text(trade.get("tradedQty")),
        _number(trade.get("tradePrice")),
        _number(trade.get("tradeValue")),
        _SEGMENTS.get(segment, _text(trade.get("segment"))) if segment is not None else "",
        _text(trade.get("exchangeOrderNo")),
        _text(trade.get("orderNumber")),
    ]


def _write(rows: list[list[str]]) -> str:
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(HEADER)
    writer.writerows(rows)
    return out.getvalue()


def _moment(row: list[str]) -> datetime | None:
    try:
        return datetime.strptime(row[1], STAMP).replace(tzinfo=IST) if len(row) > 1 else None
    except ValueError:
        return None


def _day(row: list[str]) -> date | None:
    moment = _moment(row)
    return moment.date() if moment is not None else None


def to_tradebook(trades: list[dict]) -> str:
    """Fyers' trades as a Trade Book: its header, then one row per trade, in time."""
    seen: set[tuple[str, str]] = set()
    rows: list[list[str]] = []
    for trade in trades:
        identity = (_text(trade.get("orderNumber")), _text(trade.get("tradeNumber")))
        if identity != ("", "") and identity in seen:
            continue
        seen.add(identity)
        rows.append(_row(trade))
    rows.sort(key=lambda r: (_moment(r) or _NEVER, r[9]))
    return _write(rows)


def _columns(cells: list[str]) -> list[str]:
    return [ALIASES.get(c.strip().lstrip("﻿"), c.strip().lstrip("﻿")) for c in cells]


def _table(text: str) -> tuple[list[str], list[list[str]]] | None:
    """The Trade Book's header (in the map's words) and its rows, after any report preamble; None
    for a text in another shape."""
    rows = list(csv.reader(text.lstrip("﻿").splitlines()))
    for at, cells in enumerate(rows):
        columns = _columns(cells)
        if set(HEADER) <= set(columns):
            return columns, rows[at + 1 :]
    return None


def carries(text: str) -> bool:
    """Whether an earlier file can be carried into a fetched Fyers record: it is a Trade Book
    (either header, with or without its report preamble), or empty. A file in another broker's
    shape would be dropped from the record a fetch writes, so the fetch stops instead
    (``broker_fetch._RecordNotCarried``)."""
    if not text.strip():
        return True
    return _table(text) is not None


def _rows_of(text: str) -> list[list[str]]:
    """A Trade Book's rows, each in the map's column order; none from another shape."""
    table = _table(text)
    if table is None:
        return []
    columns, body = table
    rows = []
    for values in body:
        if not any(v.strip() for v in values):
            continue
        cells = dict(zip(columns, values, strict=False))
        rows.append([cells.get(column, "") for column in HEADER])
    return rows


def fetched_days(text: str) -> list[date]:
    """The trade dates of a Trade Book; a row whose time can't be read is left to the reader."""
    return [day for row in _rows_of(text) if (day := _day(row)) is not None]


def record_text(previous: list[str], fetched: str, *, from_day: date) -> str:
    """His record as one Trade Book: the earlier files' rows before ``from_day``, then the fetch.

    A day the fetch covers comes from the fetch alone, so a day fetched twice is replaced, not
    added to. Only earlier files in the Trade Book's own shape are carried, each written under
    the map's header.
    """
    keep: list[list[str]] = []
    for text in previous:
        for row in _rows_of(text):
            day = _day(row)
            if day is None or day < from_day:
                keep.append(row)
    return _write([*_rows_of(fetched), *keep])
