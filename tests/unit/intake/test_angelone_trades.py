"""TICKET-1282, Angel One: Trades and Charges -> Download Trade History, read into fills.

The layout is taken from the public domain, as the founder ruled for gate line 2 (Jira comment
18496): Angel One's support pages, checked against public open-source readers of the same
file. Every figure here is made up.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from scripts import make_angelone_fixture as fixture
from services.production.charges import brokerage
from services.production.ctr.adapters import filemap, table
from services.production.ctr.intake import outcomes as oc
from services.production.ctr.intake import pipeline as pl
from services.shared.schemas.ctr_v1 import OptionType, Segment, Side

IST = ZoneInfo("Asia/Kolkata")
ADAPTER_ID = "angelone_trades_v1"
HEADER = ",".join(str(h) for h in fixture.HEADER)


def adapter() -> oc.Adapter:
    found = oc.adapter_for(ADAPTER_ID)
    assert found is not None, "no Angel One adapter in the registry"
    return found


def text(chosen: list[tuple] | None = None) -> str:
    return pl.text_of(fixture.build(chosen))


def parsed(chosen: list[tuple] | None = None):
    return adapter().parse(text(chosen).splitlines(), trader_id="t", raw_hash="0" * 64)


def plan(body: str, *, production: bool = True) -> pl.ImportPlan:
    return pl.plan_import(
        body,
        production=production,
        context=pl.ImportContext(trader_id="t", source_account="A", code_version="test"),
    )


# ---------- gate 1: its own reader and file map ----------


def test_the_header_on_row_34_is_found_under_the_charges_summary():
    body = text()
    assert body.splitlines()[0] == HEADER
    for preamble in ("X000000", "Charges Summary", "TradeBook And Charges"):
        assert preamble not in body
    chosen = oc.select_adapter(body)
    assert chosen is not None and chosen.adapter_id == ADAPTER_ID


def test_its_map_names_trades_and_charges_download_trade_history():
    m = adapter().file_map()
    assert m.broker == "Angel One"
    assert m.wanted.broker_name == "Download Trade History"
    assert m.wanted.where_it_lives == "Trades and Charges"
    assert m.quantity_unit == "units"
    # Not verified until a real export is read against it (founder's ruling, 18 Dec 2026,
    # after review): production refuses it, and the door and the upload page don't list it.
    assert m.verified is False and m.verified_on is None
    assert any(e.broker_name == "Ledger" and not e.is_the_one_we_need for e in m.exports)


def test_the_brokerage_line_and_the_note_are_counted_and_set_aside_with_their_reason():
    """Review of #419, change 2: the broker's own lines are never dropped before they are
    counted. Each is a row, set aside as not a trade, so a test too wide would show."""
    body = text()
    assert ",O-101,," in body  # the brokerage line: quantity 0, no trade id
    assert "Data Accurate Till" in body
    got = parsed()
    assert got.rows_in == 11
    assert len(got.fills) == 7
    aside = [r for r in got.rejected if r.reason == table.NOT_A_TRADE]
    assert len(aside) == 2 and ",O-101,," in aside[0].raw and "Data Accurate Till" in aside[1].raw
    rows = plan(body, production=False).rows
    assert [(r.status, r.reason) for r in rows if r.reason == table.NOT_A_TRADE] == [
        ("EXCLUDED", table.NOT_A_TRADE)
    ] * 2


# ---------- what a row becomes ----------


def test_an_index_option_row_is_its_contract_with_its_time():
    first = parsed().fills[0]
    assert (first.exchange, first.segment, first.symbol) == ("NSE", Segment.OPT, "NIFTY")
    assert (first.expiry, first.strike, first.option_type) == (
        date(2026, 11, 17),
        Decimal("24000.00"),
        OptionType.CE,
    )
    assert first.side is Side.BUY and first.quantity == 65 and first.price == Decimal("110")
    assert first.ts == datetime(2026, 11, 11, 9, 30, tzinfo=IST)
    assert first.product == "Carryforward"


def test_a_sell_takes_its_price_from_sell_price():
    sells = [f for f in parsed().fills if f.side is Side.SELL and f.symbol == "NIFTY"]
    assert [f.price for f in sells] == [Decimal("125.4")]


def test_a_sensex_option_is_on_bse_and_a_share_drops_its_series():
    fills = parsed().fills
    assert {f.exchange for f in fills if f.symbol == "SENSEX"} == {"BSE"}
    shares = [f for f in fills if f.segment is Segment.EQ]
    assert {(f.symbol, f.exchange, f.product) for f in shares} == {("RELIANCE", "NSE", "Intraday")}


@pytest.mark.parametrize(
    ("words", "trade_id"),
    [
        ("no time of day", "T-4001"),  # a date with no clock: a time is never invented
        ("cannot be identified", "T-4002"),  # a future: its form has not been described
    ],
)
def test_a_row_that_cannot_be_read_is_rejected_with_its_reason(words, trade_id):
    (refused,) = [r for r in parsed().rejected if f",{trade_id}," in r.raw]
    assert words in refused.reason


def test_the_charges_columns_are_not_read_so_every_figure_is_gross():
    assert parsed().fees_available is False


# ---------- gate 4: Week / Month / Custom pieces make one record, no trade twice ----------


def _on(*days: str) -> list[tuple]:
    return [r for r in fixture.ROWS if r[10][:10] in days]


def test_a_week_and_the_month_around_it_make_one_record_with_no_trade_twice():
    week = text(_on("2026-11-11", "2026-11-12"))
    month = text()
    # Every day of the week is in the month: the month is a newer download of the same thing.
    assert pl.files_kept([week], month) == []
    together = adapter().parse(
        pl.combine([week, month]).splitlines(), trader_id="t", raw_hash="0" * 64
    )
    assert sorted(f.fill_id for f in together.fills) == sorted(f.fill_id for f in parsed().fills)


def test_custom_pieces_that_do_not_overlap_add_up_to_the_whole():
    first = text(_on("2026-11-11"))
    rest = text(_on("2026-11-12", "2026-11-13"))
    together = adapter().parse(
        pl.combine([first, rest]).splitlines(), trader_id="t", raw_hash="0" * 64
    )
    assert sorted(f.fill_id for f in together.fills) == sorted(f.fill_id for f in parsed().fills)


# ---------- gate 5: its brokerage preset, with its source ----------


def test_its_brokerage_preset_is_angel_ones_published_plan_with_its_source():
    p = brokerage.preset("angelone")
    assert p.name == "Angel One" and "angelone.in" in p.source and p.read_on
    # Angel One's page, read 18 Dec 2026: F&O Rs 20 per executed order; equity the lower of
    # Rs 20 or 0.1%, minimum Rs 5
    assert brokerage.per_order("angelone", "OPT", Decimal("100000")) == Decimal("20")
    assert brokerage.per_order("angelone", "FUT", Decimal("100000")) == Decimal("20")
    assert brokerage.per_order("angelone", "EQ_INTRADAY", Decimal("7500")) == Decimal("7.5")
    assert brokerage.per_order("angelone", "EQ_DELIVERY", Decimal("1000")) == Decimal("5")


def test_off_production_the_file_is_read_and_in_production_it_waits():
    p = plan(text(), production=False)
    assert p.adapter_id == ADAPTER_ID and p.rows_parsed == 7
    with pytest.raises(filemap.UnverifiedFileMap):
        plan(text(), production=True)


def test_the_fixture_is_what_its_script_writes():
    assert Path("data/fixtures/angelone_trades_sample.xlsx").read_bytes() == fixture.build(), (
        "run: uv run python -m scripts.make_angelone_fixture"
    )
