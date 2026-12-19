"""Zerodha Console tradebook -> :class:`Fill` objects.

Console's tradebook (Reports, then Tradebook) is downloaded one segment at a time --
Equity, F&O, Currency, Commodity -- for at most 365 days, as CSV or as XLSX. An equity
download has this header, and a derivatives download the same with ``expiry_date`` last::

    symbol,isin,trade_date,exchange,segment,series,trade_type,auction,quantity,price,trade_id,order_id,order_execution_time
    symbol,isin,trade_date,exchange,segment,series,trade_type,auction,quantity,price,trade_id,order_id,order_execution_time,expiry_date

**Where this layout comes from** (founder ruling on the ticket, gate 2): Zerodha's own
support and Console pages, checked against public open-source readers of the same file,
read and never run. The pull request lists each source. A real export that differs is a
bug with its own ticket.

**One row is one trade.** An exchange fill, with its own ``trade_id``; one order can fill
as several trades at several prices. ``price`` is that trade's own price, so the value is
``price x quantity`` exactly. Brokerage counts one order per entry and one per exit, as
Dhan's: a Fill keeps no order id.

**A trade has an id, so a repeat is provably the same trade.** :func:`row_ids` gives each
row's exchange, segment, symbol, trade date, order id and trade id; the intake excludes
a repeat as ``DUPLICATE_FILL_ID``, so files of different years and segments, and an
overlapping re-download, make one record with no trade twice. Files of both headers are
read together: a row without ``expiry_date`` is read as one with it empty.

**Side words are ``buy`` and ``sell``**, any case. **Quantity counts units** as the
exchanges do (one NIFTY lot is 65). **Times are IST** with no offset, to the second
(``2026-11-02T10:05:40``); IST is attached here, once. A workbook may hold a date as
Excel's day number, which is read as the same day.

**A contract is read from its symbol**, the exchange's trading symbol, in the forms the
Groww reader knows: weekly ``NIFTY25N1826000CE``, monthly ``BANKNIFTY26NOV5000PE`` and
``NIFTY26NOVFUT``. ``expiry_date`` gives the day a monthly symbol leaves out; it is the
only source for a commodity or currency month, whose expiry day no weekday rule
gives. Where the symbol names a day too, the two must agree or the row is rejected. A
share is a symbol with an ISIN, or one on the EQ segment of NSE or BSE (a trade fetched from
Kite carries no ISIN). A row that is neither is rejected with its reason.
Derivatives may name their segment's exchange (NFO, BFO); they are read as NSE and BSE.
A currency trade stays on its currency segment (CDS, BCD).

There are no charges in the file: ``fees_available`` is False, and the rate table prices
the trades from Zerodha's published plan (``charges/brokerage.yaml``).
"""

from __future__ import annotations

import csv
from collections.abc import Iterable, Iterator
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from zoneinfo import ZoneInfo

from services.production.ctr.adapters import groww_orders as exchange_symbols
from services.production.ctr.adapters.base import ParseResult, Rejection
from services.shared.schemas.ctr_v1 import Fill, OptionType, Segment, Side

FORMAT_ID = "zerodha_tradebook_v1"

HEADER: tuple[str, ...] = (
    "symbol",
    "isin",
    "trade_date",
    "exchange",
    "segment",
    "series",
    "trade_type",
    "auction",
    "quantity",
    "price",
    "trade_id",
    "order_id",
    "order_execution_time",
    "expiry_date",
)
EQUITY_HEADER: tuple[str, ...] = HEADER[:-1]
"""An equity download's header: the same columns without ``expiry_date``."""
HEADERS = (HEADER, EQUITY_HEADER)

IST = ZoneInfo("Asia/Kolkata")
TIME_FORMATS = ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S")
_EXCEL_DAY_ZERO = date(1899, 12, 30)  # Excel's day 0, how a workbook counts days; noqa: figure

_SIDES = {"BUY": Side.BUY, "SELL": Side.SELL}
_OPTION_TYPES = {"CE": OptionType.CE, "PE": OptionType.PE}
# Console names an exchange; a derivative may come under its segment's own name.
_EXCHANGES = {
    "NSE": "NSE",
    "NFO": "NSE",
    "BSE": "BSE",
    "BFO": "BSE",
    "MCX": "MCX",
    "CDS": "CDS",
    "BCD": "BCD",
}
_CURRENCY_SEGMENTS = frozenset({"CDS", "BCD", "CUR", "CURRENCY"})
_CURRENCY_VENUE = {"NSE": "CDS", "BSE": "BCD"}
"""A currency trade is kept on the exchange's currency segment (CDS, BCD), never read as
an equity derivative: it pays no STT, and no equity profile or rate row is its own."""
_SHARE_SEGMENTS = frozenset({"EQ"})
"""Console's equity segment: a row on it that is not a contract is a share."""
_WEEKDAY_RULE_SEGMENTS = frozenset({"FO", "F&O", "NFO", "BFO"})
"""Segments whose monthly expiry day the exchange's weekday rule gives, when the file
leaves ``expiry_date`` empty: equity derivatives on NSE and BSE only."""


class RowRejected(Exception):
    """Internal: this row cannot be parsed, for the reason given."""


def _decimal(raw: str, field_name: str) -> Decimal:
    try:
        return Decimal(raw.strip().replace(",", ""))
    except (InvalidOperation, ValueError) as exc:
        raise RowRejected(f"{field_name} is not a number: {raw!r}") from exc


def _excel_days(raw: str) -> Decimal | None:
    try:
        days = Decimal(raw)
    except InvalidOperation:
        return None
    # A day number is a few tens of thousands; anything else is not one.
    return days if days.is_finite() and 0 < days < 10**5 else None


def read_day(raw: str) -> date | None:
    """A date as Console writes it (``2026-11-17``) or as a workbook stores it (a day number)."""
    text = raw.strip()
    if not text:
        return None
    days = _excel_days(text)
    if days is not None:
        return _EXCEL_DAY_ZERO + timedelta(days=int(days))
    try:
        return date.fromisoformat(text[:10])
    except ValueError as exc:
        raise RowRejected(f"unreadable date {raw!r}") from exc


def _read_time(raw: str) -> datetime:
    text = raw.strip()
    if not text:
        raise RowRejected("order_execution_time is empty: the trade has no time of day")
    days = _excel_days(text)
    if days is not None:
        seconds = round((days - int(days)) * 24 * 60 * 60)
        day = _EXCEL_DAY_ZERO + timedelta(days=int(days))
        stamped = datetime(day.year, day.month, day.day) + timedelta(seconds=seconds)  # noqa: DTZ001
    else:
        for form in TIME_FORMATS:
            try:
                # The export carries no offset; IST is attached below, deliberately and once.
                stamped = datetime.strptime(text, form)  # noqa: DTZ007
                break
            except ValueError:
                continue
        else:
            raise RowRejected(f"unreadable order_execution_time {raw!r}")
    return stamped.replace(tzinfo=IST)


def _contract(
    symbol: str, exchange: str, segment: str, expiry_date: date | None
) -> tuple[Segment, str, date, Decimal | None, OptionType | None] | None:
    """A derivative's identity from its symbol and expiry_date, or None for a share."""
    for form in exchange_symbols._FORMS:
        match = form.match(symbol.upper())
        if match is None:
            continue
        parts = match.groupdict()
        year = 2000 + int(parts["yy"])
        if parts.get("m"):
            month = exchange_symbols._WEEKLY_MONTH[parts["m"]]
            named: date | None = date(year, month, int(parts["dd"]))
        else:
            month = exchange_symbols._MONTHS.get(parts["mon"].upper(), 0)
            if not month:
                raise RowRejected(f"unknown month in {symbol!r}")
            named = date(year, month, int(parts["dd"])) if parts.get("dd") else None
        if expiry_date is not None:
            if named is not None and named != expiry_date:
                raise RowRejected(
                    f"symbol {symbol!r} names expiry {named} but expiry_date is {expiry_date}"
                )
            if (expiry_date.year, expiry_date.month) != (year, month):
                raise RowRejected(f"expiry_date {expiry_date} is not in the month {symbol!r} names")
            expiry = expiry_date
        elif named is not None:
            expiry = named
        elif segment in _WEEKDAY_RULE_SEGMENTS:
            try:
                expiry = exchange_symbols._monthly_expiry(exchange, year, month, "")
            except exchange_symbols.RowRejected as exc:
                raise RowRejected(str(exc)) from exc
        else:
            raise RowRejected(
                f"symbol {symbol!r} names no expiry day and expiry_date is empty -- "
                "the contract cannot be identified"
            )
        if parts.get("kind") in _OPTION_TYPES:
            return (
                Segment.OPT,
                parts["u"],
                expiry,
                Decimal(parts["strike"]),
                _OPTION_TYPES[parts["kind"]],
            )
        return Segment.FUT, parts["u"], expiry, None, None
    return None


_WIDTHS = frozenset(len(h) for h in HEADERS)


def _cells(values: list[str]) -> dict[str, str]:
    """A row by column name; an equity row, which has no ``expiry_date``, reads it as empty."""
    padded = [*values, ""] if len(values) == len(EQUITY_HEADER) else values
    return dict(zip(HEADER, (v.strip() for v in padded), strict=True))


def _parse_row(row: dict[str, str], trader_id: str, raw_hash: str) -> Fill:
    side_label = row["trade_type"].upper()
    if side_label not in _SIDES:
        raise RowRejected(f"unknown side {row['trade_type']!r}")

    exchange = _EXCHANGES.get(row["exchange"].upper())
    if exchange is None:
        raise RowRejected(f"unknown exchange {row['exchange']!r}")
    segment_label = row["segment"].upper()
    if segment_label in _CURRENCY_SEGMENTS:
        exchange = _CURRENCY_VENUE.get(exchange, exchange)

    ts = _read_time(row["order_execution_time"])

    symbol_text = row["symbol"]
    if not symbol_text:
        raise RowRejected("symbol is empty")
    try:
        contract = _contract(symbol_text, exchange, segment_label, read_day(row["expiry_date"]))
    except ValueError as exc:  # a day that does not exist in its month
        raise RowRejected(f"symbol {symbol_text!r} names no real expiry: {exc}") from exc
    if contract is not None:
        segment, symbol, expiry, strike, option_type = contract
        if expiry < ts.date():
            raise RowRejected(f"contract {symbol_text!r} expired {expiry}, before the trade")
    elif row["isin"] or (segment_label in _SHARE_SEGMENTS and exchange in ("NSE", "BSE")):
        # A share: Console writes its ISIN; a trade fetched from Kite has none, and says it is a
        # share by its segment alone (EQ on NSE or BSE).
        segment, symbol, expiry, strike, option_type = Segment.EQ, symbol_text, None, None, None
    else:
        raise RowRejected(
            f"symbol {symbol_text!r} is not a contract name and the row has no ISIN -- "
            "the instrument cannot be identified"
        )

    quantity_raw = _decimal(row["quantity"], "quantity")
    if quantity_raw != quantity_raw.to_integral_value():
        raise RowRejected(f"quantity is not whole: {quantity_raw}")
    quantity = int(quantity_raw)
    if quantity <= 0:
        raise RowRejected(f"quantity must be positive, got {quantity}")

    price = _decimal(row["price"], "price")
    if price <= 0:
        raise RowRejected(f"price must be positive, got {price}")

    return Fill(
        trader_id=trader_id,
        broker="zerodha",
        ts=ts,
        exchange=exchange,
        segment=segment,
        symbol=symbol,
        expiry=expiry,
        option_type=option_type,
        strike=strike,
        side=_SIDES[side_label],
        quantity=quantity,
        price=price,
        quoted_price=None,  # the trade's own price: nothing was averaged
        trade_value=price * quantity,
        product=None,  # the tradebook does not say delivery or intraday
        raw_hash=raw_hash,
    )


def _lines(source: Iterable[str] | str | Path) -> list[str]:
    if isinstance(source, (str, Path)) and Path(source).exists():
        with Path(source).open(newline="", encoding="utf-8-sig") as handle:
            return handle.read().splitlines()
    return list(source)  # type: ignore[arg-type]  # a str that is no file is split into characters, as Groww's


def _check_header(lines: list[str]) -> Iterator[list[str]]:
    if not lines:
        raise ValueError("empty file: no header row")
    reader = csv.reader(lines)
    header = tuple(h.strip().lstrip("\ufeff") for h in next(reader))
    if header not in HEADERS:
        raise ValueError(
            f"header does not match {FORMAT_ID}\n  expected: {HEADER}\n"
            f"  or:       {EQUITY_HEADER}\n  found:    {header}"
        )
    return reader


def row_ids(source: Iterable[str]) -> list[str | None]:
    """Each data row's trade identity, in file order, None where the row has no trade id.

    One per non-blank line after the header, as the intake's duplicate tiers number them.
    The date is read, not copied, so a CSV and a workbook of the same trade agree.
    """
    lines = list(source)
    out: list[str | None] = []
    for line in lines[1:]:
        if not line.strip():
            continue
        values = next(csv.reader([line]), [])
        if len(values) not in _WIDTHS:
            out.append(None)
            continue
        row = _cells(values)
        if not row["trade_id"]:
            out.append(None)
            continue
        try:
            day = read_day(row["trade_date"])
        except RowRejected:
            day = None
        out.append(
            "|".join(
                (
                    row["exchange"].upper(),
                    row["segment"].upper(),
                    row["symbol"].upper(),
                    day.isoformat() if day else row["trade_date"],
                    row["order_id"],
                    row["trade_id"],
                )
            )
        )
    return out


def parse(source: Iterable[str] | str | Path, *, trader_id: str, raw_hash: str) -> ParseResult:
    """Read Console's tradebook, as CSV lines from its header down, into fills.

    ``source`` is a path to such text, or any iterable of its lines. Raises ``ValueError``
    if the header is not this format's: adapter selection is by exact header match.
    """
    reader = _check_header(_lines(source))
    fills: list[Fill] = []
    rejected: list[Rejection] = []
    rows_in = 0
    for offset, values in enumerate(reader, start=2):
        if not any(v.strip() for v in values):
            continue
        rows_in += 1
        raw = ",".join(values)
        if len(values) not in _WIDTHS:
            rejected.append(
                Rejection(offset, f"expected {len(HEADER)} columns, found {len(values)}", raw)
            )
            continue
        try:
            fills.append(_parse_row(_cells(values), trader_id, raw_hash))
        except RowRejected as exc:
            rejected.append(Rejection(offset, str(exc), raw))
        # As Dhan's and Groww's: an unforeseen failure is a recorded rejection, never a lost row.
        except Exception as exc:  # noqa: BLE001
            rejected.append(Rejection(offset, f"{type(exc).__name__}: {exc}", raw))

    fills.sort(key=lambda f: (f.ts, f.contract_key, f.side.value))
    return ParseResult(
        format_id=FORMAT_ID, rows_in=rows_in, fills=fills, rejected=rejected, fees_available=False
    )  # the tradebook carries no charges
