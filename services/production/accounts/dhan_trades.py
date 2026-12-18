"""Dhan's fetched trades, written in the shape of Dhan's own tradebook export.

A fetch goes through exactly the intake an upload goes through, so the same trades give the same
record whichever way they arrive. The way to make that true by construction is to hand the
pipeline the same thing in both cases: the fetched trades are written as the tradebook's rows,
under its header (``dhan_tradebook.HEADER``), and read by the same reader.

One row per trade, keyed by Dhan's ``exchangeTradeId`` (with ``orderId``), so a trade that comes
back on two pages, or in two fetches of the same day, is one row. A trade the reader can't read
(an unknown segment, a name that is not a contract) is still written as a row: the reader then
records why, as it does for a file. Nothing is dropped here.

Field by field, from Dhan's Trade History response (docs, read 18 Dec 2026):

- Date, Time: ``exchangeTime``, "YYYY-MM-DD HH:MM:SS", taken as IST like the export's times.
  Dhan's docs give no zone; this is an assumption, to be checked on a consenting live account.
- Name: for an option, ``customSymbol`` when it is already "SYMBOL DD MON STRIKE CALL|PUT", as the
  export writes it; otherwise built from its first word, ``drvExpiryDate``, ``drvStrikePrice`` and
  ``drvOptionType``. For anything else, ``customSymbol``.
- Buy/Sell: ``transactionType``. Order: ``productType`` (CNC is the export's DELIVERY).
- Exchange and Segment: from ``exchangeSegment`` (NSE_FNO is NSE, Derivative; MCX_COMM is MCX,
  Commodity; NSE_EQ is NSE, Equity). Any other segment is written as it came, for the reader to
  refuse.
- Quantity/Lot: ``tradedQuantity``. Trade Price: ``tradedPrice`` to two places, rounded half up,
  as the export shows it. Trade Value: quantity times ``tradedPrice``, exact.
- Status: Traded. The history lists executed trades only.

Dhan's per-trade charges (``stt``, ``brokerageCharges`` and the rest) are not carried: the
tradebook has no charges column, so the record is gross either way, as it is for a file.
"""

from __future__ import annotations

import csv
import io
import re
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from services.production.ctr.adapters import dhan_tradebook

_SEGMENTS = {
    "NSE_EQ": ("NSE", "Equity"),
    "BSE_EQ": ("BSE", "Equity"),
    "NSE_FNO": ("NSE", "Derivative"),
    "BSE_FNO": ("BSE", "Derivative"),
    "MCX_COMM": ("MCX", "Commodity"),
}
_PRODUCTS = {"CNC": "DELIVERY"}
_MONTHS = ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC")
_CONTRACT = re.compile(r"^\S+\s+\d{1,2}\s+[A-Za-z]{3}\s+\d+(?:\.\d+)?\s+(?:CALL|PUT)$")
_CENT = Decimal("0.01")


def _text(value: object) -> str:
    return "" if value is None else str(value).strip()


def _number(value: object) -> Decimal | None:
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None


def _name(trade: dict) -> str:
    custom = _text(trade.get("customSymbol")) or _text(trade.get("tradingSymbol"))
    kind = _text(trade.get("drvOptionType")).upper()
    if kind not in ("CALL", "PUT"):
        return custom
    if _CONTRACT.match(custom):
        return custom
    expiry = _text(trade.get("drvExpiryDate"))[:10]
    strike = _number(trade.get("drvStrikePrice"))
    try:
        when = date.fromisoformat(expiry)
    except ValueError:
        return custom
    if not custom or strike is None:
        return custom
    strike_text = format(strike.normalize(), "f")
    return f"{custom.split()[0]} {when.day:02d} {_MONTHS[when.month - 1]} {strike_text} {kind}"


def _row(trade: dict) -> list[str]:
    stamp = _text(trade.get("exchangeTime")) or _text(trade.get("updateTime"))
    day, _, clock = stamp.partition(" ")
    segment = _text(trade.get("exchangeSegment"))
    exchange, label = _SEGMENTS.get(segment, (segment.split("_")[0], segment))
    quantity = _number(trade.get("tradedQuantity"))
    price = _number(trade.get("tradedPrice"))
    product = _text(trade.get("productType"))
    if quantity is None or price is None:
        quoted, value = _text(trade.get("tradedPrice")), ""
    else:
        quoted = str(price.quantize(_CENT, rounding=ROUND_HALF_UP))
        value = format(price * quantity, "f")
    return [
        day,
        clock[:8],
        _name(trade),
        _text(trade.get("transactionType")).upper(),
        _PRODUCTS.get(product, product),
        exchange,
        label,
        _text(trade.get("tradedQuantity")),
        quoted,
        value,
        "Traded",
    ]


def _identity(trade: dict) -> tuple[str, str]:
    return _text(trade.get("exchangeTradeId")), _text(trade.get("orderId"))


def to_tradebook(trades: list[dict]) -> str:
    """The trades as a Dhan tradebook file: its header, then one row per trade, newest first."""
    seen: set[tuple[str, str]] = set()
    rows: list[list[str]] = []
    for trade in trades:
        identity = _identity(trade)
        if identity != ("", "") and identity in seen:
            continue
        seen.add(identity)
        rows.append(_row(trade))
    rows.sort(key=lambda r: (r[0], r[1]), reverse=True)
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(dhan_tradebook.HEADER)
    writer.writerows(rows)
    return out.getvalue()


def carries(text: str) -> bool:
    """Whether an earlier file can be carried into a fetched record: it is in the tradebook's own
    shape, or empty. A file in another broker's shape can't be one record with a fetch."""
    lines = text.lstrip("\ufeff").splitlines()
    return not lines or tuple(h.strip() for h in next(csv.reader(lines[:1]))) == (
        dhan_tradebook.HEADER
    )


def record_text(previous: list[str], fetched: str, *, from_day: date) -> str:
    """His record as one tradebook: the earlier files' rows before ``from_day``, then the fetch.

    A day the fetch covers comes from the fetch alone, so a day fetched twice is replaced, not
    added to; a day before it is kept as it was. Only earlier files in the tradebook's own shape
    are carried (``carries``); the fetch checks that every earlier file is, before it calls Dhan,
    so a record it writes is never shorter than the one it read.
    """
    header = ",".join(dhan_tradebook.HEADER)
    keep: list[str] = []
    cutoff = from_day.isoformat()
    for text in previous:
        if not carries(text):
            continue
        lines = text.lstrip("\ufeff").splitlines()
        keep.extend(line for line in lines[1:] if line.strip() and line[:10] < cutoff)
    fresh = [line for line in fetched.splitlines()[1:] if line.strip()]
    return "\n".join([header, *fresh, *keep]) + "\n"
