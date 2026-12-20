"""Symbol decoders: the only code a broker's map names. One registry, :data:`DECODERS`.

A broker writes its contracts in its own grammar: the exchanges' trading symbol (weekly
``NIFTY26N1724000CE``, monthly ``BANKNIFTY26NOV52000PE`` and ``NIFTY26NOVFUT``), Upstox's
structured columns, Angel One's contract strings (``OPTIDX NIFTY Nov 17 2026 24000.00 CE``).
Everything else about a file is declared in its map (``read_map``); turning a symbol and its
structured columns into a contract is the one thing a map can't say, so it is a small named
function here, unit-tested on made-up symbols.

A decoder is given the cells it reads, by the role the map gives each column, as written in
the file; the exchange the map read (or None where the map leaves it to the decoder); and the
trade's moment, so a contract that expired before it is refused. It returns the
:class:`Contract`, or raises ``table.RowRejected`` with the reason. A reason that says the
contract could not be told apart uses the words ``row_reason`` reads as line A ("contract",
"expiry", "instrument cannot be identified", "unknown month").
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal

from services.production.ctr.adapters import excel_cells, table
from services.production.ctr.adapters import groww_orders as exchange_symbols
from services.production.ctr.adapters.table import RowRejected
from services.production.ctr.profiles import month_expiry, registry
from services.shared.schemas.ctr_v1 import OptionType, Segment


@dataclass(frozen=True)
class Contract:
    exchange: str
    segment: Segment
    symbol: str
    expiry: date | None = None
    strike: Decimal | None = None
    option_type: OptionType | None = None


@dataclass(frozen=True)
class Decoder:
    roles: tuple[str, ...]
    """The columns it reads, by role; the map names a column for each."""
    gives_exchange: bool
    """Whether it says the exchange itself (from the symbol), where a map's file has none."""
    decode: Callable[[Mapping[str, str], str | None, datetime], Contract]


_OPTION_TYPES = {"CE": OptionType.CE, "PE": OptionType.PE}
_MONTHS = {
    m: i + 1
    for i, m in enumerate(
        ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC")
    )
}


# ---------- the exchanges' trading symbol, with an expiry column and an ISIN (Zerodha) ----------

_CURRENCY_SEGMENTS = frozenset({"CDS", "BCD", "CUR", "CURRENCY"})
_CURRENCY_VENUE = {"NSE": "CDS", "BSE": "BCD"}
"""A currency trade is kept on the exchange's currency segment (CDS, BCD), never read as an
equity derivative: it pays no STT, and no equity profile or rate row is its own."""
_SHARE_SEGMENTS = frozenset({"EQ"})
"""The equity segment's label: a row on it, on NSE or BSE, that is not a contract is a share,
ISIN or none (a trade fetched from Kite carries no ISIN)."""
_SHARE_EXCHANGES = frozenset({"NSE", "BSE"})
_WEEKDAY_RULE_SEGMENTS = frozenset({"FO", "F&O", "NFO", "BFO"})
"""Segments whose monthly expiry day the exchange's weekday rule gives, when the file leaves
the expiry column empty: equity derivatives on NSE and BSE only."""
_SERIAL_LIMIT = 10**5
"""A workbook's day number is a few tens of thousands; anything past this is not one."""


def read_day(raw: str) -> date | None:
    """A day as ISO text (``2026-11-17``) or as a workbook stores it (a day number)."""
    text = raw.strip()
    if not text:
        return None
    number = excel_cells.serial(text)
    if number is not None and number < _SERIAL_LIMIT:
        return excel_cells.day_of(text, ())
    try:
        return date.fromisoformat(text[:10])
    except ValueError as exc:
        raise RowRejected(f"unreadable date {raw!r}") from exc


def _symbol_with_expiry_column(
    symbol: str, exchange: str, segment: str, expiry_date: date | None
) -> tuple[Segment, str, date, Decimal | None, OptionType | None] | None:
    """A derivative's identity from its symbol and the expiry column, or None for a share."""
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


def nse_trading_symbol(cells: Mapping[str, str], venue: str | None, when: datetime) -> Contract:
    """The exchange's trading symbol, with the file's expiry column for the day a monthly
    symbol leaves out (the only source for a commodity or currency month); where the symbol
    names a day too, the two must agree. A share is a symbol with an ISIN, or one on the EQ
    segment of NSE or BSE (a trade fetched from Kite carries no ISIN). A currency trade stays
    on its currency segment."""
    assert venue is not None  # the map reads the exchange (read_map checks it)
    symbol_text = cells["symbol"].strip()
    segment_label = cells["segment"].strip().upper()
    exchange = _CURRENCY_VENUE.get(venue, venue) if segment_label in _CURRENCY_SEGMENTS else venue
    if not symbol_text:
        raise RowRejected("symbol is empty")
    try:
        contract = _symbol_with_expiry_column(
            symbol_text, exchange, segment_label, read_day(cells["expiry"])
        )
    except ValueError as exc:  # a day that does not exist in its month
        raise RowRejected(f"symbol {symbol_text!r} names no real expiry: {exc}") from exc
    if contract is not None:
        segment, symbol, expiry, strike, option_type = contract
        if expiry < when.date():
            raise RowRejected(f"contract {symbol_text!r} expired {expiry}, before the trade")
        return Contract(exchange, segment, symbol, expiry, strike, option_type)
    if cells["isin"].strip() or (segment_label in _SHARE_SEGMENTS and exchange in _SHARE_EXCHANGES):
        return Contract(exchange, Segment.EQ, symbol_text)
    raise RowRejected(
        f"symbol {symbol_text!r} is not a contract name and the row has no ISIN -- "
        "the instrument cannot be identified"
    )


# ---------- the exchanges' trading symbol, derivatives only, no exchange column (Fyers) ----------

BSE_UNDERLYINGS = frozenset({"SENSEX", "BANKEX", "SENSEX50"})


def _exchange_of(name: str) -> str:
    """SENSEX and BANKEX contracts are BSE's; every other contract is NSE's."""
    for underlying in BSE_UNDERLYINGS:
        if name.startswith(underlying) and name[len(underlying) : len(underlying) + 2].isdigit():
            return "BSE"
    return "NSE"


def nse_trading_symbol_derivative(
    cells: Mapping[str, str], venue: str | None, when: datetime
) -> Contract:
    """A derivative by its trading symbol alone; a monthly expiry is the exchange's last
    expiry weekday, moved to the trading day before a holiday. The exchange is the symbol's."""
    name = cells["symbol"].strip().upper()
    if not name:
        raise RowRejected("name is empty -- the instrument cannot be identified")
    exchange = _exchange_of(name)
    try:
        contract = exchange_symbols._contract(name, "", exchange)
    except exchange_symbols.RowRejected as exc:
        raise RowRejected(str(exc)) from exc
    except ValueError as exc:  # a day that does not exist in its month
        raise RowRejected(f"symbol {name!r} names no real expiry: {exc}") from exc
    if contract is None:
        raise RowRejected(f"symbol {name!r} is not a contract -- the contract cannot be identified")
    segment, symbol, expiry, strike, option_type = contract
    if expiry < when.date():
        raise RowRejected(f"contract {name!r} expired {expiry}, before the trade")
    return Contract(exchange, segment, symbol, expiry, strike, option_type)


# ---------- MCX's contracts written with their month and no day (Fyers' Commodity rows) ----------

_MCX_MONTH_SYMBOL = re.compile(
    rf"^(?P<u>[A-Z][A-Z0-9]*?)(?P<yy>\d{{2}})(?P<mon>{exchange_symbols._MON})"
    rf"(?:(?P<strike>\d+(?:\.\d+)?)(?P<kind>CE|PE)|FUT)$"
)


def mcx_month_symbol(name: str, when: datetime) -> Contract:
    """An MCX contract written underlying, year, month and strike plus side (or ``FUT``), with
    no day (``CRUDEOIL26DEC7900CE``, ``CRUDEOILM26DECFUT``). The day is MCX's: the underlying's
    profile carries MCX's rule and ``registry.month_only_expiry`` works it out from that and
    MCX's own days. A contract it cannot place is refused with the reason, never a guessed day."""
    match = _MCX_MONTH_SYMBOL.match(name)
    if match is None:
        raise RowRejected(
            f"commodity contract {name!r} is not in the form this reader knows -- "
            "the contract cannot be identified"
        )
    underlying, kind = match["u"], match["kind"]
    profile = registry.shipped().get(("MCX", underlying))
    if profile is None:
        raise RowRejected(f"commodity contract {name!r}: Scope has no MCX profile for it")
    try:
        expiry = registry.month_only_expiry(
            profile,
            month_expiry.OPTIONS if kind else month_expiry.FUTURES,
            2000 + int(match["yy"]),
            exchange_symbols._MONTHS[match["mon"]],
        )
    except month_expiry.NotHeld as exc:
        raise RowRejected(
            f"commodity contract {name!r} names its month but not its expiry day, "
            f"and MCX's day cannot be placed: {exc}"
        ) from exc
    if expiry < when.date():
        raise RowRejected(f"contract {name!r} expired {expiry}, before the trade")
    if kind is None:
        return Contract("MCX", Segment.FUT, underlying, expiry)
    return Contract(
        "MCX", Segment.OPT, underlying, expiry, Decimal(match["strike"]), _OPTION_TYPES[kind]
    )


COMMODITY = "COMMODITY"


def fyers_trading_symbol(cells: Mapping[str, str], venue: str | None, when: datetime) -> Contract:
    """Fyers' Name column, read by its Segment: a ``Commodity`` row is MCX's contract named by
    its month (:func:`mcx_month_symbol`); every other row is a derivative by its trading symbol
    (:func:`nse_trading_symbol_derivative`)."""
    if cells["segment"].strip().upper() != COMMODITY:
        return nse_trading_symbol_derivative(cells, venue, when)
    name = cells["symbol"].strip().upper()
    if not name:
        raise RowRejected("name is empty -- the instrument cannot be identified")
    return mcx_month_symbol(name, when)


# ---------- Upstox's structured columns ----------

_UPSTOX_DATES = ("%d-%m-%Y", "%d/%m/%Y")
_UPSTOX_OPTIONS = {"EUROPEAN CALL": OptionType.CE, "EUROPEAN PUT": OptionType.PE}
_UPSTOX_UNDERLYINGS = {"BSX": "SENSEX"}  # BSE's own contract code, as the report writes it


def upstox_contract(cells: Mapping[str, str], venue: str | None, when: datetime) -> Contract:
    """An F&O row is an option by its Instrument Type (European call or put; no futures row
    has been described, so a future is refused), its underlying by Scrip Code (or Company),
    its expiry and strike by their columns. An equity row is its Scrip Code."""
    assert venue is not None  # the map reads the exchange (read_map checks it)
    if cells["segment"].strip().upper() != "FO":
        symbol = cells["code"].strip().upper()
        if not symbol:
            raise RowRejected("scrip code is empty -- the instrument cannot be identified")
        return Contract(venue, Segment.EQ, symbol)
    kind = " ".join(cells["kind"].split()).upper()
    if kind not in _UPSTOX_OPTIONS:
        raise RowRejected(
            f"instrument type {cells['kind'].strip()!r} is not a European call "
            "or put -- the instrument cannot be identified"
        )
    code = cells["code"].strip().upper() or cells["company"].strip().upper()
    symbol = _UPSTOX_UNDERLYINGS.get(code, code)
    expiry = excel_cells.day_of(cells["expiry"], _UPSTOX_DATES)
    if expiry is None:
        raise RowRejected(f"Expiry is not a date: {cells['expiry']!r}")
    if expiry < when.date():
        raise RowRejected(f"contract expiry {expiry} is before the trade")
    strike = table.number(cells["strike"], "Strike Price")
    if strike <= 0:
        raise RowRejected("strike is not positive -- the contract cannot be identified")
    return Contract(venue, Segment.OPT, symbol, expiry, strike, _UPSTOX_OPTIONS[kind])


# ---------- Angel One's contract strings ----------

_ANGEL_OPTION = re.compile(
    r"^(?P<inst>OPTIDX|OPTSTK|BSXOPT)\s+(?P<u>\S+)\s+(?P<mon>[A-Za-z]{3})\s+(?P<dd>\d{1,2})\s+"
    r"(?P<yyyy>\d{4})\s+(?P<strike>\d+(?:\.\d+)?)\s+(?P<kind>CE|PE)(?:\s+\(\w+\))?$"
)


def angelone_contract(cells: Mapping[str, str], venue: str | None, when: datetime) -> Contract:
    """Segment FUTURES holds options written ``OPTIDX NIFTY Nov 17 2026 24000.00 CE (BT)``
    (``OPTSTK`` for a stock's, ``BSXOPT`` for SENSEX on BSE); no futures row has been described,
    so a future is refused. Segment CAPITAL is a share, its name less ``-EQ``."""
    assert venue is not None  # the map reads the exchange (read_map checks it)
    name = " ".join(cells["name"].split())
    segment_label = cells["segment"].strip().upper()
    if segment_label == "FUTURES":
        match = _ANGEL_OPTION.match(name.upper())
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
        if expiry < when.date():
            raise RowRejected(f"contract {name!r} expired {expiry}, before the trade")
        return Contract(
            venue,
            Segment.OPT,
            match["u"],
            expiry,
            Decimal(match["strike"]),
            OptionType(match["kind"]),
        )
    if segment_label == "CAPITAL":
        symbol = re.sub(r"-EQ$", "", name.upper())
        if not symbol:
            raise RowRejected("scrip is empty -- the instrument cannot be identified")
        return Contract(venue, Segment.EQ, symbol)
    raise RowRejected(f"segment {segment_label!r} is not one this reader knows")


# ---------- a symbol column the trader pointed at, any broker (columns he confirmed) ----------

_SHARE = re.compile(r"^(?P<u>[A-Z0-9][A-Z0-9&]*(?:-[A-Z0-9&]+)*?)(?:-(?:EQ|BE))?$")
"""A share as the exchanges write it (``RELIANCE``, ``M&M``, ``BAJAJ-AUTO``): letters, digits,
``&`` and ``-`` only, no spaces; the ``-EQ`` or ``-BE`` series some brokers add is left off."""

SUMMARY_WORDS = frozenset(
    {
        "TOTAL",
        "TOTALS",
        "SUBTOTAL",
        "SUB-TOTAL",
        "GRANDTOTAL",
        "GRAND-TOTAL",
        "GRAND TOTAL",
        "NET",
        "NETTOTAL",
        "NET-TOTAL",
        "NET TOTAL",
        "SUMMARY",
    }
)
"""The words a summary line is labelled with in a symbol column: never a share's symbol."""

_SHARE_VENUES = frozenset({"NSE", "BSE"})


def trading_symbol(cells: Mapping[str, str], venue: str | None, when: datetime) -> Contract:
    """A broker's symbol column, read where the trader said it is: the exchanges' trading
    symbol of a future or an option (its exchange the symbol's, its monthly expiry the
    exchange's weekday rule), or a share's symbol. A share is read on BSE where the file's
    exchange column (one he confirmed) says BSE, else on NSE. Anything else is refused with its
    reason, never guessed at: a name with spaces, a description, a code, a summary line's label
    (:data:`SUMMARY_WORDS`)."""
    name = " ".join(cells["symbol"].split()).upper()
    if not name:
        raise RowRejected("symbol is empty -- the instrument cannot be identified")
    if name in SUMMARY_WORDS:
        raise RowRejected(f"{name!r} labels a summary line, not a trade's symbol")
    if any(form.match(name) for form in exchange_symbols._FORMS):
        return nse_trading_symbol_derivative({"symbol": name}, venue, when)
    share = _SHARE.match(name)
    if share is None:
        raise RowRejected(
            f"symbol {name!r} is neither a share's symbol nor a contract's -- "
            "the instrument cannot be identified"
        )
    return Contract(venue if venue in _SHARE_VENUES else "NSE", Segment.EQ, share["u"])


DECODERS: dict[str, Decoder] = {
    "nse_trading_symbol": Decoder(
        ("symbol", "isin", "segment", "expiry"), False, nse_trading_symbol
    ),
    "nse_trading_symbol_derivative": Decoder(("symbol",), True, nse_trading_symbol_derivative),
    "fyers_trading_symbol": Decoder(("symbol", "segment"), True, fyers_trading_symbol),
    "upstox_contract": Decoder(
        ("segment", "kind", "code", "company", "expiry", "strike"), False, upstox_contract
    ),
    "angelone_contract": Decoder(("name", "segment"), False, angelone_contract),
    "trading_symbol": Decoder(("symbol",), True, trading_symbol),
}
"""Every symbol grammar a map may name, by name."""
