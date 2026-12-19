"""TICKET-1282, Fyers: Reports -> Trade Book, one file per financial year, read into fills.

The layout is taken from the public domain, as the founder ruled for gate line 2 (Jira comment
18496): Fyers' own support page names the columns, and public open-source readers of the
real CSV record a header that differs from it. The ruling says to follow the broker's page
and note the difference, so the page's header is the reader's own and the recorded one is
read the same. Every figure here is made up.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from scripts import make_fyers_fixture as fixture
from services.production.charges import brokerage
from services.production.ctr.adapters import table
from services.production.ctr.intake import outcomes as oc
from services.production.ctr.intake import pipeline as pl
from services.production.ctr.reconstruct import reconstruct
from services.shared.schemas.ctr_v1 import OptionType, Segment, Side

IST = ZoneInfo("Asia/Kolkata")
ADAPTER_ID = "fyers_tradebook_v1"


def adapter() -> oc.Adapter:
    found = oc.adapter_for(ADAPTER_ID)
    assert found is not None, "no Fyers adapter in the registry"
    return found


def text(rows: list[tuple] | None = None, **kw) -> str:
    return pl.text_of(fixture.build(rows, **kw))


def read(body: str):
    return adapter().parse(body.splitlines(), trader_id="t", raw_hash="0" * 64)


def parsed():
    return read(text())


def plan(body: str, *, production: bool = True) -> pl.ImportPlan:
    return pl.plan_import(
        body,
        production=production,
        context=pl.ImportContext(trader_id="t", source_account="A", code_version="test"),
    )


# ---------- gate 1: its own reader and file map ----------


def test_the_csv_is_read_from_its_header_under_the_report_preamble():
    body = text()
    assert body.splitlines()[0] == ",".join(fixture.HEADER)
    for preamble in ("Tradebook report", "Date Range", "Download Timestamp"):
        assert preamble not in body
    chosen = oc.select_adapter(body)
    assert chosen is not None and chosen.adapter_id == ADAPTER_ID


def test_the_header_the_open_source_readers_record_reads_the_same():
    observed = text(observed=True)
    assert observed.splitlines()[0] == ",".join(fixture.HEADER)
    assert [f.fill_id for f in read(observed).fills] == [f.fill_id for f in parsed().fills]


def test_the_real_files_crlf_line_ends_read_the_same():
    crlf = text(crlf=True)
    assert [f.fill_id for f in read(crlf).fills] == [f.fill_id for f in parsed().fills]


def test_its_map_names_reports_trade_book_one_file_per_financial_year():
    m = adapter().file_map()
    assert m.broker == "Fyers"
    assert m.wanted.broker_name == "Trade Book"
    assert m.wanted.where_it_lives == "Reports"
    assert "financial year" in (m.wanted.note or "")
    assert m.quantity_unit == "units"
    # gate line 2, ruled 18 Dec 2026 (comment 18496): the public-domain layout is the owner's read
    assert m.verified is True and m.verified_on == "2026-12-18"


def test_the_offsetting_entry_is_counted_and_set_aside_as_not_a_trade():
    """Review of #419, change 2: Fyers' NDIR entry is a row, counted and set aside with its
    reason, never dropped before the count and never read as a fill."""
    assert "NDIR" in text()
    got = parsed()
    assert got.rows_in == 15
    assert len(got.fills) == 11
    (aside,) = [r for r in got.rejected if r.reason == table.NOT_A_TRADE]
    assert "NDIR" in aside.raw


# ---------- what a row becomes ----------


def test_a_weekly_option_is_its_contract_on_nse_at_its_time():
    (buy,) = [f for f in parsed().fills if f.symbol == "NIFTY" and f.side is Side.BUY
              and f.segment is Segment.OPT]  # fmt: skip
    assert (buy.exchange, buy.expiry, buy.strike, buy.option_type) == (
        "NSE",
        date(2026, 11, 17),
        Decimal("24000"),
        OptionType.CE,
    )
    assert buy.ts == datetime(2026, 11, 11, 9, 25, 10, tzinfo=IST)
    assert buy.quantity == 130 and buy.trade_value == Decimal("13715.00")
    assert buy.product == "Intraday"


def test_sensex_is_on_bse():
    assert {f.exchange for f in parsed().fills if f.symbol == "SENSEX"} == {"BSE"}


def test_a_monthly_future_expires_on_the_months_last_tuesday():
    futures = {f.expiry for f in parsed().fills if f.segment is Segment.FUT}
    # NSE's monthly expiry is the month's last Tuesday: 29 Dec 2026, and 28 Apr 2026
    assert futures == {date(2026, 12, 29), date(2026, 4, 28)}


@pytest.mark.parametrize(
    ("words", "marker"),
    [
        ("does not round to", ",9,999.00,"),
        ("segment", ",Capital Market,"),
    ],
)
def test_a_row_that_cannot_be_read_is_rejected_with_its_reason(words, marker):
    (refused,) = [r for r in parsed().rejected if marker in r.raw]
    assert words in refused.reason


def test_a_commodity_option_reads_on_mcxs_day_and_one_it_cannot_place_is_refused():
    """MCX options are written without a day (underlying, year, month, strike, side). The day
    is MCX's rule's (TICKET-1300): the December 2026 crude option expires 16 Dec 2026, two
    business days before the future's 18 Dec. A contract the rule cannot place is refused with
    that reason, and the page says the contract could not be told apart (signed line A), never
    a guessed day."""
    from services.production.api import row_words

    row = ("CRUDEOIL26DEC7900CE", "11 Nov 2026, 07:00:00 PM", "BUY", "Intraday", "100", "90",
           "9,000.00", "Commodity", "1.8E+15", "2.6E+13")  # fmt: skip
    fills = read(text([row])).fills
    assert len(fills) == 1
    fill = fills[0]
    assert (fill.exchange, fill.symbol, fill.expiry) == ("MCX", "CRUDEOIL", date(2026, 12, 16))
    got = read(text([("GOLDM26DEC130000CE", *row[1:])]))
    assert got.fills == []
    (refused,) = got.rejected
    assert "names its month but not its expiry day" in refused.reason
    assert row_words.plain(refused.reason) == row_words.CONTRACT_NOT_TOLD_APART


def test_the_trade_book_has_no_charges_so_every_figure_is_gross():
    assert parsed().fees_available is False


# ---------- gate 4: one file per financial year, dropped together, make one record ----------


def test_two_financial_years_make_one_record_and_a_trade_across_the_year_end_is_one_trip():
    last = text(year="last")
    this = text()
    assert pl.files_kept([last], this) == [0]
    together = read(pl.combine([last, this]))
    trips = reconstruct(together.fills).round_trips
    (april,) = [t for t in trips if t.expiry == date(2026, 4, 28)]
    assert april.gross_pnl == Decimal("7800.00")  # 65 x (23620.00 - 23500.00)


def test_the_same_year_dropped_twice_adds_no_trade():
    this = text()
    assert read(pl.combine([this, this])).rows_in == parsed().rows_in


# ---------- gate 5: its brokerage preset, with its source ----------


def test_its_brokerage_preset_is_fyers_published_plan_with_its_source():
    p = brokerage.preset("fyers")
    assert p.name == "Fyers" and "fyers.in" in p.source and p.read_on
    # Fyers' charges list, read 18 Dec 2026: options Rs 20 flat; futures and intraday the
    # lower of Rs 20 or 0.03%; delivery the lower of Rs 20 or 0.3%
    assert brokerage.per_order("fyers", "OPT", Decimal("100000")) == Decimal("20")
    assert brokerage.per_order("fyers", "FUT", Decimal("50000")) == Decimal("15")
    assert brokerage.per_order("fyers", "EQ_INTRADAY", Decimal("10000")) == Decimal("3")
    assert brokerage.per_order("fyers", "EQ_DELIVERY", Decimal("5000")) == Decimal("15")


def test_in_production_the_file_is_read():
    p = plan(text())
    assert p.adapter_id == ADAPTER_ID and p.rows_parsed == 11  # with the two MCX trips' four rows


def test_the_fixture_is_what_its_script_writes():
    assert Path("data/fixtures/fyers_tradebook_sample.csv").read_bytes() == fixture.build(), (
        "run: uv run python -m scripts.make_fyers_fixture"
    )
