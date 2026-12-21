"""Upstox's fetched trades, written in the shape of Upstox's own trade report.

A fetch goes through exactly the intake an upload goes through, so the same trades give the same
record whichever way they arrive. The way to make that true by construction is to hand the
pipeline the same thing in both cases: the fetched trades are written as the trade report's rows,
under its header (the ``read`` header of ``upstox_filemap.yaml``), and read by the same reader.

One row per trade, keyed by ``trade_id``, so a trade listed twice is one row. A trade the reader
can't read (a future, an exchange it doesn't know, a symbol in a form not seen) is still written
as a row, and the reader records why, as it does for a file. Nothing is dropped and nothing is
guessed here.

Field by field, from Upstox's Get Trades response (docs, read 18 Dec 2026), into the report's
columns as the reader reads them:

- Date and Trade Time: ``exchange_timestamp``, the day, the month's short name, the year and
  the clock ("%d-%b-%Y %H:%M:%S"), IST like the report's times, written day-first (dd-mm-yyyy)
  and as HH:MM:SS.
- Exchange and Segment: ``exchange`` NSE or BSE is the cash market (EQ); NFO is NSE's F&O, written
  FON with segment FO, as the report writes it; BFO is BSE's, FOB. Any other is written as it
  came, for the reader to refuse.
- Company and Scrip Code: for a share, ``trading_symbol`` without its series ("GMRINFRA-EQ" is
  GMRINFRA). For an option, the underlying from ``trading_symbol`` in Upstox's instrument form
  (its Instruments page: "IDEA 22 CE 25 JAN 24", that is underlying, strike, CE or PE, then the
  expiry's day, month and two-digit year).
- Instrument Type: European Call or European Put, as the report writes them; Strike Price; and
  Expiry, day-first, from the same symbol.
- Trade Num: ``trade_id``. Side: ``transaction_type``. Quantity: ``quantity``. Price:
  ``average_price``. Amount: quantity times price, exact.

How far back a connection reaches: Get Trades lists today's trades only. Upstox's Trade History
(``/v2/charges/historical-trades``) reaches three financial years back, but gives each trade's
date and no time of day ("trade_date" : "2023-03-28"), and the record needs the time: a trip's
entry and exit, and which came first in a day, are read from it. So a connection fills his record
from the day he connects, and his downloaded trade report fills the days before, as the connect
tab says before he connects.
"""

from __future__ import annotations

import csv
import io
import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from services.production.ctr.adapters import excel_cells
from services.production.ctr.intake import outcomes

_MAP = outcomes.adapter_for("upstox_trades_v1")
assert _MAP is not None and _MAP.read_map is not None  # the Upstox map is read at import
assert _MAP.read_map.timestamp.date is not None  # the report gives its date and time apart
HEADER: tuple[str, ...] = _MAP.read_map.header.columns
"""The trade report's header, from the Upstox map."""
DATE_FORMS: tuple[str, ...] = _MAP.read_map.timestamp.date.formats
"""The forms the reader takes a report's Date in, from the same map."""

_VENUES = {
    "NSE": ("NSE", "EQ"),
    "BSE": ("BSE", "EQ"),
    "NFO": ("FON", "FO"),
    "BFO": ("FOB", "FO"),
}
_KINDS = {"CE": "European Call", "PE": "European Put"}
_MONTHS = ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC")
_OPTION = re.compile(
    r"^(?P<under>\S+(?:\s\S+)*?)\s+(?P<strike>\d+(?:\.\d+)?)\s+(?P<kind>CE|PE)\s+"
    r"(?P<day>\d{1,2})\s+(?P<mon>[A-Z]{3})\s+(?P<yy>\d{2})$"
)
_SERIES = re.compile(r"-(?:EQ|BE|BZ|SM|ST)$")


def _text(value: object) -> str:
    return "" if value is None else str(value).strip()


def _number(value: object) -> Decimal | None:
    try:
        got = Decimal(str(value).strip())
    except (InvalidOperation, ValueError):
        return None
    return got if got.is_finite() else None


def _when(stamp: str) -> tuple[str, str]:
    try:
        # Upstox writes the exchange's time in India with no zone; the reader attaches IST.
        at = datetime.strptime(stamp, "%d-%b-%Y %H:%M:%S")  # noqa: DTZ007
    except ValueError:
        return stamp, ""
    return f"{at.day:02d}-{at.month:02d}-{at.year}", at.time().isoformat(timespec="seconds")


def _instrument(symbol: str, segment: str) -> tuple[str, str, str, str]:
    """(scrip code, instrument type, strike, expiry) from Upstox's trading symbol."""
    upper = " ".join(symbol.upper().split())
    if segment != "FO":
        return _SERIES.sub("", upper), "", "", ""
    found = _OPTION.match(upper)
    if found is None or found["mon"] not in _MONTHS:
        # Not an option in the form seen: written as it came, for the reader to refuse.
        return upper, upper, "", ""
    month = _MONTHS.index(found["mon"]) + 1
    expiry = f"{int(found['day']):02d}-{month:02d}-20{found['yy']}"
    return found["under"], _KINDS[found["kind"]], found["strike"], expiry


def _row(trade: dict) -> list[str]:
    day, clock = _when(_text(trade.get("exchange_timestamp")))
    venue = _text(trade.get("exchange")).upper()
    exchange, segment = _VENUES.get(venue, (venue, venue))
    symbol = _text(trade.get("trading_symbol")) or _text(trade.get("tradingsymbol"))
    scrip, kind, strike, expiry = _instrument(symbol, segment)
    quantity = _number(trade.get("quantity"))
    price = _number(trade.get("average_price"))
    amount = "" if quantity is None or price is None else format(price * quantity, "f")
    by_column = {
        "Date": day,
        "Company": scrip,
        "Amount": amount,
        "Exchange": exchange,
        "Segment": segment,
        "Scrip Code": scrip,
        "Instrument Type": kind,
        "Strike Price": strike,
        "Expiry": expiry,
        "Trade Num": _text(trade.get("trade_id")),
        "Trade Time": clock,
        "Side": _text(trade.get("transaction_type")).upper(),
        "Quantity": _text(trade.get("quantity")),
        "Price": _text(trade.get("average_price")),
    }
    return [by_column[name] for name in HEADER]


def _write(rows: list[list[str]]) -> str:
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(HEADER)
    writer.writerows(rows)
    return out.getvalue()


def to_report(trades: list[dict]) -> str:
    """Upstox's trades as its trade report: the report's header, then one row per trade."""
    seen: set[str] = set()
    rows: list[list[str]] = []
    for trade in trades:
        key = _text(trade.get("trade_id"))
        if key and key in seen:
            continue
        if key:
            seen.add(key)
        rows.append(_row(trade))
    return _write(rows)


def _rows_of(text: str) -> list[list[str]]:
    """A trade report's rows under its header, as the reader reads them; none from another
    shape."""
    lines = text.lstrip("\ufeff").splitlines()
    if not lines:
        return []
    reader = csv.reader(lines)
    if tuple(h.strip().lstrip("\ufeff") for h in next(reader)) != HEADER:
        return []
    return [values for values in reader if any(v.strip() for v in values)]


def carries(text: str) -> bool:
    """Whether a file of his record is in the trade report's shape, so its rows can be carried."""
    lines = text.lstrip("\ufeff").splitlines()
    if not lines:
        return False
    header = tuple(h.strip().lstrip("\ufeff") for h in next(csv.reader(lines[:1])))
    return header == HEADER


def _day(row: list[str]) -> date | None:
    return excel_cells.day_of(row[0], DATE_FORMS) if row else None


def days_in(text: str) -> list[date]:
    """The trade days of a report's rows; a row whose date can't be read is left to the reader."""
    return [d for d in (_day(row) for row in _rows_of(text)) if d is not None]


def record_text(previous: list[str], fetched: str, *, from_day: date) -> str:
    """His record as one trade report: the earlier files' rows before ``from_day``, then the fetch.

    A day the fetch covers comes from the fetch alone, so a day fetched twice is replaced, not
    added to; a day before it is kept as it was. Only earlier files in the report's own shape are
    carried; a file in another broker's shape can't be one record with this one.
    """
    keep: list[list[str]] = []
    for text in previous:
        for row in _rows_of(text):
            day = _day(row)
            if day is None or day < from_day:
                keep.append(row)
    return _write([*_rows_of(fetched), *keep])
