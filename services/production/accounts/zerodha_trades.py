"""Zerodha's fetched trades, written in the shape of the Console tradebook.

A fetch goes through exactly the intake an upload goes through, so the same trades give the same
record whichever way they arrive. As for Dhan, the way to make that true by construction is to hand
the pipeline the same thing in both cases: Kite's trades are written as the tradebook's rows, under
its full header (the ``read`` header of ``zerodha_filemap.yaml``), and read by the same reader.

One row per trade, keyed by Kite's ``trade_id`` with its ``order_id``, so a trade listed twice is
one row. A trade the reader can't read is still written: the reader records why, as it does for a
file. Nothing is dropped here and nothing is guessed.

Field by field, from Kite's ``GET /trades`` (https://kite.trade/docs/connect/v3/, read 18 Dec 2026):

- symbol: ``tradingsymbol``, the exchange's trading symbol, as Console writes it.
- isin and series: empty. Kite's trade carries neither; a share is read by its segment (EQ), as
  the map's decoder (``symbols.nse_trading_symbol``) reads it.
- trade_date and order_execution_time: ``exchange_timestamp`` (else ``fill_timestamp``),
  "YYYY-MM-DD HH:MM:SS", taken as IST like Console's times. Kite's docs give no zone; this is an
  assumption to check on a consenting live account.
- exchange: Kite's exchange as it came (NSE, BSE, NFO, BFO, MCX, CDS, BCD); the reader reads NFO
  and BFO as NSE and BSE.
- segment: EQ for NSE and BSE, FO for NFO and BFO, COM for MCX, and the currency exchange's own
  name for CDS and BCD, as Console labels its downloads.
- trade_type: ``transaction_type`` in lower case. quantity: ``quantity`` (else ``filled``).
  price: ``average_price``, the trade's own price.
- trade_id, order_id: Kite's. expiry_date: empty, because Kite's trade does not carry it. A weekly
  symbol names its day and an equity derivative's month has the exchange's weekday rule; a
  commodity or currency month has neither, so such a trade is a row the reader refuses with its
  reason, and his Console file reads it.
"""

from __future__ import annotations

import csv
import io
from datetime import date
from decimal import Decimal, InvalidOperation

from services.production.ctr.adapters import symbols
from services.production.ctr.adapters.table import RowRejected
from services.production.ctr.intake import outcomes

_MAP = outcomes.adapter_for("zerodha_tradebook_v1")
assert _MAP is not None and _MAP.read_map is not None  # the Zerodha map is read at import
HEADER: tuple[str, ...] = _MAP.read_map.header.columns
"""Console's full tradebook header, from the Zerodha map: a derivatives download's columns."""
EQUITY_HEADER: tuple[str, ...] = _MAP.read_map.header.required
"""An equity download's header: the same columns without the optional ``expiry_date``."""
HEADERS = (HEADER, EQUITY_HEADER)

_SEGMENTS = {"NSE": "EQ", "BSE": "EQ", "NFO": "FO", "BFO": "FO", "MCX": "COM"}


def _text(value: object) -> str:
    return "" if value is None else str(value).strip()


def _price(value: object) -> str:
    try:
        return format(Decimal(str(value)), "f")
    except (InvalidOperation, ValueError):
        return _text(value)


def _row(trade: dict) -> list[str]:
    stamp = _text(trade.get("exchange_timestamp")) or _text(trade.get("fill_timestamp"))
    day, _, clock = stamp.partition(" ")
    exchange = _text(trade.get("exchange")).upper()
    quantity = trade.get("quantity")
    if quantity in (None, ""):
        quantity = trade.get("filled")
    return [
        _text(trade.get("tradingsymbol")),
        "",
        day,
        exchange,
        _SEGMENTS.get(exchange, exchange),
        "",
        _text(trade.get("transaction_type")).lower(),
        "false",
        _text(quantity),
        _price(trade.get("average_price")),
        _text(trade.get("trade_id")),
        _text(trade.get("order_id")),
        f"{day}T{clock[:8]}" if day and clock else stamp,
        "",
    ]


def _write(rows: list[list[str]]) -> str:
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(HEADER)
    writer.writerows(rows)
    return out.getvalue()


def to_tradebook(trades: list[dict]) -> str:
    """Kite's trades as a Console tradebook: its full header, then one row per trade, in time."""
    seen: set[tuple[str, str]] = set()
    rows: list[list[str]] = []
    for trade in trades:
        identity = (_text(trade.get("trade_id")), _text(trade.get("order_id")))
        if identity != ("", "") and identity in seen:
            continue
        seen.add(identity)
        rows.append(_row(trade))
    rows.sort(key=lambda r: (r[2], r[12]))
    return _write(rows)


def carries(text: str) -> bool:
    """Whether an earlier file can be carried into a fetched Zerodha record: it is a Console
    tradebook (either header), or empty. A file in another broker's shape would be dropped from
    the record a fetch writes, so the fetch stops instead (``broker_fetch._RecordNotCarried``)."""
    lines = text.lstrip("\ufeff").splitlines()
    if not lines:
        return True
    header = tuple(h.strip().lstrip("\ufeff") for h in next(csv.reader(lines[:1])))
    return header in HEADERS


def _rows_of(text: str) -> list[list[str]]:
    """A Console tradebook's rows, each with all fourteen columns; none from another shape."""
    lines = text.lstrip("\ufeff").splitlines()
    if not lines:
        return []
    reader = csv.reader(lines)
    header = tuple(h.strip().lstrip("\ufeff") for h in next(reader))
    if header not in HEADERS:
        return []
    rows = []
    for values in reader:
        if not any(v.strip() for v in values):
            continue
        rows.append([*values, ""] if len(values) == len(EQUITY_HEADER) else values)
    return rows


def _day(row: list[str]) -> date | None:
    try:
        return symbols.read_day(row[2]) if len(row) > 2 else None
    except RowRejected:
        return None


def record_text(previous: list[str], fetched: str, *, from_day: date) -> str:
    """His record as one tradebook: the earlier files' rows before ``from_day``, then the fetch.

    A day the fetch covers comes from the fetch alone, so a day fetched twice is replaced, not
    added to. Only earlier files in Console's own shape are carried; an equity-only download's
    rows get an empty ``expiry_date`` so every row has the full header's columns.
    """
    keep: list[list[str]] = []
    for text in previous:
        for row in _rows_of(text):
            day = _day(row)
            if day is None or day < from_day:
                keep.append(row)
    return _write([*_rows_of(fetched), *keep])
