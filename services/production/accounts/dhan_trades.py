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

- Date, Time: ``exchangeTime``, "YYYY-MM-DDTHH:MM:SS" as Dhan's live answer writes it (its docs
  show a space there, and that is read too), taken as IST like the export's times. Its
  ``createTime`` and ``updateTime`` come back "NA".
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
- Dhan's own charges on the trade, after the export's columns (``dhan_tradebook.CHARGED_HEADER``):
  Brokerage ``brokerageCharges``, GST ``serviceTax``, STT ``stt``, SEBI Fees ``sebiTax``, Stamp
  Duty ``stampDuty``, Txn. Charges ``exchangeTransactionCharges``, as Dhan gives them (docs, read
  25 Dec 2026: six floats, none required). The reader keeps them with the trade, so its result is
  after Dhan's real charges, never the rate table's. A trade Dhan sends with none of them (each
  absent or 0), or with one that is not a number of rupees, gets empty cells: its charges are
  worked out from the rate table, as a file's are, and the charges step counts it.

**A record that holds a Global Transactions file** (Dhan Web's day-level download, read alone
or joined with the trade-level file, ``dhan_joined``) is written as the two files joined: the
fetched rows and the earlier trade-level rows as one trade-level part, every earlier Global row as
the other. The join's own rule then decides each day: a day with trade-level fills is read from
them (the fetched fills win, with their times) and that day's Global row is set aside; a Global
day the fetch does not cover is kept as it was. A day both cover keeps the Global row's charges
(Dhan's own, per contract per day, ``dhan_joined``), so a sync never swaps them for the rate
table's, nor for the fetched trades' own: where the two differ, the Global row wins. An earlier
trade-level row is replaced only on a day the fetch brought fills for, so a fetch that reaches
back past what Dhan answers never shortens the record.
"""

from __future__ import annotations

import csv
import io
import re
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from services.production.ctr.adapters import dhan_global, dhan_joined, dhan_tradebook
from services.production.ctr.adapters.table import RowRejected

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
_API_CHARGES = {
    "Brokerage": "brokerageCharges",
    "GST": "serviceTax",
    "STT": "stt",
    "SEBI Fees": "sebiTax",
    "Stamp Duty": "stampDuty",
    "Txn. Charges": "exchangeTransactionCharges",
}
"""Each charge column the record writes, and the Trade History field it is read from."""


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


def _charges(trade: dict) -> list[str]:
    """The trade's own charges, one cell each; every cell empty where Dhan sent none (all absent
    or 0) or one the record can't take as rupees (not a number, or below 0)."""
    fields = [_API_CHARGES[column] for column in dhan_tradebook.CHARGE_COLUMNS]
    given = [_number(trade[f]) if trade.get(f) is not None else Decimal(0) for f in fields]
    if any(g is None or not g.is_finite() or g < 0 for g in given) or not any(given):
        return [""] * len(fields)
    return [format(g, "f") for g in given if g is not None]


def _row(trade: dict) -> list[str]:
    stamp = next(
        (
            s
            for s in (_text(trade.get(f)) for f in ("exchangeTime", "updateTime"))
            if s and s != "NA"
        ),
        "",
    )
    # Dhan's live answer writes "YYYY-MM-DDTHH:MM:SS"; its docs show a space. Both are read.
    day, clock = stamp[:10], stamp[11:]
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
        *_charges(trade),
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
    writer.writerow(dhan_tradebook.CHARGED_HEADER)
    writer.writerows(rows)
    return out.getvalue()


def carries(text: str) -> bool:
    """Whether an earlier file can be carried into a fetched record: it is in the tradebook's own
    shape (Dhan's export, or an earlier fetch with its charges), or empty. A file in another
    broker's shape can't be one record with a fetch."""
    lines = text.lstrip("\ufeff").splitlines()
    return not lines or tuple(h.strip() for h in next(csv.reader(lines[:1]))) in (
        dhan_tradebook.HEADER,
        dhan_tradebook.CHARGED_HEADER,
    )


def _first_cells(text: str) -> tuple[str, ...]:
    lines = text.lstrip("\ufeff").splitlines()
    return tuple(h.strip() for h in next(csv.reader(lines[:1]), [])) if lines else ()


def _parts(text: str) -> dict[str, str] | None:
    """An earlier file by Dhan format: the trade-level file, Global Transactions, or both joined
    (split back into each); None for a file in no Dhan shape."""
    if carries(text):
        return {dhan_tradebook.FORMAT_ID: text}
    first = _first_cells(text)
    if first == dhan_global.HEADER:
        return {dhan_global.FORMAT_ID: text}
    if first == dhan_joined.HEADER:
        return dhan_joined.split(text)
    return None


def joins(text: str) -> bool:
    """Whether an earlier file can be in a fetched record: the trade-level file, Global
    Transactions, or both joined. A file from another broker can't."""
    return _parts(text) is not None


def _rows(text: str) -> list[str]:
    return [line for line in text.lstrip("\ufeff").splitlines()[1:] if line.strip()]


def _held_globals(previous: list[str]) -> list[str]:
    return [
        p[dhan_global.FORMAT_ID] for p in map(_parts, previous) if p and dhan_global.FORMAT_ID in p
    ]


def first_day_held(previous: list[str]) -> date | None:
    """When his record holds a Global file: the first day any of his files holds, so the first
    fetch's timed fills replace the Global days. None when it holds no Global file."""
    if not _held_globals(previous):
        return None
    days: list[date] = []
    for parts in filter(None, map(_parts, previous)):
        for line in _rows(parts.get(dhan_tradebook.FORMAT_ID, "")):
            try:
                days.append(date.fromisoformat(line[:10]))
            except ValueError:
                continue
        for line in _rows(parts.get(dhan_global.FORMAT_ID, "")):
            try:
                days.append(dhan_global.trading_day(next(csv.reader([line]))[0]))
            except (RowRejected, IndexError):
                continue
    return min(days) if days else None


def _joined_record(previous: list[str], fresh: list[str], cutoff: str) -> str:
    """The record as the two files joined (``dhan_joined``): see the module's last paragraph."""
    fetched_days = {line[:10] for line in fresh}
    keep: list[str] = []
    for parts in filter(None, map(_parts, previous)):
        keep.extend(
            line
            for line in _rows(parts.get(dhan_tradebook.FORMAT_ID, ""))
            if line[:10] < cutoff or line[:10] not in fetched_days
        )
    globals_: list[str] = []
    for text in _held_globals(previous):
        globals_.extend(line for line in _rows(text) if line not in globals_)
    trade_text = "\n".join([",".join(dhan_tradebook.CHARGED_HEADER), *fresh, *keep]) + "\n"
    global_text = "\n".join([",".join(dhan_global.HEADER), *globals_]) + "\n"
    return dhan_joined.join(trade_text, global_text)


def record_text(previous: list[str], fetched: str, *, from_day: date) -> str:
    """His record as one tradebook: the earlier files' rows before ``from_day``, then the fetch.

    A day the fetch covers comes from the fetch alone, so a day fetched twice is replaced, not
    added to; a day before it is kept as it was. Only earlier files in the tradebook's own shape
    are carried (``carries``); the fetch checks that every earlier file is, before it calls Dhan,
    so a record it writes is never shorter than the one it read.
    """
    header = ",".join(dhan_tradebook.CHARGED_HEADER)
    cutoff = from_day.isoformat()
    fresh = [line for line in fetched.splitlines()[1:] if line.strip()]
    if _held_globals(previous):
        return _joined_record(previous, fresh, cutoff)
    keep: list[str] = []
    for text in previous:
        if not carries(text):
            continue
        lines = text.lstrip("\ufeff").splitlines()
        keep.extend(line for line in lines[1:] if line.strip() and line[:10] < cutoff)
    return "\n".join([header, *fresh, *keep]) + "\n"
