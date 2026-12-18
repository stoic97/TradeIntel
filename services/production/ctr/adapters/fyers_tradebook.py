"""Fyers trade book -> :class:`Fill` objects.

Fyers' Reports -> Trade Book downloads one financial year at a time, as CSV: a preamble
(the report's title, its date range, client fields, when it was downloaded), then the
header, then one row per trade, newest first. The header, as Fyers' own support page names
the columns::

    Name, Date and time, Side, Product type, Qty, Traded price, Total value, Segment,
    Exchange order ID, FYERS order ID

**Where this shape comes from.** The public domain, as the founder ruled
(``fyers_filemap.yaml`` names the sources). Public open-source readers of a real CSV record
a header that differs from the page's: ``Symbol name`` and an extra ``Symbol code`` for
``Name``, ``Date & time`` for ``Date and time``, ``OMS order ID`` for ``FYERS order ID``. The
ruling says to follow the broker's page and note the difference, so the page's header is
this reader's own, and a file under the recorded one is read as if under it (the
registry's ``other_headers``); ``Symbol code`` is a second spelling of the name and is not
read. The rest is read from those readers, and anything outside it is refused:

* **Name is the exchange's trading symbol**: ``NIFTY26N1724000CE`` (weekly: year, month
  code, day), ``NIFTY26NOV24000CE`` and ``NIFTY26NOVFUT`` (monthly). The grammar is the one
  Groww's reader already reads; a monthly expiry is the exchange's last expiry weekday,
  moved to the trading day before a holiday. There is no exchange column: SENSEX and
  BANKEX are BSE's, every other contract NSE's.
* **Derivatives only.** No real share row has been described, so a row whose Segment is not
  ``Derivatives`` is refused until one is seen.
* **A Commodity row is MCX's.** Its symbol names the contract's month and not its day
  (``CRUDEOIL26DEC7900CE``: underlying, year, month, strike, side; ``CRUDEOIL26DECFUT``), and
  the day is MCX's, per commodity: the underlying's profile carries MCX's rule and
  ``registry.month_only_expiry`` works the day out from it and MCX's own days. A commodity
  whose rule is not held, or a month it cannot place, is refused with that reason, never a
  guessed day.
* **Total value is the trade's total** (thousands separators and all) and must round to
  Traded price; the price is derived from it.
* **Date and time is** ``11 Nov 2026, 09:25:10 AM``, IST, attached once.
* **An offsetting entry beside each trade** (the opposite side, stamped 12:00:00 AM,
  product ``-``, an ``NDIR`` order id) is Fyers' own book-keeping, not a trade: it is
  counted and set aside with its reason (``table.NOT_A_TRADE``), never read as a fill.
* **The order ids are written in scientific notation**, so they identify nothing and are
  not read. No charges: every figure is gross (s4.5) until charges are worked out.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

from services.production.ctr.adapters import groww_orders, table
from services.production.ctr.adapters.base import ParseResult
from services.production.ctr.adapters.table import RowRejected
from services.production.ctr.profiles import month_expiry, registry
from services.shared.schemas.ctr_v1 import Fill, OptionType, Segment, Side

FORMAT_ID = "fyers_tradebook_v1"

HEADER: tuple[str, ...] = (
    "Name",
    "Date and time",
    "Side",
    "Product type",
    "Qty",
    "Traded price",
    "Total value",
    "Segment",
    "Exchange order ID",
    "FYERS order ID",
)
OBSERVED_HEADER: tuple[str, ...] = (
    "Symbol name",
    "Symbol code",
    "Date & time",
    "Side",
    "Product type",
    "Qty",
    "Traded price",
    "Total value",
    "Segment",
    "Exchange order ID",
    "OMS order ID",
)
RENAMES: tuple[tuple[str, str], ...] = (
    ("Symbol name", "Name"),
    ("Date & time", "Date and time"),
    ("OMS order ID", "FYERS order ID"),
)

IST = ZoneInfo("Asia/Kolkata")
TIME_FORMAT = "%d %b %Y, %I:%M:%S %p"
DERIVATIVES = "DERIVATIVES"
COMMODITY = "COMMODITY"
BSE_UNDERLYINGS = frozenset({"SENSEX", "BANKEX", "SENSEX50"})
_CENT = Decimal("0.01")
_SIDES = {"BUY": Side.BUY, "SELL": Side.SELL}
_contract = groww_orders._contract  # the exchanges' symbol grammar, read in one place
_COMMODITY = re.compile(
    rf"^(?P<u>[A-Z][A-Z0-9]*?)(?P<yy>\d{{2}})(?P<mon>{groww_orders._MON})"
    rf"(?:(?P<strike>\d+(?:\.\d+)?)(?P<kind>CE|PE)|FUT)$"
)


def _exchange(name: str) -> str:
    for underlying in BSE_UNDERLYINGS:
        if name.startswith(underlying) and name[len(underlying) : len(underlying) + 2].isdigit():
            return "BSE"
    return "NSE"


def _parse_row(row: dict[str, str], trader_id: str, raw_hash: str) -> Fill:
    segment_label = row["Segment"].strip().upper()
    if segment_label not in (DERIVATIVES, COMMODITY):
        raise RowRejected(f"segment {row['Segment'].strip()!r} is not one this reader knows")

    side_label = row["Side"].strip().upper()
    if side_label not in _SIDES:
        raise RowRejected(f"unknown side {side_label!r}")

    try:
        # The export carries no offset; IST is attached here, deliberately and once.
        stamped = datetime.strptime(row["Date and time"].strip(), TIME_FORMAT)  # noqa: DTZ007
    except ValueError as exc:
        raise RowRejected(f"unparseable date/time: {exc}") from exc
    ts = stamped.replace(tzinfo=IST)

    name = row["Name"].strip().upper()
    if not name:
        raise RowRejected("name is empty -- the instrument cannot be identified")
    exchange = "MCX" if segment_label == COMMODITY else _exchange(name)
    try:
        contract = _commodity(name) if exchange == "MCX" else _contract(name, "", exchange)
    except groww_orders.RowRejected as exc:
        raise RowRejected(str(exc)) from exc
    except ValueError as exc:  # a day that does not exist in its month
        raise RowRejected(f"symbol {name!r} names no real expiry: {exc}") from exc
    if contract is None:
        raise RowRejected(f"symbol {name!r} is not a contract -- the contract cannot be identified")
    segment, symbol, expiry, strike, option_type = contract
    if expiry < ts.date():
        raise RowRejected(f"contract {name!r} expired {expiry}, before the trade")

    quantity = table.whole_quantity(row["Qty"], "Qty")
    quoted = table.number(row["Traded price"], "Traded price")
    value = table.number(row["Total value"], "Total value")
    if value <= 0:
        raise RowRejected(f"total value must be positive, got {value}")
    price = value / quantity
    if price.quantize(_CENT, rounding=ROUND_HALF_UP) != quoted.quantize(_CENT):
        raise RowRejected(
            f"total value {value} over quantity {quantity} is {price:.6f}, "
            f"which does not round to the traded price {quoted}"
        )

    return Fill(
        trader_id=trader_id,
        broker="fyers",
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
        quoted_price=quoted,
        trade_value=value,
        product=row["Product type"].strip() or None,
        raw_hash=raw_hash,
    )


def _commodity(name: str) -> tuple[Segment, str, date, Decimal | None, OptionType | None] | None:
    """An MCX contract named by its month, dated by MCX's rule in its profile, or refused."""
    match = _COMMODITY.match(name)
    if match is None:
        return None
    underlying, kind = match["u"], match["kind"]
    profile = registry.shipped().get(("MCX", underlying))
    if profile is None:
        raise RowRejected(f"commodity contract {name!r}: Scope has no MCX profile for it")
    try:
        expiry = registry.month_only_expiry(
            profile,
            month_expiry.OPTIONS if kind else month_expiry.FUTURES,
            2000 + int(match["yy"]),
            groww_orders._MONTHS[match["mon"]],
        )
    except month_expiry.NotHeld as exc:
        raise RowRejected(
            f"commodity contract {name!r} names its month but not its expiry day, "
            f"and MCX's day cannot be placed: {exc}"
        ) from exc
    if kind is None:
        return Segment.FUT, underlying, expiry, None, None
    return Segment.OPT, underlying, expiry, Decimal(match["strike"]), OptionType(kind)


def not_a_trade(row: dict[str, str]) -> bool:
    """Fyers' offsetting entry: product "-", stamped midnight, an NDIR order id."""
    return (
        row.get("Product type", "").strip() == "-"
        and row.get("Date and time", "").strip().endswith("12:00:00 AM")
        and row.get("FYERS order ID", "").strip().upper().startswith("NDIR")
    )


def period_key(row: dict[str, str]) -> str | None:
    """The trading day and segment a row belongs to, for reading several years as one."""
    try:
        # Only the day is kept, as a key; no zone is needed.
        day = datetime.strptime(row.get("Date and time", "").strip(), TIME_FORMAT).date()  # noqa: DTZ007
    except ValueError:
        return None
    return f"{day.isoformat()}|{row.get('Segment', '').strip().upper()}"


def parse(source: Iterable[str] | str | Path, *, trader_id: str, raw_hash: str) -> ParseResult:
    """Read Fyers' trade book, as CSV lines from its header down, into fills."""
    return table.read(
        source,
        format_id=FORMAT_ID,
        header=HEADER,
        parse_row=lambda row: _parse_row(row, trader_id, raw_hash),
        not_a_trade=not_a_trade,
    )
