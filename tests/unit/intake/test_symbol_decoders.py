"""TICKET-1287: each symbol decoder, on made-up symbols. The decoders are the only code a map names.

Every symbol, code and day here is made up. The expected contracts are read off the symbols by
hand: the grammar is the exchanges' (year, then the weekly month code and day, or the month's
name), Upstox's columns, and Angel One's strings.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest

from services.production.ctr.adapters import symbols
from services.production.ctr.adapters.table import RowRejected
from services.production.ctr.intake.row_reason import which
from services.shared.schemas.ctr_v1 import OptionType, Segment

IST = ZoneInfo("Asia/Kolkata")
WHEN = datetime(2026, 11, 10, 10, 0, tzinfo=IST)


def zerodha(symbol: str, *, isin="", segment="FO", expiry="", venue="NSE"):
    cells = {"symbol": symbol, "isin": isin, "segment": segment, "expiry": expiry}
    return symbols.nse_trading_symbol(cells, venue, WHEN)


def test_a_weekly_option_is_read_from_its_symbol():
    got = zerodha("WIDGETIDX26N1724000CE")
    assert (got.segment, got.symbol, got.expiry, got.strike, got.option_type) == (
        Segment.OPT,
        "WIDGETIDX",
        date(2026, 11, 17),
        Decimal("24000"),
        OptionType.CE,
    )


def test_a_monthly_future_takes_its_day_from_the_expiry_column():
    got = zerodha("WIDGETOIL26DECFUT", segment="COM", expiry="2026-12-18", venue="MCX")
    assert (got.exchange, got.segment, got.expiry) == ("MCX", Segment.FUT, date(2026, 12, 18))


def test_a_currency_future_stays_on_the_currency_segment():
    got = zerodha("USDINR26NOVFUT", segment="CDS", expiry="2026-11-26")
    assert got.exchange == "CDS"


def test_a_share_is_a_symbol_with_an_isin():
    got = zerodha(" WIDGETCO ", isin="INE000000001", segment="EQ")
    assert (got.segment, got.symbol, got.expiry) == (Segment.EQ, "WIDGETCO", None)


@pytest.mark.parametrize("venue", ["NSE", "BSE"])
def test_a_share_on_the_eq_segment_needs_no_isin(venue):
    """A trade fetched from Kite carries no ISIN; its EQ segment on NSE or BSE says it is a
    share (1276)."""
    got = zerodha("WIDGETCO", segment="EQ", venue=venue)
    assert (got.exchange, got.segment, got.symbol, got.expiry) == (
        venue,
        Segment.EQ,
        "WIDGETCO",
        None,
    )


def test_a_symbol_off_the_eq_segment_with_no_isin_is_still_refused():
    with pytest.raises(RowRejected, match="has no ISIN"):
        zerodha("WIDGETCO", segment="COM", venue="MCX")


@pytest.mark.parametrize(
    ("symbol", "more", "words", "line"),
    [
        ("WIDGETCO", {}, "is not a contract name and the row has no ISIN", "A"),
        ("WIDGETOIL26DECFUT", {"segment": "COM"}, "expiry_date is empty", "A"),
        ("WIDGETIDX26N1724000CE", {"expiry": "2026-11-18"}, "names expiry 2026-11-17", "A"),
        ("WIDGETIDX26N0324000CE", {}, "expired 2026-11-03, before the trade", "A"),
        ("", {}, "symbol is empty", "B"),
    ],
)
def test_a_symbol_that_cannot_be_placed_is_refused_with_its_reason(symbol, more, words, line):
    with pytest.raises(RowRejected) as refused:
        zerodha(symbol, **more)
    assert words in str(refused.value)
    assert which(str(refused.value)) == line


def test_a_derivative_symbol_alone_says_its_exchange():
    nse = symbols.nse_trading_symbol_derivative({"symbol": "widgetidx26n1724000pe"}, None, WHEN)
    bse = symbols.nse_trading_symbol_derivative({"symbol": "SENSEX26N1982000CE"}, None, WHEN)
    assert (nse.exchange, nse.symbol, nse.option_type) == ("NSE", "WIDGETIDX", OptionType.PE)
    assert (bse.exchange, bse.expiry) == ("BSE", date(2026, 11, 19))


def test_a_derivative_decoder_refuses_a_share():
    with pytest.raises(RowRejected, match="is not a contract"):
        symbols.nse_trading_symbol_derivative({"symbol": "WIDGETCO"}, None, WHEN)


def fyers(symbol: str, segment: str = "Commodity"):
    return symbols.fyers_trading_symbol({"symbol": symbol, "segment": segment}, None, WHEN)


def test_fyers_commodity_row_is_mcxs_contract_on_mcxs_day():
    """TICKET-1300: a Commodity row names its month and no day; MCX's rule in the profile
    gives the day. Crude's December 2026 option is two business days before the 18 Dec future
    (17, 16 Dec); the Gold Mini future of December 2026 is the 5th, a Saturday, so 4 Dec."""
    opt = fyers("crudeoil26dec7900ce")
    fut = fyers("GOLDM26DECFUT")
    assert (opt.exchange, opt.segment, opt.symbol) == ("MCX", Segment.OPT, "CRUDEOIL")
    assert (opt.expiry, opt.strike, opt.option_type) == (date(2026, 12, 16), 7900, OptionType.CE)
    assert (fut.exchange, fut.segment, fut.expiry) == ("MCX", Segment.FUT, date(2026, 12, 4))


def test_fyers_derivative_row_is_read_as_before():
    got = fyers("SENSEX26N1982000CE", "Derivatives")
    assert (got.exchange, got.expiry) == ("BSE", date(2026, 11, 19))


@pytest.mark.parametrize(
    ("symbol", "words"),
    [
        ("CRUDEOIL25OCT5600CE", "MCX's expiry days before 2026 aren't held in Scope yet"),
        ("CRUDEOIL27JAN7900CE", "MCX's 2027 holiday list isn't held in Scope yet"),
        ("WIDGETOIL26DEC300CE", "no rule is held"),
        ("NATURALGAS26DEC300CE", "no MCX profile"),
        ("CRUDEOIL26DEC", "is not in the form this reader knows"),
    ],
)
def test_fyers_commodity_row_mcx_cannot_place_is_refused_as_line_a(symbol, words):
    with pytest.raises(RowRejected) as refused:
        fyers(symbol)
    assert words in str(refused.value)
    assert which(str(refused.value)) == "A"


def upstox(**cells):
    row = {"segment": "FO", "kind": "European Call", "code": "WIDGETIDX", "company": "",
           "expiry": "17-11-2026", "strike": "24000"} | cells  # fmt: skip
    return symbols.upstox_contract(row, "NSE", WHEN)


def test_upstox_reads_an_option_from_its_columns_and_bsx_is_sensex():
    got = upstox()
    assert (got.segment, got.symbol, got.expiry, got.strike, got.option_type) == (
        Segment.OPT,
        "WIDGETIDX",
        date(2026, 11, 17),
        Decimal("24000"),
        OptionType.CE,
    )
    assert upstox(code="BSX", kind="European Put").symbol == "SENSEX"
    assert upstox(segment="EQ", code="widgetco").symbol == "WIDGETCO"


@pytest.mark.parametrize(
    ("cells", "words"),
    [
        ({"kind": "Future"}, "is not a European call or put"),
        ({"expiry": "someday"}, "Expiry is not a date"),
        ({"expiry": "03-11-2026"}, "is before the trade"),
        ({"strike": "0"}, "strike is not positive"),
    ],
)
def test_upstox_refuses_what_it_cannot_place(cells, words):
    with pytest.raises(RowRejected, match=words):
        upstox(**cells)


def angel(name: str, segment: str = "FUTURES"):
    return symbols.angelone_contract({"name": name, "segment": segment}, "NSE", WHEN)


def test_angel_one_reads_its_option_strings_and_its_shares():
    got = angel("OPTIDX WIDGETIDX Nov 17 2026 24000.00 CE (BT)")
    assert (got.symbol, got.expiry, got.strike, got.option_type) == (
        "WIDGETIDX",
        date(2026, 11, 17),
        Decimal("24000.00"),
        OptionType.CE,
    )
    assert angel("WIDGETCO-EQ", segment="CAPITAL").symbol == "WIDGETCO"


@pytest.mark.parametrize(
    ("name", "segment", "words"),
    [
        ("FUTIDX WIDGETIDX Dec 29 2026 (BT)", "FUTURES", "is not an option in the form"),
        ("OPTIDX WIDGETIDX Nov 31 2026 24000 CE", "FUTURES", "names no real expiry"),
        ("WIDGETCO", "COMMODITY", "segment 'COMMODITY' is not one"),
    ],
)
def test_angel_one_refuses_what_it_cannot_place(name, segment, words):
    with pytest.raises(RowRejected, match=words):
        angel(name, segment)


def test_every_decoder_names_the_columns_it_reads():
    assert set(symbols.DECODERS) == {
        "nse_trading_symbol",
        "nse_trading_symbol_derivative",
        "fyers_trading_symbol",
        "upstox_contract",
        "angelone_contract",
        "trading_symbol",  # 1288: the symbol column a trader pointed at
    }
    for decoder in symbols.DECODERS.values():
        assert decoder.roles and callable(decoder.decode)
