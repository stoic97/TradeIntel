"""TICKET-1281: Zerodha Console's tradebook, CSV and XLSX, every segment, read into fills.

Gate 1 (the reader, through the adapter registry, CSV and XLSX, Equity, F&O, Currency,
Commodity), gate 4's pure half (several downloads make one record, no trade twice) and
gate 5 (Zerodha's brokerage preset, priced by the rate table as Dhan's trades are).

Every row in the fixture is made up (``scripts/make_zerodha_fixture.py``), in the public
layout gate 2's ruling (ticket comment 18495) settles: Zerodha's own pages, checked against
public open-source readers of the file. An equity download has 13 columns; a derivatives
download adds ``expiry_date``.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal as D
from pathlib import Path

import pytest

from scripts import make_zerodha_fixture as zfix
from services.production.charges import brokerage as B
from services.production.charges import compute as charges
from services.production.ctr.adapters import filemap
from services.production.ctr.intake import outcomes as oc
from services.production.ctr.intake import pipeline as pl
from services.shared.schemas import scope_v1 as s
from services.shared.schemas.ctr_v1 import Segment, Side

FORMAT_ID = "zerodha_tradebook_v1"
CSV = Path("data/fixtures/zerodha_tradebook_sample.csv")
XLSX = Path("data/fixtures/zerodha_tradebook_sample.xlsx")
IST_OFFSET = 5 * 3600 + 30 * 60


def reader() -> oc.Adapter:
    adapter = oc.adapter_for(FORMAT_ID)
    assert adapter is not None, "no Zerodha reader is registered"
    return adapter


def read(content: bytes):
    text = pl.text_of(content)
    assert oc.select_adapter(text) is reader(), "the file is not selected as Zerodha's"
    return reader().parse(text.splitlines(), trader_id="t", raw_hash="0" * 64)


def plan(content: bytes) -> pl.ImportPlan:
    return pl.plan_import(
        pl.text_of(content),
        context=pl.ImportContext(
            trader_id="t", source_account="a", code_version="test", charges=pl.ChargesInput()
        ),
    )


def same_trade(fill) -> tuple:
    """What a trade is, whichever file carried it (a workbook drops a price's trailing 0s)."""
    return (
        fill.ts,
        fill.exchange,
        fill.segment,
        fill.symbol,
        fill.expiry,
        fill.option_type,
        fill.strike,
        fill.side,
        fill.quantity,
        fill.price.normalize(),
        fill.trade_value.normalize(),
    )


# ---------- gate 1: the reader is registered and selected by its header ----------


def test_the_reader_is_registered_with_its_map_and_selected_by_its_header():
    adapter = reader()
    assert adapter.filemap_path.name == "zerodha_filemap.yaml"
    assert adapter.header == tuple(zfix.HEADER)
    assert adapter.also_headers == (tuple(zfix.HEADER[:-1]),)  # equity: no expiry_date
    assert oc.select_adapter(pl.text_of(CSV.read_bytes())) is adapter
    assert oc.check_format(pl.text_of(CSV.read_bytes())).adapter_id == FORMAT_ID


def test_a_near_miss_header_is_another_file_not_bad_rows():
    near = CSV.read_text(encoding="utf-8").replace("trade_type", "type", 1)
    assert oc.select_adapter(near) is None
    assert oc.check_format(near).outcome is s.ImportOutcome.REJECTED


def test_an_equity_download_without_expiry_date_is_selected_too():
    equity = zfix.build_csv(zfix.segment_rows("EQ", "2026"))
    assert equity.decode().splitlines()[0].endswith(",order_execution_time")
    got = read(equity)
    assert {f.symbol for f in got.fills} >= {"INFY", "TATASTEEL", "ITC"}


def test_the_map_names_consoles_tradebook_and_is_verified_by_the_gate_2_ruling():
    m = filemap.load(reader().filemap_path)
    assert m.broker == "Zerodha" and m.adapter_id == FORMAT_ID
    assert (m.wanted.broker_name, m.wanted.where_it_lives) == (
        "Tradebook",
        "Console, under Reports",
    )
    assert m.quantity_unit == "units"
    # Ruled 18 Dec 2026 (ticket comment 18495): the public layout counts as the owner's read.
    assert (m.verified, m.verified_on) == (True, "2026-12-18")
    filemap.require_verified(m)


def test_production_reads_a_zerodha_file():
    got = pl.plan_import(
        pl.text_of(CSV.read_bytes()),
        context=pl.ImportContext(trader_id="t", source_account="a", code_version="x"),
        production=True,
    )
    assert got.adapter_id == FORMAT_ID and len(got.trips) == 10


# ---------- gate 1: CSV and XLSX, each segment ----------


def test_the_csv_reads_every_trade_and_rejects_three_rows_with_reasons():
    got = read(CSV.read_bytes())
    assert (got.rows_in, len(got.fills), len(got.rejected)) == (24, 21, 3)
    assert got.format_id == FORMAT_ID and got.fees_available is False
    reasons = [r.reason for r in got.rejected]
    assert any("NOT A CONTRACT" in r for r in reasons)
    assert any("no time of day" in r for r in reasons)
    assert any("'short'" in r for r in reasons)
    assert {f.broker for f in got.fills} == {"zerodha"}


def test_the_workbook_reads_the_same_trades_as_the_csv():
    """Console's XLSX: a preamble with a client id, an empty column A, the header on row 15."""
    text = pl.text_of(XLSX.read_bytes())
    assert text.splitlines()[0] == ",".join(zfix.HEADER), "the preamble was not left behind"
    assert "XX0000" not in text and "Client ID" not in text
    from_csv, from_xlsx = read(CSV.read_bytes()), read(XLSX.read_bytes())
    assert [same_trade(f) for f in from_xlsx.fills] == [same_trade(f) for f in from_csv.fills]
    assert len(from_xlsx.rejected) == len(from_csv.rejected) == 3


def by_symbol(symbol: str):
    return [f for f in read(CSV.read_bytes()).fills if f.symbol == symbol]


def test_an_equity_trade_is_a_share_on_its_exchange_at_ist():
    buy, sell = by_symbol("RELIANCE")
    assert (buy.segment, buy.exchange, buy.expiry, buy.side) == (Segment.EQ, "NSE", None, Side.BUY)
    assert buy.ts == datetime.fromisoformat("2025-11-03T09:31:12+05:30")
    assert buy.ts.utcoffset().total_seconds() == IST_OFFSET
    assert (buy.quantity, buy.price, buy.trade_value) == (10, D("2500.00"), D("25000.0000"))
    assert sell.side is Side.SELL
    (tata,) = by_symbol("TATASTEEL")[:1]
    assert tata.exchange == "BSE"


def test_one_order_filled_as_two_trades_is_two_fills_at_their_own_prices():
    buys = [f for f in by_symbol("INFY") if f.side is Side.BUY]
    assert [(f.quantity, f.price) for f in buys] == [(2, D("1530.10")), (1, D("1530.25"))]


def test_an_fno_weekly_option_monthly_option_and_future_are_read_from_their_symbols():
    weekly = by_symbol("NIFTY")
    opt = [f for f in weekly if f.segment is Segment.OPT]
    fut = [f for f in weekly if f.segment is Segment.FUT]
    assert {(f.expiry, f.strike, f.option_type.value) for f in opt} == {
        (date(2026, 11, 17), D("24000"), "CE")
    }
    assert {f.expiry for f in fut} == {date(2025, 11, 25)}
    assert {f.quantity for f in opt} == {65}  # one NIFTY lot, in units
    (bank,) = {(f.expiry, f.strike, f.option_type.value) for f in by_symbol("BANKNIFTY")}
    assert bank == (date(2026, 11, 24), D("52000"), "PE")


def test_a_commodity_future_takes_its_expiry_day_from_expiry_date():
    crude = by_symbol("CRUDEOIL")
    assert {(f.exchange, f.segment, f.expiry, f.quantity) for f in crude} == {
        ("MCX", Segment.FUT, date(2026, 12, 17), 100)
    }
    assert {f.expiry for f in by_symbol("GOLDM")} == {date(2026, 12, 4)}


def test_a_currency_future_stays_on_the_currency_segment():
    usd = by_symbol("USDINR")
    assert {(f.exchange, f.segment, f.expiry, f.quantity) for f in usd} == {
        ("CDS", Segment.FUT, date(2026, 11, 26), 1000)
    }
    assert [f.price for f in usd] == [D("84.1025"), D("84.1500")]


def one_row(**changes: str) -> bytes:
    row = dict(zip(zfix.HEADER, zfix.ROWS[2], strict=True))  # the RELIANCE buy
    row.update(changes)
    return zfix.build_csv([tuple(row[h] for h in zfix.HEADER)])


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({"symbol": "CRUDEOIL26DECFUT", "isin": "", "exchange": "MCX", "segment": "COM"},
         "expiry_date is empty"),
        ({"symbol": "NIFTY26N1724000CE", "isin": "", "segment": "FO", "expiry_date": "2026-11-18"},
         "names expiry 2026-11-17"),
        ({"symbol": "NIFTY26NOVFUT", "isin": "", "segment": "FO", "expiry_date": "2026-12-29"},
         "not in the month"),
        ({"quantity": "2.5"}, "not whole"),
        ({"price": "0"}, "price must be positive"),
        ({"exchange": "NYSE"}, "unknown exchange"),
        ({"order_execution_time": "03/11/2025 09:31"}, "unreadable order_execution_time"),
    ],
)  # fmt: skip
def test_a_row_that_cannot_be_read_is_rejected_with_its_reason(changes, reason):
    got = read(one_row(**changes))
    assert not got.fills
    assert reason in got.rejected[0].reason


def test_an_nse_monthly_without_expiry_date_uses_the_exchanges_weekday_rule():
    got = read(
        one_row(symbol="NIFTY26NOVFUT", isin="", segment="FO", trade_date="2026-11-10",
                order_execution_time="2026-11-10T10:00:00")
    )  # fmt: skip
    assert [f.expiry for f in got.fills] == [date(2026, 11, 24)]  # the last Tuesday


def test_a_workbook_day_number_is_read_as_the_same_day_and_time():
    # 46143 days after Excel's day 0 (30 Dec 1899) is 2026-05-01; .5 of a day is noon.
    got = read(one_row(order_execution_time="46143.5", trade_date="46143"))
    assert [f.ts for f in got.fills] == [datetime.fromisoformat("2026-05-01T12:00:00+05:30")]


# ---------- gate 4: several downloads make one record, no trade twice ----------

EQ_2025 = zfix.build_csv(zfix.segment_rows("EQ", "2025"))
EQ_2026 = zfix.build_csv(zfix.segment_rows("EQ", "2026"))
FO_2025 = zfix.build_csv(zfix.segment_rows("FO", "2025"))
FO_2026 = zfix.build_xlsx(zfix.segment_rows("FO", "2026"), "Tradebook for F&O")
COM_2026 = zfix.build_xlsx(zfix.segment_rows("COM", "2026"), "Tradebook for Commodity")
CDS_2026 = zfix.build_csv(zfix.segment_rows("CDS", "2026"))
DOWNLOADS = [EQ_2025, FO_2025, EQ_2026, FO_2026, COM_2026, CDS_2026]


def texts(*contents: bytes) -> list[str]:
    return [pl.text_of(c) for c in contents]


def test_downloads_of_other_years_and_segments_are_all_kept():
    record = texts(*DOWNLOADS[:-1])
    assert pl.files_kept(record, pl.text_of(CDS_2026)) == [0, 1, 2, 3, 4]
    # A newer download of a year already in the record is still another year's file here.
    assert pl.files_kept(texts(EQ_2025), pl.text_of(EQ_2026)) == [0]


def test_a_redownload_that_covers_a_file_replaces_it():
    record = texts(EQ_2025, EQ_2026)
    both_years = zfix.build_csv(zfix.segment_rows("EQ", "2025") + zfix.segment_rows("EQ", "2026"))
    assert pl.files_kept(record, pl.text_of(both_years)) == []
    assert pl.files_kept(record, pl.text_of(EQ_2026)) == [0]


def test_another_brokers_file_still_replaces_the_record():
    dhan = Path("data/fixtures/dhan_tradebook_sample.csv").read_text(encoding="utf-8")
    assert pl.files_kept([dhan], pl.text_of(EQ_2025)) == []
    assert pl.files_kept(texts(EQ_2025), dhan) == []


def test_the_downloads_together_read_as_the_one_file_does():
    combined = pl.combine(texts(*DOWNLOADS))
    whole = plan(CSV.read_bytes())
    together = pl.plan_import(
        combined,
        context=pl.ImportContext(trader_id="t", source_account="a", code_version="test"),
    )
    key = lambda t: (t.symbol, t.entry_ts, t.quantity, t.gross_pnl)  # noqa: E731
    assert sorted(map(key, together.trips)) == sorted(map(key, whole.trips))
    assert len(together.trips) == 10


def test_an_overlapping_download_counts_each_trade_once():
    """A trade in two files is excluded the second time, by its trade id, unasked."""
    overlap = zfix.build_csv(zfix.segment_rows("EQ", "2026")[:3])  # INFY's three trades
    combined = pl.combine(texts(EQ_2026, overlap))
    got = pl.plan_import(
        combined,
        context=pl.ImportContext(trader_id="t", source_account="a", code_version="test"),
    )
    # Changed by hand for TICKET-1276, which merges this reader with the upload tab's ticket:
    # since then ``pipeline.combine`` gives a line an earlier file already gave only once, so an
    # overlap of identical rows never reaches the duplicate check. Each trade still counts once.
    excluded = [r for r in got.rows if r.status == "EXCLUDED"]
    assert excluded == []
    alone = pl.plan_import(
        pl.text_of(EQ_2026),
        context=pl.ImportContext(trader_id="t", source_account="a", code_version="test"),
    )
    assert [t.gross_pnl for t in got.trips] == [t.gross_pnl for t in alone.trips]
    assert len(got.rows) == len(alone.rows)


def test_the_same_trade_from_a_csv_and_a_workbook_is_one_trade():
    rows = zfix.segment_rows("COM", "2026")
    combined = pl.combine(texts(zfix.build_csv(rows), zfix.build_xlsx(rows)))
    got = pl.plan_import(
        combined,
        context=pl.ImportContext(trader_id="t", source_account="a", code_version="test"),
    )
    # Changed by hand for TICKET-1276: ``combine`` gives the workbook's identical lines once
    # (see above), so nothing is left for the duplicate check and each trade is read once.
    assert len(got.rows) == len(rows)
    assert len(got.trips) == 2


# ---------- gate 5: Zerodha's brokerage, priced like Dhan's ----------


def test_zerodhas_published_plan_is_a_preset_with_its_source():
    p = B.preset("zerodha")
    assert p.name == "Zerodha" and "zerodha.com/charges" in p.source and p.read_on
    # zerodha.com/charges, read 18 Dec 2026: delivery free; intraday and futures 0.03% or
    # Rs 20 per executed order, whichever is lower; options Rs 20 flat.
    assert B.per_order("zerodha", "EQ_DELIVERY", D("25000")) == D("0")
    assert B.per_order("zerodha", "EQ_INTRADAY", D("25000")) == D("7.5")  # 0.0003 x 25000
    assert B.per_order("zerodha", "EQ_INTRADAY", D("100000")) == D("20")  # 30 capped at 20
    assert B.per_order("zerodha", "FUT", D("580000")) == D("20")  # 174 capped at 20
    assert B.per_order("zerodha", "OPT", D("6630")) == D("20")


@pytest.mark.parametrize(
    ("exchange", "segment", "qty", "entry", "exit_", "same_day"),
    [
        ("NSE", "EQ", 10, D("2500"), D("2521.05"), True),
        ("NSE", "EQ", 3, D("1530.15"), D("1600"), False),
        ("NSE", "OPT", 65, D("102"), D("109.60"), False),
        ("NSE", "FUT", 75, D("25900"), D("25980.50"), False),
        ("MCX", "FUT", 100, D("5800"), D("5835"), False),
    ],
)
def test_the_rate_table_prices_a_zerodha_trade_as_it_prices_the_same_dhan_trade(
    exchange, segment, qty, entry, exit_, same_day
):
    """The plans are the same on the page, so every component must be the same."""
    opened = datetime.fromisoformat("2026-11-16T10:00:00+05:30")
    closed = opened if same_day else datetime.fromisoformat("2026-11-17T11:00:00+05:30")
    trip = dict(
        exchange=exchange, segment=segment, direction="LONG", entry_ts=opened, exit_ts=closed,
        quantity=qty, entry_price=entry, exit_price=exit_,
    )  # fmt: skip
    zerodha = charges.trip_charges(broker="zerodha", **trip)
    dhan = charges.trip_charges(broker="dhan", **trip)
    assert zerodha.covered and dhan.covered
    assert zerodha.by_component == dhan.by_component


def test_an_import_of_the_fixture_is_priced_from_zerodhas_plan():
    got = plan(CSV.read_bytes())
    assert got.fees_source == "calculated"
    import json

    provenance = json.loads(got.charges_provenance)
    assert provenance["brokerage"] == {"zerodha": {"plan": "Zerodha", "read_on": "2026-12-18"}}
    priced = dict(zip((t.symbol for t in got.trips), got.trip_fees_source, strict=False))
    # NSE shares, NSE and MCX derivatives are in the rate table; a BSE share and a
    # currency future are not, for any broker, and are counted as not priced.
    assert priced["RELIANCE"] == priced["CRUDEOIL"] == priced["BANKNIFTY"] == "calculated"
    assert priced["TATASTEEL"] == priced["USDINR"] == "not_priced"
    # RELIANCE, bought and sold on one day, 10 at 2500 then 2521.05: intraday brokerage is
    # 0.03% of each order, both under Rs 20: 7.50 + 7.563150 = 15.063150.
    (reliance,) = [
        parts for t, parts in zip(got.trips, got.trip_fees_components, strict=True)
        if t.symbol == "RELIANCE"
    ]  # fmt: skip
    assert dict(reliance)["BROKERAGE"] == D("15.063150")


# ---------- an older F&O download's own forms (made-up rows, in that exact shape) ----------
# The owner read a real Console F&O download (18 Dec 2026) against this reader. Its rows name
# the exchange NSE with segment FO (not NFO), write quantity and price to six decimals, leave
# isin and series empty, and carry both the weekly symbol (year, month digit, day) and the
# monthly one (year, three-letter month). Every row of it was read, and each decoded expiry
# equalled its expiry_date column. The rows below are made up in that shape.

OLDER_FO = (
    "symbol,isin,trade_date,exchange,segment,series,trade_type,auction,quantity,price,"
    "trade_id,order_id,order_execution_time,expiry_date\n"
    "NIFTY1961312400CE,,2019-06-11,NSE,FO,,buy,false,75.000000,30.000000,"
    "101,9001,2019-06-11T10:05:00,2019-06-13\n"
    "NIFTY1961312400CE,,2019-06-11,NSE,FO,,sell,false,75.000000,40.500000,"
    "102,9002,2019-06-11T11:15:00,2019-06-13\n"
    "NIFTY19JUN11500PE,,2019-06-18,NSE,FO,,buy,false,75.000000,90.000000,"
    "103,9003,2019-06-18T09:45:00,2019-06-27\n"
    "NIFTY19JUN11500PE,,2019-06-18,NSE,FO,,sell,false,75.000000,80.250000,"
    "104,9004,2019-06-18T10:30:00,2019-06-27\n"
)


def test_an_older_fo_download_with_nse_and_six_decimals_is_read_whole():
    got = read(OLDER_FO.encode())
    assert got.rows_in == 4 and not got.rejected
    fills = got.fills
    assert [f.segment for f in fills] == [Segment.OPT] * 4
    assert {f.exchange for f in fills} == {"NSE"}
    assert [f.quantity for f in fills] == [D(75)] * 4
    assert [f.expiry for f in fills] == [date(2019, 6, 13)] * 2 + [date(2019, 6, 27)] * 2
    assert [f.strike for f in fills] == [D(12400)] * 2 + [D(11500)] * 2
    assert [f.side for f in fills] == [Side.BUY, Side.SELL, Side.BUY, Side.SELL]
    assert fills[0].ts == datetime.fromisoformat("2019-06-11T10:05:00+05:30")
