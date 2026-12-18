"""Upstox trade report -> :class:`Fill` objects.

Upstox's Reports -> Trade, Download XLSX, is a workbook: a preamble naming the client and
the report's period, then this header, then one row per execution, then a note::

    Date,Company,Amount,Exchange,Segment,Scrip Code,Instrument Type,Strike Price,Expiry,Trade Num,Trade Time,Side,Quantity,Price

**Where this shape comes from.** The public domain, as the founder ruled (``upstox_filemap.yaml``
names the sources): Upstox's help centre for where the report lives, and public open-source
readers of the same file for its header and cells (``FON`` and ``FOB`` for NSE and BSE F&O,
``European Call`` / ``European Put``, ``BSX`` as BSE's code for SENSEX, expiry day-first).
Anything outside that is refused with its reason, never guessed:

* **Options only, on the derivatives side.** No real futures row has been described, so a
  row whose instrument is not a European call or put is refused until one is seen.
* **Amount is the execution's total** and must equal quantity x price to the paisa; the
  price is derived from it, as Dhan's and Groww's are.
* **A share is its Scrip Code**, on NSE or BSE.
* **Dates are day-first text or an Excel serial; times are text or a serial's fraction.**
  Times are IST, attached once.
* **No charges, no product, no order id.** Every figure is gross (s4.5) until charges are
  worked out; each side of a trip counts as one executed order for brokerage, as Dhan's.

The PDF of the same report can't be read: the format check refuses it with a line saying
to choose XLSX (``outcomes.PDF_REFUSAL``).
"""  # noqa: E501 - quotes Upstox's header row in one line, as in the file

from __future__ import annotations

from collections.abc import Iterable
from datetime import date, datetime, time
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

from services.production.ctr.adapters import excel_cells, table
from services.production.ctr.adapters.base import ParseResult
from services.production.ctr.adapters.table import RowRejected
from services.shared.schemas.ctr_v1 import Fill, OptionType, Segment, Side

FORMAT_ID = "upstox_trades_v1"

HEADER: tuple[str, ...] = (
    "Date",
    "Company",
    "Amount",
    "Exchange",
    "Segment",
    "Scrip Code",
    "Instrument Type",
    "Strike Price",
    "Expiry",
    "Trade Num",
    "Trade Time",
    "Side",
    "Quantity",
    "Price",
)

IST = ZoneInfo("Asia/Kolkata")
DATE_FORMS = ("%d-%m-%Y", "%d/%m/%Y")
_PAISA = Decimal("0.01")

# (Exchange, Segment) as the report writes them -> the exchange the contract trades on
_VENUES = {
    ("FON", "FO"): "NSE",
    ("FOB", "FO"): "BSE",
    ("NSE", "EQ"): "NSE",
    ("BSE", "EQ"): "BSE",
}
_OPTIONS = {"EUROPEAN CALL": OptionType.CE, "EUROPEAN PUT": OptionType.PE}
_UNDERLYINGS = {"BSX": "SENSEX"}  # BSE's own contract code, as the report writes it
_SIDES = {"BUY": Side.BUY, "SELL": Side.SELL}


def _day(raw: str, field_name: str) -> date:
    got = excel_cells.day_of(raw, DATE_FORMS)
    if got is None:
        raise RowRejected(f"{field_name} is not a date: {raw!r}")
    return got


def _clock(raw: str) -> time:
    number = excel_cells.serial(raw)
    if number is not None and number < 1:
        found = excel_cells.clock_of(number)
        if found is not None:
            return found
    for form in ("%H:%M:%S", "%H:%M"):
        try:
            # A clock with no date: IST is attached to the whole timestamp below.
            return datetime.strptime(raw.strip(), form).time()  # noqa: DTZ007
        except ValueError:
            continue
    raise RowRejected(f"trade time is not a time of day: {raw!r}")


def _parse_row(row: dict[str, str], trader_id: str, raw_hash: str) -> Fill:
    exchange_label = row["Exchange"].strip().upper()
    segment_label = row["Segment"].strip().upper()
    exchange = _VENUES.get((exchange_label, segment_label))
    if exchange is None:
        raise RowRejected(
            f"exchange {exchange_label!r} in segment {segment_label!r} is not one this reader knows"
        )

    side_label = row["Side"].strip().upper()
    if side_label not in _SIDES:
        raise RowRejected(f"unknown side {side_label!r}")

    traded_on = _day(row["Date"], "Date")
    ts = datetime.combine(traded_on, _clock(row["Trade Time"]), tzinfo=IST)

    expiry: date | None = None
    strike: Decimal | None = None
    option_type: OptionType | None = None
    if segment_label == "FO":
        kind = " ".join(row["Instrument Type"].split()).upper()
        if kind not in _OPTIONS:
            raise RowRejected(
                f"instrument type {row['Instrument Type'].strip()!r} is not a European call "
                "or put -- the instrument cannot be identified"
            )
        code = row["Scrip Code"].strip().upper() or row["Company"].strip().upper()
        symbol = _UNDERLYINGS.get(code, code)
        expiry = _day(row["Expiry"], "Expiry")
        if expiry < traded_on:
            raise RowRejected(f"contract expiry {expiry} is before the trade")
        strike = table.number(row["Strike Price"], "Strike Price")
        if strike <= 0:
            raise RowRejected("strike is not positive -- the contract cannot be identified")
        option_type = _OPTIONS[kind]
        segment = Segment.OPT
    else:
        symbol = row["Scrip Code"].strip().upper()
        if not symbol:
            raise RowRejected("scrip code is empty -- the instrument cannot be identified")
        segment = Segment.EQ

    quantity = table.whole_quantity(row["Quantity"], "Quantity")
    price = table.number(row["Price"], "Price")
    amount = table.number(row["Amount"], "Amount")
    if amount <= 0 or price <= 0:
        raise RowRejected(f"amount {amount} and price {price} must both be positive")
    if abs(price * quantity - amount) > _PAISA:
        raise RowRejected(f"amount {amount} does not match quantity {quantity} x price {price}")

    return Fill(
        trader_id=trader_id,
        broker="upstox",
        ts=ts,
        exchange=exchange,
        segment=segment,
        symbol=symbol,
        expiry=expiry,
        option_type=option_type,
        strike=strike,
        side=_SIDES[side_label],
        quantity=quantity,
        price=amount / quantity,
        quoted_price=price,
        trade_value=amount,
        product=None,  # the trade report does not say delivery or intraday
        raw_hash=raw_hash,
    )


def not_a_trade(row: dict[str, str]) -> bool:
    """The note under the table: a line with almost nothing in it, never an execution."""
    return sum(1 for c in row.values() if c.strip()) < 3


def period_key(row: dict[str, str]) -> str | None:
    """The trading day and segment a row belongs to, for reading several periods as one."""
    day = excel_cells.day_of(row.get("Date", ""), DATE_FORMS)
    segment = row.get("Segment", "").strip().upper()
    return None if day is None else f"{day.isoformat()}|{segment}"


def parse(source: Iterable[str] | str | Path, *, trader_id: str, raw_hash: str) -> ParseResult:
    """Read Upstox's trade report, as CSV lines from its header down, into fills."""
    return table.read(
        source,
        format_id=FORMAT_ID,
        header=HEADER,
        parse_row=lambda row: _parse_row(row, trader_id, raw_hash),
    )
