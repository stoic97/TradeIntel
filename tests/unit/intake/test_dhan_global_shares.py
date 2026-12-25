"""Dhan's Global Transactions file: its share and ETF rows are read, and its count is named.

Found on a real Global file: every row naming a share or an ETF was set aside as "We couldn't
tell which contract this row is", because the reader knew only option and future names. A
Global row for a share names the company or fund as Dhan writes it (no OPT or FUT word, no
expiry), on NSE or BSE, with the day's buys, sells and Dhan's charges, as an option's row does.

Every row below is made up, in the real rows' shape. Each figure was worked by hand before the
reader was run.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from scripts import make_dhan_global_fixture as fixture
from services.production.api import brokers, row_words
from services.production.ctr.adapters import table
from services.production.ctr.intake import outcomes as oc
from services.production.ctr.intake import pipeline as pl
from services.shared.schemas.ctr_v1 import Direction, Segment, Side

ADAPTER_ID = "dhan_global_v1"
ETF, STEEL, POWER = "Made Up Nifty 50 ETF", "Made Up Steel Ltd", "Made Up Power Ltd"
NO_CHARGE = ("0.00",) * 7

# (day, scrip, exchange, bill, buy qty, buy value, sell qty, sell value,
#  brokerage, gst, stt, sebi, stamp, txn, other, gross amount)
OPTION = (
    "06 Apr 2026 00:00:00",
    "OPT NIFTY 09 Apr 2026 23000 CE",
    "NSE",
    "900001",
    "65",
    "6500.00",
    "65",
    "7150.00",
    "40.00",
    "7.20",
    "7.15",
    "0.01",
    "0.20",
    "2.44",
    "0.00",
    "593.00",
)
# A future (one lot of 65), bought on 6 Apr for 1495000.00 and sold for 1498250.00. Gross
# 1498250.00 - 1495000.00 = 3250.00.
FUTURE = (
    "06 Apr 2026 00:00:00",
    "FUT NIFTY 28 Apr 2026",
    "NSE",
    "900001",
    "65",
    "1495000.00",
    "65",
    "1498250.00",
    *NO_CHARGE,
    "3250.00",
)
# The ETF, bought on two days and sold on a third, as the real rows are: one side a day.
#   6 Apr: bought 10 for 2500.00 (250 each); charges 0.02 (transaction only)
#   7 Apr: bought 20 for 5100.00 (255 each); charges 0.04
#   9 Apr: sold 25 for 6500.00 (260 each); charges 0.01 GST + 0.01 SEBI + 0.05 txn
#          + 0.01 other = 0.08
# Oldest first, the sale takes 6 Apr's 10 (2500.00) and 15 of 7 Apr's 20 (5100.00 x 15/20 =
# 3825.00): one held trip of 25, from 6 Apr to 9 Apr, gross 6500.00 - 6325.00 = 175.00.
# 5 bought on 7 Apr are still held when the file ends: an open position, never a trade.
ETF_DAY_1 = (
    "06 Apr 2026 00:00:00",
    ETF,
    "NSE",
    "900011",
    "10",
    "2500.00",
    "0",
    "0.00",
    "0.00",
    "0.00",
    "0.00",
    "0.00",
    "0.00",
    "0.02",
    "0.00",
    "-2500.02",
)
ETF_DAY_2 = (
    "07 Apr 2026 00:00:00",
    ETF,
    "NSE",
    "900012",
    "20",
    "5100.00",
    "0",
    "0.00",
    "0.00",
    "0.00",
    "0.00",
    "0.00",
    "0.00",
    "0.04",
    "0.00",
    "-5100.04",
)
ETF_DAY_3 = (
    "09 Apr 2026 00:00:00",
    ETF,
    "NSE",
    "900013",
    "0",
    "0.00",
    "25",
    "6500.00",
    "0.00",
    "0.01",
    "0.00",
    "0.01",
    "0.00",
    "0.05",
    "0.01",
    "6499.92",
)
# A share on BSE, 4 bought for 4000.00 and 4 sold for 4100.00 on 8 Apr: in and out the same
# day, gross 100.00. Charges 1.00 + 0.18 + 1.03 + 0.00 + 0.12 + 0.13 + 0.00 = 2.46.
STEEL_DAY = (
    "08 Apr 2026 00:00:00",
    STEEL,
    "BSE",
    "900014",
    "4",
    "4000.00",
    "4",
    "4100.00",
    "1.00",
    "0.18",
    "1.03",
    "0.00",
    "0.12",
    "0.13",
    "0.00",
    "97.54",
)
# 10 bought and 4 sold on one day: the file can't say whether the 4 sold were bought that day
# or held from before, so which 6 were kept overnight is not known.
POWER_DAY = (
    "08 Apr 2026 00:00:00",
    POWER,
    "NSE",
    "900015",
    "10",
    "1000.00",
    "4",
    "420.00",
    "0.00",
    "0.01",
    "0.00",
    "0.00",
    "0.00",
    "0.03",
    "0.00",
    "-580.04",
)
# A commodity's row in no form the reader knows: still not read (MCX trades no shares).
MCX_UNKNOWN = (
    "08 Apr 2026 00:00:00", "Made Up Gold Spot", "MCX", "900016", "1", "7000.00", "0", "0.00",
    *NO_CHARGE, "-7000.00",
)  # fmt: skip

ALL_KINDS = [OPTION, FUTURE, ETF_DAY_1, ETF_DAY_2, STEEL_DAY, ETF_DAY_3]


def _text(rows) -> str:
    return pl.text_of(fixture.build(rows=rows))


def _parsed(rows):
    reader = oc.adapter_for(ADAPTER_ID)
    assert reader is not None
    return reader.parse(_text(rows).splitlines(), trader_id="t", raw_hash="0" * 64)


def _plan(rows) -> pl.ImportPlan:
    return pl.plan_import(
        _text(rows),
        production=True,
        context=pl.ImportContext(trader_id="t", source_account="A", code_version="test"),
    )


# ---------- gate 1: share and ETF rows are read, as OPT and FUT rows are ----------


def test_a_file_of_options_futures_and_shares_sets_aside_only_dhans_own_lines():
    got = _parsed(ALL_KINDS)
    # 6 trade rows and Dhan's 2 lines under the table: all 6 read, the 2 lines set aside.
    assert (got.rows_in, got.rows_read) == (8, 6)
    assert [r.reason for r in got.rejected] == [table.NOT_A_TRADE, table.NOT_A_TRADE]


def test_a_share_row_is_its_days_buy_or_sell_of_that_stock_at_the_days_value():
    fills = [f for f in _parsed(ALL_KINDS).fills if f.symbol == ETF]
    assert [(f.ts.date(), f.side, f.quantity, f.trade_value) for f in fills] == [
        (date(2026, 4, 6), Side.BUY, 10, Decimal("2500.00")),
        (date(2026, 4, 7), Side.BUY, 20, Decimal("5100.00")),
        (date(2026, 4, 9), Side.SELL, 25, Decimal("6500.00")),
    ]
    first = fills[0]
    assert (first.segment, first.exchange, first.expiry, first.strike, first.option_type) == (
        Segment.EQ,
        "NSE",
        None,
        None,
        None,
    )
    assert first.price == Decimal("250")  # 2500.00 / 10
    steel = [f for f in _parsed(ALL_KINDS).fills if f.symbol == STEEL]
    assert {f.exchange for f in steel} == {"BSE"}


def test_each_share_fill_carries_dhans_own_charges_for_its_row():
    got = _parsed(ALL_KINDS)
    charges = [(f.ts.date(), got.fill_charges[f.fill_id]) for f in got.fills if f.symbol == ETF]
    assert charges == [
        (date(2026, 4, 6), Decimal("0.02")),
        (date(2026, 4, 7), Decimal("0.04")),
        (date(2026, 4, 9), Decimal("0.08")),
    ]


def test_a_share_in_and_out_the_same_day_is_that_days_trade_with_its_charges():
    p = _plan(ALL_KINDS)
    by = {t.symbol: (t, src) for t, src in zip(p.trips, p.trip_fees_source, strict=True)}
    trip, source = by[STEEL]
    assert (trip.entry_ts.date(), trip.exit_ts.date()) == (date(2026, 4, 8), date(2026, 4, 8))
    assert (trip.quantity, trip.gross_pnl) == (4, Decimal("100.00"))
    assert (trip.fees, source) == (Decimal("2.46"), "statement")


def test_the_option_and_future_rows_read_as_before():
    assert sorted(t.gross_pnl for t in _plan(ALL_KINDS).trips if t.symbol == "NIFTY") == [
        Decimal("650.00"),
        Decimal("3250.00"),
    ]


# ---------- gate 2: a share held across days is a held position, never a same-day trade ----------


def test_a_share_bought_and_held_is_sold_from_its_oldest_days_as_one_held_trip():
    p = _plan(ALL_KINDS)
    etf = [t for t in p.trips if t.symbol == ETF]
    assert len(etf) == 1
    trip = etf[0]
    assert trip.direction is Direction.LONG
    assert (trip.entry_ts.date(), trip.exit_ts.date()) == (date(2026, 4, 6), date(2026, 4, 9))
    assert (trip.quantity, trip.gross_pnl) == (25, Decimal("175.00"))


def test_what_is_still_held_when_the_file_ends_is_an_open_position():
    # The 5 bought on 7 Apr and never sold.
    assert _plan(ALL_KINDS).open_positions == 1
    assert _plan([OPTION, FUTURE, STEEL_DAY]).open_positions == 0


def test_a_share_day_held_overnight_is_read_as_delivery_and_a_flat_day_as_intraday():
    fills = _parsed(ALL_KINDS).fills
    assert {f.product for f in fills if f.symbol == ETF} == {"DELIVERY"}
    assert {f.product for f in fills if f.symbol == STEEL} == {"INTRADAY"}


def test_a_share_day_that_cant_say_what_was_held_is_set_aside_in_plain_words():
    got = _parsed([*ALL_KINDS, POWER_DAY])
    assert got.rows_read == 6
    [power] = [r for r in got.rejected if r.reason != table.NOT_A_TRADE]
    said = row_words.plain(power.reason)
    assert said == row_words.SHARES_HELD_NOT_SAID
    assert said != row_words.CONTRACT_NOT_TOLD_APART


def test_a_share_rows_reason_is_never_that_its_contract_could_not_be_told():
    got = _parsed([*ALL_KINDS, POWER_DAY, MCX_UNKNOWN])
    by_row = {r.row: row_words.plain(r.reason) for r in got.rejected}
    shares = [row for row, said in by_row.items() if said == row_words.SHARES_HELD_NOT_SAID]
    contracts = [row for row, said in by_row.items() if said == row_words.CONTRACT_NOT_TOLD_APART]
    assert len(shares) == 1  # the share day that can't say what was held
    assert len(contracts) == 1  # the MCX row: no share trades on MCX


# ---------- gate 4: the Dhan card's "shares and F&O" is true of a Global file ----------


def test_a_global_file_holds_shares_and_f_and_o_as_the_card_says():
    assert "shares and F&O" in brokers.CARD_SUB
    assert pl.kinds_in(_text(ALL_KINDS)) == frozenset({pl.SHARES, pl.DERIVATIVES})


# ---------- the rows' numbers, as "What we read" counts them ----------


def test_dhans_own_lines_are_numbered_as_the_imports_rows_are_without_the_blank_lines():
    # The header is line 1 and the 6 rows lines 2 to 7; Dhan's blank lines hold nothing, so its
    # summary line is 8 and its note 9, as the import numbers them (one past each row).
    got = _parsed(ALL_KINDS)
    assert [r.row for r in got.rejected] == [8, 9]
    rows = {r.row_no: r.status for r in _plan(ALL_KINDS).rows}
    assert (rows[7], rows[8]) == ("EXCLUDED", "EXCLUDED")
