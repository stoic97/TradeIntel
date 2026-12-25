"""Dhan Web's Global Transactions CSV -> :class:`Fill` objects, a day at a time.

Dhan Web: Statements & Reports -> Equity & F&O -> Global Transactions. Pick a financial year
and the dates, then CSV. Read from a real download on 19 Dec 2026, whose layout is:

* a preamble: the report's title and dates, then the account holder's name, client code,
  mobile and email, then a blank line. ``workbook.text_of`` starts the text at the header,
  so none of it reaches a row;
* the header, then **one row per contract per trading day**, every cell quoted::

      Date, Scrip Name, Exchange, Bill No., Buy Qty., Buy Value, Sell Qty., Sell Value,
      Brokerage, GST, STT, SEBI Fees, Stamp Duty, Txn. Charges, Oth. Charges, Gross Amount

* under the table, a summary line (``Net P&L,…``) and a note naming when it was downloaded.
  Both are the broker's own lines: counted and set aside (``table.NOT_A_TRADE``).

**A row is that day's buying and that day's selling of one contract.** It becomes up to two
fills: the day's buys at their total value, and the day's sells at theirs. A side with a
quantity of zero gives no fill, so a position bought one day and sold on another is read as
it happened. There are no single fills and **no times**: each fill carries its trading day
at midnight IST, which ``metrics.has_times`` reads as "this trade has no time", and every
figure that needs a time of day leaves it out (definitions_v1.md, "A trade with its day and
no time").

**Dhan's own charges, row by row.** Brokerage, GST, STT, SEBI fees, stamp duty, transaction
charges and other charges are added up as the file states them and kept per fill
(``ParseResult.fill_charges``): the row's total goes to its buy and its sell in proportion to
their values, to the paisa, the sell taking what rounding leaves. Nothing is estimated.

**The scrip name** reads ``OPT <UNDERLYING> <DD Mon YYYY> <STRIKE> <CE|PE>`` (an option) or
``FUT <UNDERLYING> <DD Mon YYYY>`` (a future). Any other name on NSE or BSE is a share or an
ETF, named as Dhan names it (the company or the fund, as the trade-level file names it too, so
the two files' fills pair). On MCX, where no share trades, any other form is refused with its
reason rather than guessed.

**A share's row is one stock on one day**, read as an option's is, and the file has no product
column, so what was held overnight is read from the row itself. A row with one side bought or
sold shares that moved across days: its fill is ``DELIVERY``, so it waits in the held position
for its own sale, oldest first, as the trade-level reader's delivery shares do. A row whose buys
and sells match is that day's in and out: ``INTRADAY``, paired within the day. A row with both
sides in different amounts can't say which shares were held overnight, so it is set aside with
that reason (``SHARES_HELD_UNSAID``), never paired by a guess.
"""

from __future__ import annotations

import csv
import re
from collections.abc import Iterable
from datetime import date, datetime, time
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

from services.production.ctr.adapters import table
from services.production.ctr.adapters.base import ParseResult, Rejection
from services.production.ctr.adapters.table import RowRejected
from services.shared.schemas.ctr_v1 import Fill, OptionType, Segment, Side

FORMAT_ID = "dhan_global_v1"

HEADER: tuple[str, ...] = (
    "Date",
    "Scrip Name",
    "Exchange",
    "Bill No.",
    "Buy Qty.",
    "Buy Value",
    "Sell Qty.",
    "Sell Value",
    "Brokerage",
    "GST",
    "STT",
    "SEBI Fees",
    "Stamp Duty",
    "Txn. Charges",
    "Oth. Charges",
    "Gross Amount",
)
CHARGE_COLUMNS: tuple[str, ...] = (
    "Brokerage",
    "GST",
    "STT",
    "SEBI Fees",
    "Stamp Duty",
    "Txn. Charges",
    "Oth. Charges",
)

IST = ZoneInfo("Asia/Kolkata")
DATE_FORMAT = "%d %b %Y %H:%M:%S"
EXCHANGES = frozenset({"NSE", "BSE", "MCX"})
SHARE_EXCHANGES = frozenset({"NSE", "BSE"})
DELIVERY, INTRADAY = "DELIVERY", "INTRADAY"
SHARES_HELD_UNSAID = (
    "shares bought and sold on one day in different amounts: the file does not say which "
    "were held overnight"
)
"""Line C in ``row_reason``: the reason a share's day is set aside, not paired by a guess."""
_CENT = Decimal("0.01")
_SCRIP = re.compile(
    r"^(?P<kind>OPT|FUT)\s+(?P<symbol>[A-Z0-9&\-]+)\s+(?P<day>\d{1,2})\s+(?P<mon>[A-Za-z]{3})"
    r"\s+(?P<year>\d{4})(?:\s+(?P<strike>\d+(?:\.\d+)?)\s+(?P<type>CE|PE))?$"
)
_DERIVATIVE = re.compile(r"^(?:OPT|FUT)\s", re.IGNORECASE)
_FOOTERS = ("NET P&L", "NOTE")


def not_a_trade(row: dict[str, str]) -> bool:
    """The summary line and the download note under Dhan's table."""
    first = row.get("Date", "").strip().upper()
    return first.startswith(_FOOTERS)


def trading_day(raw: str) -> date:
    try:
        # The day only: Dhan writes every row at midnight, so no time is read from it.
        return datetime.strptime(raw.strip(), DATE_FORMAT).date()  # noqa: DTZ007
    except ValueError as exc:
        raise RowRejected(f"unparseable date: {raw.strip()!r}") from exc


def _contract(name: str) -> tuple[Segment, str, date, Decimal | None, OptionType | None]:
    found = _SCRIP.match(name.strip().upper())
    if found is None:
        raise RowRejected(
            f"scrip name {name.strip()!r} is not in a form this reader knows "
            "(OPT or FUT, underlying, expiry, strike and side)"
        )
    try:
        expiry = datetime.strptime(  # noqa: DTZ007 - a date, no time is read
            f"{found['day']} {found['mon'].title()} {found['year']}", "%d %b %Y"
        ).date()
    except ValueError as exc:
        raise RowRejected(f"scrip name {name.strip()!r} names no real expiry") from exc
    if found["kind"] == "OPT":
        if found["strike"] is None:
            raise RowRejected(f"option {name.strip()!r} names no strike")
        return (
            Segment.OPT,
            found["symbol"],
            expiry,
            Decimal(found["strike"]),
            OptionType(found["type"]),
        )
    if found["strike"] is not None:
        raise RowRejected(f"future {name.strip()!r} names a strike")
    return Segment.FUT, found["symbol"], expiry, None, None


def _share_product(sides: list[tuple[Side, int, Decimal]]) -> str:
    """What a share's day was: one side, shares that moved across days; both sides matching,
    in and out that day. Both sides in different amounts can't say which were held."""
    if len(sides) == 1:
        return DELIVERY
    if sides[0][1] == sides[1][1]:
        return INTRADAY
    raise RowRejected(SHARES_HELD_UNSAID)


def _quantity(raw: str, field_name: str) -> int:
    value = table.number(raw, field_name)
    if value != value.to_integral_value() or value < 0:
        raise RowRejected(f"{field_name} is not a whole number of units: {raw!r}")
    return int(value)


def _parse_row(row: dict[str, str], trader_id: str, raw_hash: str) -> list[tuple[Fill, Decimal]]:
    day = trading_day(row["Date"])
    exchange = row["Exchange"].strip().upper()
    if exchange not in EXCHANGES:
        raise RowRejected(f"exchange {row['Exchange'].strip()!r} is not one this reader knows")
    is_share = exchange in SHARE_EXCHANGES and not _DERIVATIVE.match(row["Scrip Name"].strip())
    expiry: date | None
    if is_share:
        segment, symbol, expiry, strike, option_type = (
            Segment.EQ,
            row["Scrip Name"].strip(),
            None,
            None,
            None,
        )
        if not symbol:
            raise RowRejected("scrip name is empty")
    else:
        segment, symbol, expiry, strike, option_type = _contract(row["Scrip Name"])
        if expiry < day:
            raise RowRejected(f"contract {row['Scrip Name'].strip()!r} expired before {day}")

    sides: list[tuple[Side, int, Decimal]] = []
    for side, qty_col, value_col in (
        (Side.BUY, "Buy Qty.", "Buy Value"),
        (Side.SELL, "Sell Qty.", "Sell Value"),
    ):
        quantity = _quantity(row[qty_col], qty_col)
        value = table.number(row[value_col], value_col)
        if quantity == 0:
            if value != 0:
                raise RowRejected(f"{value_col} is {value} with no quantity")
            continue
        if value <= 0:
            raise RowRejected(f"{value_col} must be positive, got {value}")
        sides.append((side, quantity, value))
    if not sides:
        raise RowRejected("nothing bought and nothing sold on this row")
    product = _share_product(sides) if is_share else None

    charges = sum((table.number(row[c], c) for c in CHARGE_COLUMNS), Decimal(0))
    if charges < 0:
        raise RowRejected(f"charges add up to {charges}, below zero")
    total_value = sum((v for _s, _q, v in sides), Decimal(0))

    ts = datetime.combine(day, time(0, 0), tzinfo=IST)
    out: list[tuple[Fill, Decimal]] = []
    left = charges
    for i, (side, quantity, value) in enumerate(sides):
        last = i == len(sides) - 1
        share = left if last else (charges * value / total_value).quantize(_CENT, ROUND_HALF_UP)
        left -= share
        out.append(
            (
                Fill(
                    trader_id=trader_id,
                    broker="dhan",
                    ts=ts,
                    exchange=exchange,
                    segment=segment,
                    symbol=symbol,
                    expiry=expiry,
                    option_type=option_type,
                    strike=strike,
                    side=side,
                    quantity=quantity,
                    price=value / quantity,
                    trade_value=value,
                    product=product,
                    raw_hash=raw_hash,
                ),
                share,
            )
        )
    return out


def parse(source: Iterable[str] | str | Path, *, trader_id: str, raw_hash: str) -> ParseResult:
    """Read Dhan's Global Transactions CSV, from its header down, into fills."""
    lines = table.lines_of(source)
    if not lines:
        raise ValueError("empty file: no header row")
    reader = csv.reader(lines)
    found = tuple(h.strip().lstrip("\ufeff") for h in next(reader))
    if found != HEADER:
        raise ValueError(
            f"header does not match {FORMAT_ID}\n  expected: {HEADER}\n  found:    {found}"
        )
    fills: list[Fill] = []
    charges: dict[str, Decimal] = {}
    rejected: list[Rejection] = []
    rows_in = rows_read = 0
    for values in reader:
        if not any(v.strip() for v in values):
            continue
        rows_in += 1
        # A row's number counts the lines that hold something, as the import's own rows do:
        # Dhan leaves a blank line above its summary line and its note.
        offset = rows_in + 1
        raw = ",".join(values)
        if not_a_trade(dict(zip(HEADER, values, strict=False))):
            rejected.append(Rejection(offset, table.NOT_A_TRADE, raw))
            continue
        if len(values) != len(HEADER):
            rejected.append(
                Rejection(offset, f"expected {len(HEADER)} columns, found {len(values)}", raw)
            )
            continue
        try:
            got = _parse_row(dict(zip(HEADER, values, strict=True)), trader_id, raw_hash)
        except RowRejected as exc:
            rejected.append(Rejection(offset, str(exc), raw))
            continue
        # As every reader: an unforeseen failure is a recorded rejection, never a lost row.
        except Exception as exc:  # noqa: BLE001
            rejected.append(Rejection(offset, f"{type(exc).__name__}: {exc}", raw))
            continue
        rows_read += 1
        for fill, share in got:
            fills.append(fill)
            charges[fill.fill_id] = charges.get(fill.fill_id, Decimal(0)) + share

    fills.sort(key=lambda f: (f.ts, f.contract_key, f.side.value))
    return ParseResult(
        format_id=FORMAT_ID,
        rows_in=rows_in,
        fills=fills,
        rejected=rejected,
        fees_available=False,  # per trip they are worked from fill_charges, by the pipeline
        rows_read=rows_read,
        fill_charges=charges,
    )


def row_ids(source: Iterable[str]) -> list[str | None]:
    """Each data row's identity, in file order: its bill, its contract and its day. A row
    Dhan gives once is one contract's day, so a repeat is provably the same row."""
    out: list[str | None] = []
    for line in list(source)[1:]:
        if not line.strip():
            continue
        values = next(csv.reader([line]), [])
        if len(values) != len(HEADER):
            out.append(None)
            continue
        row = dict(zip(HEADER, values, strict=True))
        bill, name = row["Bill No."].strip(), row["Scrip Name"].strip().upper()
        if not bill or not name:
            out.append(None)
            continue
        out.append("|".join((row["Date"].strip()[:11], name, bill)))
    return out


def period_key(row: dict[str, str]) -> str | None:
    """The trading day a row belongs to, for reading several downloads as one."""
    try:
        return trading_day(row.get("Date", "")).isoformat()
    except RowRejected:
        return None
