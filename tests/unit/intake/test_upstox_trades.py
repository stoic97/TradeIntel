"""TICKET-1282, Upstox: the trade report (Reports -> Trade, Download XLSX), read into fills.

The layout is taken from the public domain, as the founder ruled for gate line 2 (Jira comment
18496): Upstox's help centre, checked against public open-source readers of the same file.
Every figure here is made up.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from scripts import make_upstox_fixture as fixture
from services.production.charges import brokerage
from services.production.ctr.adapters import filemap, table
from services.production.ctr.intake import outcomes as oc
from services.production.ctr.intake import pipeline as pl
from services.shared.schemas import scope_v1 as s
from services.shared.schemas.ctr_v1 import OptionType, Segment, Side

IST = ZoneInfo("Asia/Kolkata")
ADAPTER_ID = "upstox_trades_v1"
HEADER = ",".join(str(h) for h in fixture.HEADER)


def adapter() -> oc.Adapter:
    found = oc.adapter_for(ADAPTER_ID)
    assert found is not None, "no Upstox adapter in the registry"
    return found


def text(chosen: list[tuple] | None = None) -> str:
    return pl.text_of(fixture.build(chosen))


def parsed(chosen: list[tuple] | None = None):
    return adapter().parse(text(chosen).splitlines(), trader_id="t", raw_hash="0" * 64)


def plan(body: str, *, production: bool = False) -> pl.ImportPlan:
    return pl.plan_import(
        body,
        production=production,
        context=pl.ImportContext(trader_id="t", source_account="A", code_version="test"),
    )


# ---------- gate 1: its own reader and file map, chosen by its header ----------


def test_the_upstox_header_selects_the_upstox_reader():
    chosen = oc.select_adapter(text())
    assert chosen is not None and chosen.adapter_id == ADAPTER_ID


def test_the_workbook_is_read_from_its_header_and_the_preamble_is_left_behind():
    body = text()
    assert body.splitlines()[0] == HEADER
    for preamble in ("Sample Trader", "XXXXX0000X", "Report Time Period"):
        assert preamble not in body


def test_its_map_names_reports_trade_and_download_xlsx_and_waits_for_a_real_export():
    m = adapter().file_map()
    assert m.broker == "Upstox"
    assert m.wanted.where_it_lives == "Reports, then Trade"
    assert "XLSX" in m.wanted.broker_name
    assert m.quantity_unit == "units"
    # Not verified until a real export is read against it (founder's ruling, 18 Dec 2026,
    # after review): production refuses it, and the door and the upload page don't list it.
    assert m.verified is False and m.verified_on is None
    pdf = [e for e in m.exports if "PDF" in e.broker_name]
    assert pdf and not pdf[0].is_the_one_we_need


def test_off_production_the_file_is_read_and_in_production_it_waits():
    p = plan(text(), production=False)
    assert p.adapter_id == ADAPTER_ID and p.rows_parsed == 10
    with pytest.raises(filemap.UnverifiedFileMap):
        plan(text(), production=True)


# ---------- gate 1: the PDF is refused with a line saying to choose XLSX ----------


def test_a_pdf_is_refused_with_a_line_saying_to_choose_xlsx():
    p = plan(pl.text_of(b"%PDF-1.7\n%\xe2\xe3\xcf\xd3\n1 0 obj\n<< /Type /Catalog >>\nendobj\n"))
    assert p.outcome is s.ImportOutcome.REJECTED
    assert p.rejection_text is not None
    assert "PDF" in p.rejection_text and "XLSX" in p.rejection_text


def test_the_pdf_line_never_shows_the_files_own_bytes():
    p = plan(pl.text_of(b"%PDF-1.4\n/Author (Sample Trader)\n"))
    assert p.rejection_text is not None
    assert "Sample Trader" not in p.rejection_text and "%PDF" not in p.rejection_text


# ---------- what a row becomes ----------


def test_every_row_is_a_fill_or_a_rejection_and_the_note_under_the_table_is_set_aside():
    """Review of #419, change 2: the note is counted and set aside as not a trade."""
    assert "made-up note" in text()
    got = parsed()
    assert got.rows_in == 14
    assert (len(got.fills), len(got.rejected)) == (10, 4)
    (aside,) = [r for r in got.rejected if r.reason == table.NOT_A_TRADE]
    assert "made-up note" in aside.raw


def test_an_option_row_is_its_contract_on_nse():
    first = parsed().fills[0]
    assert (first.exchange, first.segment, first.symbol) == ("NSE", Segment.OPT, "NIFTY")
    assert (first.expiry, first.strike, first.option_type) == (
        date(2026, 11, 17),
        Decimal("24000"),
        OptionType.CE,
    )
    assert first.side is Side.BUY and first.quantity == 65
    assert first.ts == datetime(2026, 11, 11, 9, 20, 15, tzinfo=IST)
    assert first.trade_value == Decimal("7832.5") and first.price == Decimal("120.5")


def test_bse_code_bsx_is_sensex_on_bse():
    sensex = [f for f in parsed().fills if f.exchange == "BSE"]
    assert {f.symbol for f in sensex} == {"SENSEX"}
    assert {f.expiry for f in sensex} == {date(2026, 11, 19)}


def test_a_share_row_is_its_scrip_code_and_an_excel_serial_date_reads_as_its_day():
    shares = [f for f in parsed().fills if f.segment is Segment.EQ]
    assert {f.symbol for f in shares} == {"RELIANCE"}
    assert {f.ts.date() for f in shares} == {date(2026, 11, 13)}


@pytest.mark.parametrize(
    ("words", "trade_num"),
    [
        ("instrument cannot be identified", "3004"),  # a future: no real row seen yet
        ("does not match", "3005"),  # amount is not quantity x price
        ("exchange", "3006"),  # MCX: not a label this reader knows
    ],
)
def test_a_row_that_cannot_be_read_is_rejected_with_its_reason(words, trade_num):
    (refused,) = [r for r in parsed().rejected if f",{trade_num}," in r.raw]
    assert words in refused.reason


def test_the_report_has_no_charges_so_every_figure_is_gross():
    assert parsed().fees_available is False


# ---------- gate 5: its brokerage preset, with its source ----------


def test_its_brokerage_preset_is_upstoxs_published_plan_with_its_source():
    p = brokerage.preset("upstox")
    assert p.name == "Upstox" and "upstox.com" in p.source and p.read_on
    # Upstox's published plan, read 18 Dec 2026: options Rs 20 flat; futures Rs 20 or 0.05%;
    # intraday Rs 20 or 0.1%; delivery Rs 20, each the lower, per executed order
    assert brokerage.per_order("upstox", "OPT", Decimal("100000")) == Decimal("20")
    assert brokerage.per_order("upstox", "FUT", Decimal("20000")) == Decimal("10")
    assert brokerage.per_order("upstox", "EQ_INTRADAY", Decimal("15000")) == Decimal("15")
    assert brokerage.per_order("upstox", "EQ_DELIVERY", Decimal("15000")) == Decimal("20")


def test_the_whole_file_makes_a_record_off_production():
    p = plan(text())
    # no charges column and none worked out here, so the record says its fees are missing
    assert p.outcome is s.ImportOutcome.ACCEPTED_PARTIAL_FIELDS and "fees" in p.missing_fields
    assert p.adapter_id == ADAPTER_ID and p.rows_parsed == 10


def test_the_fixture_is_what_its_script_writes():
    assert Path("data/fixtures/upstox_trades_sample.xlsx").read_bytes() == fixture.build(), (
        "run: uv run python -m scripts.make_upstox_fixture"
    )


# ---------- gate 4: files of several periods make one record, no trade twice ----------


def _on(*days: str) -> list[tuple]:
    def day(r: tuple) -> str:
        return "13-11-2026" if isinstance(r[0], fixture.Num) else r[0]

    return [r for r in fixture.ROWS if day(r) in days]


def test_two_overlapping_periods_dropped_together_make_one_record_with_no_trade_twice():
    early = text(_on("11-11-2026", "12-11-2026"))
    late = text(_on("12-11-2026", "13-11-2026"))  # 12 Nov is in both
    assert pl.files_kept([early], late) == [0], "an earlier period is kept beside a later one"
    together = adapter().parse(
        pl.combine([early, late]).splitlines(), trader_id="t", raw_hash="0" * 64
    )
    whole = parsed()
    assert sorted(f.fill_id for f in together.fills) == sorted(f.fill_id for f in whole.fills)
    assert together.rows_in == whole.rows_in


def test_the_same_period_downloaded_again_adds_nothing():
    once = text()
    again = adapter().parse(pl.combine([once, once]).splitlines(), trader_id="t", raw_hash="0" * 64)
    assert again.rows_in == parsed().rows_in


# ---------- gate 1 through the route: the trader reads the PDF line on his review ----------


def test_an_uploaded_pdf_shows_the_line_and_nothing_of_the_file():
    from tests.helpers.read_again import words
    from tests.helpers.upload import upload, upload_client, upload_engine

    client = upload_client(upload_engine())
    pdf = b"%PDF-1.7\n/Author (Sample Trader)\n1 0 obj << /Type /Catalog >> endobj\n"
    response = upload(client, content=pdf, name="trade_report.pdf")
    assert response.status_code in (302, 303)
    review = words(client.get(response.headers["location"]).text)
    assert oc.PDF_REFUSAL in review
    assert "Sample Trader" not in review and "%PDF" not in review
