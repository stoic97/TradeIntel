"""Angel One trade history -> :class:`Fill` objects.

Angel One's Trades and Charges -> Download Trade History is a workbook with one sheet,
``TradesAndCharges``: label and value rows (the client code, the download day, the period,
a charges summary), a title, then this header, one row per trade, then a note::

    Scrip/Contract, Buy/Sell, Buy Price, Sell Price, Quantity, Brokerage, GST, STT, Sebi Tax,
    Exchange Turnover Charges, Stamp Duty, Other Charges, IPFT Charges, Order Type, Segment,
    Exchange, Order ID, Trade ID, Date

**Where this shape comes from.** The public domain, as the founder ruled
(``angelone_filemap.yaml`` names the sources): Angel One's support pages for where the
download lives and what it holds (date, type, segment, charges), and public open-source
readers of the same file for its header and cells. What follows is read from those, and
anything outside it is refused with its reason, never guessed:

* **The price sits in Buy Price or Sell Price, by side**; there is no value column, so the
  value is that price times the quantity.
* **A brokerage line per order** (quantity 0, no Trade ID) carries the order's brokerage
  and GST. It is not a trade: it is counted and set aside with its reason
  (``table.NOT_A_TRADE``), never read as a fill.
* **Options are written** ``OPTIDX NIFTY Nov 17 2026 24000.00 CE (BT)`` (``OPTSTK`` for a
  stock's, ``BSXOPT`` for SENSEX on BSE). No futures row has been described, so a future is
  refused until one is seen. A share (Segment ``CAPITAL``) is its name less ``-EQ``.
* **Date is an Excel date.** The public record says it carries no time of day. A row whose
  Date has a time is read at that time, IST; a row whose Date has none is refused: the
  time is never invented, and a file of dates without times is the one kind the format
  check exists to turn away (outcomes, PRD 5.3).
* **The charges columns are not read** into the record. A Fill carries no charges, so the
  file is read as gross (s4.5) and its charges are worked out from the rate table and the
  published plan, as Dhan's are. Order Type is kept as the product.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

from services.production.ctr.adapters import excel_cells, table
from services.production.ctr.adapters.base import ParseResult
from services.production.ctr.adapters.table import RowRejected
from services.shared.schemas.ctr_v1 import Fill, OptionType, Segment, Side

FORMAT_ID = "angelone_trades_v1"

HEADER: tuple[str, ...] = (
    "Scrip/Contract",
    "Buy/Sell",
    "Buy Price",
    "Sell Price",
    "Quantity",
    "Brokerage",
    "GST",
    "STT",
    "Sebi Tax",
    "Exchange Turnover Charges",
    "Stamp Duty",
    "Other Charges",
    "IPFT Charges",
    "Order Type",
    "Segment",
    "Exchange",
    "Order ID",
    "Trade ID",
    "Date",
)

IST = ZoneInfo("Asia/Kolkata")
TEXT_FORMS = ("%d-%m-%Y %H:%M:%S", "%d/%m/%Y %H:%M:%S", "%d-%m-%Y %H:%M", "%d/%m/%Y %H:%M")
DAY_FORMS = ("%d-%m-%Y", "%d/%m/%Y")

_MONTHS = {
    m: i + 1
    for i, m in enumerate(
        ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC")
    )
}
_OPTION = re.compile(
    r"^(?P<inst>OPTIDX|OPTSTK|BSXOPT)\s+(?P<u>\S+)\s+(?P<mon>[A-Za-z]{3})\s+(?P<dd>\d{1,2})\s+"
    r"(?P<yyyy>\d{4})\s+(?P<strike>\d+(?:\.\d+)?)\s+(?P<kind>CE|PE)(?:\s+\(\w+\))?$"
)
_SIDES = {"BUY": Side.BUY, "B": Side.BUY, "SELL": Side.SELL, "S": Side.SELL}
_EXCHANGES = frozenset({"NSE", "BSE"})


def _when(raw: str) -> datetime:
    """The Date cell with its time of day, or a refusal: a time is never invented."""
    number = excel_cells.serial(raw)
    if number is not None:
        clock = excel_cells.clock_of(number)
        if clock is not None:
            day = excel_cells.day_of(raw, ())
            assert day is not None  # a serial always gives its day
            return datetime.combine(day, clock, tzinfo=IST)
    else:
        for form in TEXT_FORMS:
            try:
                # The export carries no offset; IST is attached here, once.
                return datetime.strptime(raw.strip(), form).replace(tzinfo=IST)
            except ValueError:
                continue
    raise RowRejected(f"date {raw!r} has no time of day, and a time is never invented")


def _parse_row(row: dict[str, str], trader_id: str, raw_hash: str) -> Fill:
    side_label = row["Buy/Sell"].strip().upper()
    if side_label not in _SIDES:
        raise RowRejected(f"unknown side {side_label!r}")
    side = _SIDES[side_label]

    exchange = row["Exchange"].strip().upper()
    if exchange not in _EXCHANGES:
        raise RowRejected(f"exchange {exchange!r} is not one this reader knows")

    ts = _when(row["Date"])
    name = " ".join(row["Scrip/Contract"].split())
    segment_label = row["Segment"].strip().upper()
    if segment_label == "FUTURES":
        match = _OPTION.match(name.upper())
        if match is None:
            raise RowRejected(
                f"contract {name!r} is not an option in the form this reader knows -- "
                "the contract cannot be identified"
            )
        month = _MONTHS.get(match["mon"].upper())
        if month is None:
            raise RowRejected(f"unknown month in {name!r}")
        try:
            expiry = datetime(int(match["yyyy"]), month, int(match["dd"])).date()  # noqa: DTZ001
        except ValueError as exc:
            raise RowRejected(f"contract {name!r} names no real expiry: {exc}") from exc
        if expiry < ts.date():
            raise RowRejected(f"contract {name!r} expired {expiry}, before the trade")
        segment = Segment.OPT
        symbol = match["u"]
        strike: Decimal | None = Decimal(match["strike"])
        option_type: OptionType | None = OptionType(match["kind"])
        expiry_or_none = expiry
    elif segment_label == "CAPITAL":
        symbol = re.sub(r"-EQ$", "", name.upper())
        if not symbol:
            raise RowRejected("scrip is empty -- the instrument cannot be identified")
        segment, strike, option_type, expiry_or_none = Segment.EQ, None, None, None
    else:
        raise RowRejected(f"segment {segment_label!r} is not one this reader knows")

    quantity = table.whole_quantity(row["Quantity"], "Quantity")
    price_column = "Buy Price" if side is Side.BUY else "Sell Price"
    price = table.number(row[price_column], price_column)
    if price <= 0:
        raise RowRejected(f"{price_column} must be positive on a {side.value} row, got {price}")

    return Fill(
        trader_id=trader_id,
        broker="angelone",
        ts=ts,
        exchange=exchange,
        segment=segment,
        symbol=symbol,
        expiry=expiry_or_none,
        option_type=option_type,
        strike=strike,
        side=side,
        quantity=quantity,
        price=price,
        quoted_price=price,
        trade_value=price * quantity,
        product=row["Order Type"].strip() or None,
        raw_hash=raw_hash,
    )


def not_a_trade(row: dict[str, str]) -> bool:
    """The brokerage line of an order (quantity 0, no Trade ID), or the note under the table."""
    if sum(1 for c in row.values() if c.strip()) < 3:
        return True
    quantity = excel_cells.serial(row.get("Quantity", "")) or Decimal(0)
    return quantity == 0 and not row.get("Trade ID", "").strip()


def period_key(row: dict[str, str]) -> str | None:
    """The trading day and segment a row belongs to, for reading several periods as one."""
    raw = row.get("Date", "")
    day = excel_cells.day_of(raw, DAY_FORMS) or excel_cells.day_of(raw.split(" ")[0], DAY_FORMS)
    segment = row.get("Segment", "").strip().upper()
    return None if day is None else f"{day.isoformat()}|{segment}"


def parse(source: Iterable[str] | str | Path, *, trader_id: str, raw_hash: str) -> ParseResult:
    """Read Angel One's trade history, as CSV lines from its header down, into fills."""
    return table.read(
        source,
        format_id=FORMAT_ID,
        header=HEADER,
        parse_row=lambda row: _parse_row(row, trader_id, raw_hash),
        not_a_trade=not_a_trade,
    )
