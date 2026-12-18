"""Groww's fetched orders, written in the shape of Groww's own order-history download.

A fetch goes through exactly the intake an upload goes through, so the same orders give the same
record whichever way they arrive. As for Dhan, the way to make that true by construction is to
hand the pipeline the same thing in both cases: the fetched orders are written as the download's
rows, under its header (``groww_orders.HEADER``), and read by the same reader.

One row per executed order, as in the download, keyed by ``groww_order_id``, so an order that comes
back on two pages, or in two fetches of the same day, is one row. Field by field, from Groww's Get
Order List and Get Trades for Order responses (https://groww.in/trade-api/docs/curl, read
18 Dec 2026):

- Stock name and Symbol: ``trading_symbol``. The API gives no company name; the reader takes the
  instrument from Symbol, and Groww's own contract form (``NSE-NIFTY-18Nov25-26000-CE``) carries
  its expiry day, so the name is not needed to find one.
- ISIN and Exchange Order Id: from the order's first trade (``isin``, ``exchange_order_id``).
- Type: ``transaction_type``. Exchange: ``exchange``.
- Quantity and Value: the order's trades added up, quantity times ``price`` for each, exact. The
  download's Value is the order's total in the same way (its reader derives the price from it).
- Execution date and time: the order's last trade, ``trade_date_time``, in IST to the minute, as
  the download writes it. A time written with ``Z`` is UTC; one with no zone is taken as IST. This
  is read from the docs' sample, to be checked on a consenting live account.
- Order status: "Executed". Only executed orders are written (``EXECUTED``, ``DELIVERY_AWAITED``,
  ``COMPLETED``): an order still open, rejected or cancelled has no trade to read, and the day's
  next fetch writes it once it fills.

An order whose trades can't be read is not written, and the fetch says nothing about it; a day
fetched again writes it then. Charges are not in Groww's fields, so the record is gross, as it is
for the download.
"""

from __future__ import annotations

import csv
import io
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo

from services.production.ctr.adapters import groww_orders

IST = ZoneInfo("Asia/Kolkata")
EXECUTED = frozenset({"EXECUTED", "DELIVERY_AWAITED", "COMPLETED"})
_WHEN = groww_orders.HEADER.index("Execution date and time")


def _text(value: object) -> str:
    return "" if value is None else str(value).strip()


def _number(value: object) -> Decimal | None:
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None


def _when(stamp: str) -> datetime | None:
    try:
        moment = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=IST)
    return moment.astimezone(IST)


def _row(order: dict, trades: list[dict]) -> list[str] | None:
    seen: set[str] = set()
    quantity, value, last = 0, Decimal(0), None
    for trade in trades:
        trade_id = _text(trade.get("groww_trade_id"))
        if trade_id and trade_id in seen:
            continue
        seen.add(trade_id)
        qty, price = _number(trade.get("quantity")), _number(trade.get("price"))
        moment = _when(_text(trade.get("trade_date_time")) or _text(trade.get("created_at")))
        if qty is None or price is None or moment is None:
            return None
        quantity += int(qty)
        value += qty * price
        last = moment if last is None or moment > last else last
    if quantity == 0 or last is None:
        return None
    first = trades[0]
    symbol = _text(order.get("trading_symbol"))
    return [
        symbol,
        symbol,
        _text(first.get("isin")),
        _text(order.get("transaction_type")).upper(),
        str(quantity),
        format(value.normalize(), "f"),
        _text(order.get("exchange")).upper(),
        _text(first.get("exchange_order_id")),
        last.strftime("%d-%m-%Y %I:%M %p"),
        "Executed",
    ]


def _last_stamp(trades: list[dict]) -> str:
    stamps = [_text(t.get("trade_date_time")) or _text(t.get("created_at")) for t in trades]
    return max(stamps, key=lambda s: _when(s) or datetime.min.replace(tzinfo=UTC), default="")


def to_orders_file(orders: list[dict], trades: dict[str, list[dict]]) -> str:
    """The day's executed orders as Groww's order-history download: its header, then one row per
    order, newest first."""
    seen: set[str] = set()
    rows: list[tuple[datetime | None, list[str]]] = []
    for order in orders:
        order_id = _text(order.get("groww_order_id"))
        if not order_id or order_id in seen:
            continue
        seen.add(order_id)
        if _text(order.get("order_status")).upper() not in EXECUTED:
            continue
        row = _row(order, trades.get(order_id, []))
        if row is not None:
            rows.append((_when(_last_stamp(trades.get(order_id, []))), row))
    rows.sort(key=lambda pair: pair[0] or datetime.min.replace(tzinfo=UTC), reverse=True)
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(groww_orders.HEADER)
    writer.writerows(row for _, row in rows)
    return out.getvalue()


def _day(row: list[str]) -> date | None:
    """The row's day, from its "DD-MM-YYYY HH:MM AM" time."""
    try:
        dd, mm, yyyy = row[_WHEN].strip()[:10].split("-")
        return date(int(yyyy), int(mm), int(dd))
    except (IndexError, ValueError):
        return None


def _rows(text: str) -> list[list[str]] | None:
    """The rows under Groww's header, or None for a text in another shape."""
    reader = list(csv.reader(io.StringIO(text.lstrip("\ufeff"))))
    if not reader or tuple(h.strip() for h in reader[0]) != groww_orders.HEADER:
        return None
    return [r for r in reader[1:] if any(cell.strip() for cell in r)]


def carries(text: str) -> bool:
    """Whether a file of his record is in Groww's order-history shape, so a fetch can carry it."""
    return _rows(text) is not None


def days_in(text: str) -> list[date]:
    """The day of each row, in the file's order; a row whose day can't be read is left out."""
    return [d for d in (_day(r) for r in _rows(text) or []) if d is not None]


def record_text(previous: list[str], fetched: str, *, from_day: date) -> str:
    """His record as one download: the earlier files' rows before ``from_day``, then the fetch.

    A day the fetch covers comes from the fetch alone, so a day fetched twice is replaced, not
    added to; a day before it is kept as it was. Only earlier files in Groww's own shape are
    carried; a file in another broker's shape can't be one record with this one.
    """
    keep: list[list[str]] = []
    for text in previous:
        rows = _rows(text)
        if rows is None:
            continue
        keep.extend(r for r in rows if (day := _day(r)) is not None and day < from_day)
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(groww_orders.HEADER)
    writer.writerows(_rows(fetched) or [])
    writer.writerows(keep)
    return out.getvalue()


def today() -> date:
    return datetime.now(UTC).astimezone(IST).date()
