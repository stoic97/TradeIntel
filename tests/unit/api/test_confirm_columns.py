"""TICKET-1288: a file from a broker with no checked reader is read from the columns he confirms.

Gate (rikk's founder ruling on 1283, 18 Dec 2026, comment 18529):
1. Scope finds the symbol, buy/sell, quantity, price and date (and time) columns and shows its
   pick for each; the trader confirms or changes each by tapping a column header. Nothing is
   typed, and nothing is read until every column is confirmed.
2. The record and every page built from it carry "Read from the columns you confirmed, not a
   checked {broker} reader." Charges are not guessed: the pages say before charges.
3. The same intake as a checked reader: several files at once, no trade counted twice; made-up
   files in two different column layouts.
4. When a checked reader lands for that broker, the file is read again by it and the line goes.
5. Sahi stays upload-closed: "Sahi gives a profit-and-loss statement, not a list of your trades,
   so Scope can't read it yet."
Do not: guess charges; read a P&L statement or a ledger as trades; accept typed column names.

Founder's rulings on Vishal's review (rikk, 19 Dec 2026): one more confirmation, "Is the quantity
in lots or in units?", two taps, Scope's pick shown where it can tell; nothing is read until it is
answered; with lots, each quantity is multiplied by its contract's lot size from the profiles and
a contract with no known lot size is refused. The page says "Times are read as India time
(IST)." A symbol is a share only if it looks like an exchange symbol and is not a summary word;
with an exchange column confirmed, a BSE share is read on BSE.

The two sentences above are the ruling's own words, typed from comment 18529, not read from the
code. Every file here is made up, and every expected figure is worked by hand in its comment.
"""

from __future__ import annotations

import json
import re
import textwrap
from decimal import Decimal
from html import unescape

import pytest
from sqlalchemy import select

from services.production.ctr.adapters import columns as generic
from services.production.ctr.adapters import filemap, symbols
from services.production.ctr.adapters.table import RowRejected
from services.production.ctr.intake import outcomes as oc
from services.production.db import models as m
from services.production.db.session import make_session
from tests.helpers import worlds
from tests.helpers.form_token import token_for

# The ruling's words (comment 18529), typed here.
LINE = "Read from the columns you confirmed, not a checked {broker} reader."
SAHI = (
    "Sahi gives a profit-and-loss statement, not a list of your trades, so Scope can't read it yet."
)

# Layout A: one column holds the date and the time, buy and sell are B and S, a title line above
# the header and a column Scope has no use for. Two round trips:
#   RELIANCE: bought 10 at 1,300.00, sold 10 at 1,310.50 -> (1,310.50 - 1,300.00) x 10 = 105.00
#   TCS:      bought 5 at 3,400.00, sold 5 at 3,390.00   -> (3,390.00 - 3,400.00) x 5  = -50.00
A_HEADER = ("Contract", "B/S", "Traded Qty", "Trade Price", "Trade Date Time", "Remarks")
LAYOUT_A = textwrap.dedent(
    """\
    Made-up trade report,,,,,
    Contract,B/S,Traded Qty,Trade Price,Trade Date Time,Remarks
    RELIANCE,B,10,1300.00,17-11-2026 09:20:05,made up
    RELIANCE,S,10,1310.50,17-11-2026 10:05:40,made up
    TCS-EQ,B,5,3400.00,18-11-2026 11:00:00,made up
    TCS-EQ,S,5,3390.00,18-11-2026 14:30:00,made up
    """
).encode()

# Layout B: the date and the time in two columns, in another order, Buy and Sell as words.
#   B1: INFY bought 20 at 1,500.00, sold 20 at 1,512.25 -> (1,512.25 - 1,500.00) x 20 = 245.00
#   B2: INFY's sell again (the files overlap), then WIPRO bought 100 at 250.00 and sold 100 at
#       252.00 -> (252.00 - 250.00) x 100 = 200.00
# Read together the record holds INFY once (245.00, not 490.00) and WIPRO (200.00).
B_HEADER = (
    "Order Date",
    "Order Time",
    "Action",
    "Symbol Name",
    "Quantity",
    "Avg Price",
    "Exchange Order Id",
)
B1 = textwrap.dedent(
    """\
    Order Date,Order Time,Action,Symbol Name,Quantity,Avg Price,Exchange Order Id
    2026-11-17,09:20:05,Buy,INFY,20,1500.00,AB
    2026-11-17,15:10:00,Sell,INFY,20,1512.25,AC
    """
).encode()
B2 = textwrap.dedent(
    """\
    Order Date,Order Time,Action,Symbol Name,Quantity,Avg Price,Exchange Order Id
    2026-11-17,15:10:00,Sell,INFY,20,1512.25,AC
    2026-11-18,09:30:00,Buy,WIPRO,100,250.00,AD
    2026-11-18,10:00:00,Sell,WIPRO,100,252.00,AE
    """
).encode()

# B3, a later download in layout B: TATASTEEL bought 50 at 140.00 on the 19th, sold 50 at
# 141.40 -> (141.40 - 140.00) x 50 = 70.00. Its day is none of B1's, so B1 stays in the record.
B3 = textwrap.dedent(
    """\
    Order Date,Order Time,Action,Symbol Name,Quantity,Avg Price,Exchange Order Id
    2026-11-19,09:45:00,Buy,TATASTEEL,50,140.00,AF
    2026-11-19,11:15:00,Sell,TATASTEEL,50,141.40,AG
    """
).encode()

PNL = b"Symbol,Quantity,Buy Value,Sell Value,Realised P&L\nRELIANCE,10,13000,13105,105\n"
LEDGER = b"Posting Date,Narration,Debit,Credit,Balance\n17-11-2026,Funds added,0,50000,50000\n"


def said(html: str) -> str:
    html = re.sub(r"<(script|style)\b.*?</\1>", " ", html, flags=re.DOTALL)
    return " ".join(unescape(re.sub(r"<[^>]+>", " ", html)).split())


def main_of(html: str) -> str:
    return html.split("<main", 1)[1].split("</main>", 1)[0]


@pytest.fixture()
def fresh(engine):
    """rikk, signed up and consented with nothing uploaded; "other" is signed up beside him."""
    return worlds.client_of(worlds.TWO_TRADERS, engine)


def drop(client, *files: tuple[str, bytes], broker: str = "kotak", name: str | None = None):
    data = {"csrf_token": token_for(client), "broker": broker}
    if name:
        data["name"] = name
    return client.post(
        "/upload",
        data=data,
        files=[("file", (n, content, "text/csv")) for n, content in files],
        follow_redirects=False,
    )


def map_id_of(response) -> int:
    assert response.status_code == 303, said(response.text)
    found = re.fullmatch(r"/upload/columns/(\d+)", response.headers["location"])
    assert found, response.headers["location"]
    return int(found.group(1))


def tap(client, map_id: int, field: str, column: str | int, header=A_HEADER):
    answers = ("in_date", "none", "lots", "units")
    at = column if isinstance(column, int) or column in answers else header.index(column)
    return client.post(
        f"/upload/columns/{map_id}",
        data={"csrf_token": token_for(client), "field": field, "column": str(at)},
        follow_redirects=False,
    )


def read(client, map_id: int):
    return client.post(
        f"/upload/columns/{map_id}/read",
        data={"csrf_token": token_for(client)},
        follow_redirects=False,
    )


A_PICKS = {
    "symbol": "Contract",
    "side": "B/S",
    "quantity": "Traded Qty",
    "price": "Trade Price",
    "date": "Trade Date Time",
    "time": "in_date",
    "exchange": "none",
    "unit": "units",
}
B_PICKS = {
    "symbol": "Symbol Name",
    "side": "Action",
    "quantity": "Quantity",
    "price": "Avg Price",
    "date": "Order Date",
    "time": "Order Time",
    "exchange": "none",
    "unit": "units",
}


def confirm_all(client, map_id: int, picks: dict, header) -> None:
    for field, column in picks.items():
        assert tap(client, map_id, field, column, header).status_code == 303


def imports(engine) -> list[m.Import]:
    with make_session(engine) as sess:
        return list(sess.scalars(select(m.Import).order_by(m.Import.id)))


def trips(engine, imp: m.Import) -> list[tuple[str, Decimal]]:
    with make_session(engine) as sess:
        rows = sess.scalars(select(m.Trip).where(m.Trip.import_id == imp.id)).all()
        return sorted((t.symbol, t.gross) for t in rows)


def a_record(fresh, engine) -> m.Import:
    map_id = map_id_of(drop(fresh, ("trades.csv", LAYOUT_A)))
    confirm_all(fresh, map_id, A_PICKS, A_HEADER)
    assert read(fresh, map_id).status_code in (200, 303)
    return imports(engine)[-1]


# ---------- gate 1: Scope picks, he taps, nothing is read until every column is confirmed ----------


@pytest.mark.parametrize(("key", "name"), [("kotak", None), ("other", "Hill Securities")])
def test_a_broker_with_no_checked_reader_has_a_drop_zone(fresh, key, name):
    query = f"broker={key}" + (f"&name={name}" if name else "")
    html = main_of(fresh.get(f"/upload?{query}").text)
    assert 'class="upload__input"' in html
    shown = name or "Kotak Securities"
    assert f"Scope has no checked reader for {shown}'s file yet." in said(html)
    assert f"Scope can't read {shown}'s file yet" not in said(html)


def test_a_file_waits_for_its_columns_and_nothing_is_read(fresh, engine):
    map_id = map_id_of(drop(fresh, ("trades.csv", LAYOUT_A)))
    assert imports(engine) == []
    with make_session(engine) as sess:
        row = sess.get(m.ColumnMap, map_id)
        assert json.loads(row.columns) == {}
        assert row.broker_name == "Kotak Securities"
        assert len(json.loads(row.pending)["files"]) == 1


def test_scope_shows_its_pick_for_each_column_and_every_header_is_a_tap(fresh):
    map_id = map_id_of(drop(fresh, ("trades.csv", LAYOUT_A)))
    html = main_of(fresh.get(f"/upload/columns/{map_id}").text)
    text = said(html)
    for label, column in [
        ("Symbol", "Contract"),
        ("Buy or sell", "B/S"),
        ("Quantity", "Traded Qty"),
        ("Price", "Trade Price"),
        ("Date", "Trade Date Time"),
        ("Time", "In the date column"),
        ("Exchange", "No exchange column"),
    ]:
        assert f"{label} {column} Scope's pick" in text
    assert "Quantity in No pick Tap one" in text
    assert text.count("Times are read as India time (IST).") == 1
    headers = re.findall(r'<button class="columns-pick__header[^"]*"[^>]*value="(\d+)"', html)
    assert headers == [str(i) for i in range(len(A_HEADER))]
    assert "Which column is the symbol?" in text
    # Nothing to type: no text field anywhere on the page, and no reading yet.
    assert not re.search(r'<input(?![^>]*type="hidden")[^>]*>', html)
    assert "<textarea" not in html
    assert "Read my file" not in text


def test_nothing_is_read_until_every_column_is_confirmed(fresh, engine):
    map_id = map_id_of(drop(fresh, ("trades.csv", LAYOUT_A)))
    assert read(fresh, map_id).status_code == 400
    for field in ("symbol", "side", "quantity", "price", "date"):
        tap(fresh, map_id, field, A_PICKS[field])
    refused = read(fresh, map_id)
    assert refused.status_code == 400
    assert "Confirm every column first. Nothing was read." in said(refused.text)
    assert imports(engine) == []
    tap(fresh, map_id, "time", "in_date")
    tap(fresh, map_id, "exchange", "none")
    # Every column confirmed, but not whether the quantity is in lots or units: still nothing.
    page = said(main_of(fresh.get(f"/upload/columns/{map_id}").text))
    assert "Is the quantity in lots or in units?" in page
    assert "Read my file" not in page
    assert read(fresh, map_id).status_code == 400
    assert imports(engine) == []
    tap(fresh, map_id, "unit", "units")
    assert "Read my file" in said(main_of(fresh.get(f"/upload/columns/{map_id}").text))


def test_a_typed_column_name_is_refused(fresh, engine):
    map_id = map_id_of(drop(fresh, ("trades.csv", LAYOUT_A)))
    typed = fresh.post(
        f"/upload/columns/{map_id}",
        data={"csrf_token": token_for(fresh), "field": "symbol", "column": "Contract"},
        follow_redirects=False,
    )
    assert typed.status_code == 400
    with make_session(engine) as sess:
        assert json.loads(sess.get(m.ColumnMap, map_id).columns) == {}


def test_he_changes_a_pick_by_tapping_another_header(fresh, engine):
    map_id = map_id_of(drop(fresh, ("trades.csv", LAYOUT_A)))
    tap(fresh, map_id, "symbol", "Remarks")
    text = said(main_of(fresh.get(f"/upload/columns/{map_id}").text))
    assert "Symbol Remarks You confirmed" in text
    tap(fresh, map_id, "symbol", "Contract")
    text = said(main_of(fresh.get(f"/upload/columns/{map_id}?field=symbol").text))
    assert "Symbol Contract You confirmed" in text
    taken = tap(fresh, map_id, "price", "Contract")
    assert taken.status_code == 400
    assert "That column is already the symbol." in said(taken.text)


def test_another_traders_columns_are_not_his_to_see(fresh, engine):
    map_id = map_id_of(drop(fresh, ("trades.csv", LAYOUT_A)))
    other = worlds.log_in(fresh.app, "other")
    assert other.get(f"/upload/columns/{map_id}").status_code == 404
    assert tap(other, map_id, "symbol", "Contract").status_code == 404
    assert read(other, map_id).status_code == 404


def test_the_same_file_again_goes_back_to_its_columns(fresh):
    map_id = map_id_of(drop(fresh, ("trades.csv", LAYOUT_A)))
    assert map_id_of(drop(fresh, ("trades.csv", LAYOUT_A))) == map_id


# ---------- gate 3: the same intake, two layouts, several files, nothing twice ----------


def test_layout_a_is_read_through_the_one_generic_reader(fresh, engine, monkeypatch):
    calls = []
    real = generic.parse

    def spy(rm, source, **kw):
        calls.append(rm.adapter_id)
        return real(rm, source, **kw)

    monkeypatch.setattr(generic, "parse", spy)
    imp = a_record(fresh, engine)
    assert imp.adapter_id.startswith("confirmed_columns_v1:kotak:")
    assert imp.adapter_id in calls, "read by columns.parse, the one generic reader"
    # Hand-worked above: RELIANCE 105.00, TCS -50.00.
    assert trips(engine, imp) == [("RELIANCE", Decimal("105.00")), ("TCS", Decimal("-50.00"))]


def test_layout_b_two_files_at_once_count_no_trade_twice(fresh, engine):
    map_id = map_id_of(drop(fresh, ("b1.csv", B1), ("b2.csv", B2), broker="other",
                            name="Hill Securities"))  # fmt: skip
    confirm_all(fresh, map_id, B_PICKS, B_HEADER)
    read(fresh, map_id)
    imp = imports(engine)[-1]
    # Hand-worked above: INFY 245.00 once, WIPRO 200.00.
    assert trips(engine, imp) == [("INFY", Decimal("245.00")), ("WIPRO", Decimal("200.00"))]
    with make_session(engine) as sess:
        assert len(json.loads(imp.reads_files)) == 2
        assert sess.get(m.ColumnMap, map_id).pending is None


def test_a_later_file_in_the_same_layout_joins_the_record(fresh, engine):
    first = map_id_of(drop(fresh, ("b1.csv", B1), broker="other", name="Hill Securities"))
    confirm_all(fresh, first, B_PICKS, B_HEADER)
    read(fresh, first)
    again = map_id_of(drop(fresh, ("b3.csv", B3), broker="other", name="Hill Securities"))
    assert again == first, "the layout he confirmed keeps what he confirmed"
    assert "Read my file" in said(main_of(fresh.get(f"/upload/columns/{again}").text))
    read(fresh, again)
    # Hand-worked above: INFY 245.00 from B1, TATASTEEL 70.00 from B3.
    assert trips(engine, imports(engine)[-1]) == [
        ("INFY", Decimal("245.00")),
        ("TATASTEEL", Decimal("70.00")),
    ]


def test_files_in_two_layouts_dropped_together_are_refused(fresh, engine):
    refused = drop(fresh, ("a.csv", LAYOUT_A), ("b.csv", B1))
    assert refused.status_code == 400
    assert "These files have different columns." in said(refused.text)
    with make_session(engine) as sess:
        assert sess.scalars(select(m.ColumnMap)).first() is None


def test_a_row_in_words_it_does_not_know_is_refused_with_its_reason(fresh, engine):
    odd = LAYOUT_A.replace(b"TCS-EQ,S,5", b"TCS-EQ,X,5")
    map_id = map_id_of(drop(fresh, ("odd.csv", odd)))
    confirm_all(fresh, map_id, A_PICKS, A_HEADER)
    read(fresh, map_id)
    imp = imports(engine)[-1]
    with make_session(engine) as sess:
        reasons = sess.scalars(
            select(m.ImportRow.reason).where(
                m.ImportRow.import_id == imp.id, m.ImportRow.status == "REJECTED"
            )
        ).all()
    assert reasons == ["'X' is not a buy or a sell"]


# ---------- gate 2: the line, and no charges guessed ----------


def test_the_record_and_every_page_built_from_it_carry_the_line(fresh, engine):
    imp = a_record(fresh, engine)
    line = LINE.format(broker="Kotak Securities")
    for path in (f"/imports/{imp.id}", "/", "/mirror", "/numbers"):
        page = fresh.get(path)
        assert page.status_code == 200, path
        assert said(page.text).count(line) == 1, path


def test_charges_are_not_guessed_and_the_pages_say_before_charges(fresh, engine):
    imp = a_record(fresh, engine)
    assert imp.fees_available is False
    with make_session(engine) as sess:
        sources = sess.scalars(
            select(m.TripCharge.source).where(m.TripCharge.import_id == imp.id)
        ).all()
    assert sources == ["none", "none"], "no charge worked out for either trade"
    assert "before charges" in said(fresh.get("/numbers").text).lower()
    assert "Add your charges" not in said(fresh.get(f"/imports/{imp.id}").text)


def test_no_line_on_a_record_a_checked_reader_read_or_on_another_traders_pages(fresh, engine):
    a_record(fresh, engine)
    other = worlds.log_in(fresh.app, "other")
    # A made-up Dhan file, which Dhan's checked reader reads: one RELIANCE round trip.
    dhan = (
        b"Date,Time,Name,Buy/Sell,Order,Exchange,Segment,Quantity/Lot,Trade Price,Trade Value,"
        b"Status\n2026-11-17,10:00:00,RELIANCE,BUY,DELIVERY,NSE,Equity,10,1300.00,13000.00,Traded\n"
        b"2026-11-18,10:00:00,RELIANCE,SELL,DELIVERY,NSE,Equity,10,1310.00,13100.00,Traded\n"
    )
    assert drop(other, ("dhan.csv", dhan), broker="dhan").status_code == 303
    assert imports(engine)[-1].adapter_id == "dhan_tradebook_v1"
    for path in ("/", "/mirror"):
        assert "Read from the columns you confirmed" not in said(other.get(path).text)


# ---------- gate 4: a checked reader replaces the guess ----------


def _kotak_checked(tmp_path):
    """A stand-in for a checked Kotak reader landing: a verified map that reads layout A."""
    path = tmp_path / "kotak_filemap.yaml"
    path.write_text(
        textwrap.dedent(
            """\
            broker: Kotak Securities
            adapter_id: kotak_trades_v1
            version: "1"
            verified: true
            verified_on: "2026-12-18"
            quantity_unit: units
            exports:
              - {broker_name: Trade file, where_it_lives: Reports, is_the_one_we_need: true}
            read:
              broker_id: kotak
              file: [csv]
              header: {columns: [Contract, B/S, Traded Qty, Trade Price, Trade Date Time]}
              order: [side, timestamp, instrument, quantity, price]
              timestamp:
                column: Trade Date Time
                formats: ["%d-%m-%Y %H:%M:%S"]
                unreadable: "unreadable {raw!r}"
              side: {column: B/S, buy: [B], sell: [S], unknown: "unknown {label!r}"}
              quantity: {column: Traded Qty}
              price: {column: Trade Price, not_positive: "not positive {price}"}
              instrument: {decoder: trading_symbol, columns: {symbol: Contract}}
              fixture: ""
              golden: ""
            """
        )
    )
    return oc.read_by(filemap.load(path).read, path)


def test_when_a_checked_reader_lands_the_file_is_read_again_by_it_and_the_line_goes(
    fresh, engine, monkeypatch, tmp_path
):
    imp = a_record(fresh, engine)
    line = LINE.format(broker="Kotak Securities")
    assert "Scope reads files differently" not in said(fresh.get("/mirror").text)
    monkeypatch.setattr(oc, "ADAPTERS", (*oc.ADAPTERS, _kotak_checked(tmp_path)))
    before = said(fresh.get("/mirror").text)
    assert "Scope reads files differently" in before, "the read-again offer, on every page"
    assert line in before
    again = fresh.post(
        f"/imports/{imp.id}/read-again",
        data={"csrf_token": token_for(fresh)},
        follow_redirects=False,
    )
    assert again.status_code == 303
    now = imports(engine)[-1]
    assert now.id != imp.id and now.adapter_id == "kotak_trades_v1"
    assert trips(engine, now) == trips(engine, imp)
    after = said(fresh.get("/mirror").text)
    assert line not in after
    assert "Scope reads files differently" not in after


# ---------- gate 5 and the do-nots: Sahi, a P&L statement, a ledger ----------


def test_sahi_stays_upload_closed_and_its_page_says_why(fresh, engine):
    html = main_of(fresh.get("/upload?broker=sahi").text)
    assert SAHI in said(html)
    assert 'class="upload__input"' not in html
    assert "drop them here" not in said(html)
    refused = drop(fresh, ("pnl.xlsx", PNL), broker="sahi")
    assert refused.status_code == 400
    assert SAHI in said(refused.text)
    with make_session(engine) as sess:
        assert sess.scalars(select(m.RawFile)).first() is None


@pytest.mark.parametrize(("content", "looks"), [(PNL, "a profit-and-loss statement"),
                                                (LEDGER, "a funds ledger")])  # fmt: skip
def test_a_pnl_statement_or_a_ledger_is_never_offered_as_trades(fresh, engine, content, looks):
    refused = drop(fresh, ("statement.csv", content))
    assert refused.status_code == 400
    assert f"This looks like {looks}" in said(refused.text)
    with make_session(engine) as sess:
        assert sess.scalars(select(m.ColumnMap)).first() is None
        assert sess.scalars(select(m.RawFile)).first() is None
    assert imports(engine) == []


def test_a_pdf_is_refused_as_at_any_upload(fresh):
    refused = drop(fresh, ("trades.pdf", b"%PDF-1.4 made up"))
    assert refused.status_code == 400
    assert "Scope can't read a PDF" in said(refused.text)


# ---------- the symbol, read where he pointed ----------


@pytest.mark.parametrize(
    ("written", "want"),
    [
        ("RELIANCE", ("NSE", "EQ", "RELIANCE")),
        ("TCS-EQ", ("NSE", "EQ", "TCS")),
        ("M&M", ("NSE", "EQ", "M&M")),
        ("NIFTY26DEC24000CE", ("NSE", "OPT", "NIFTY")),
        ("SENSEX26DEC80000PE", ("BSE", "OPT", "SENSEX")),
    ],
)
def test_the_symbol_column_reads_a_share_or_a_contract(written, want):
    from datetime import datetime
    from zoneinfo import ZoneInfo

    when = datetime(2026, 11, 17, 10, 0, tzinfo=ZoneInfo("Asia/Kolkata"))
    got = symbols.DECODERS["trading_symbol"].decode({"symbol": written}, None, when)
    assert (got.exchange, got.segment.value, got.symbol) == want


@pytest.mark.parametrize("written", ["NIFTY 24000 CE", "", "Reliance Industries Ltd"])
def test_a_symbol_that_is_neither_is_refused_not_guessed(written):
    from datetime import datetime
    from zoneinfo import ZoneInfo

    when = datetime(2026, 11, 17, 10, 0, tzinfo=ZoneInfo("Asia/Kolkata"))
    with pytest.raises(RowRejected):
        symbols.DECODERS["trading_symbol"].decode({"symbol": written}, None, when)


# ---------- lots or units (founder's ruling on Vishal's review, 19 Dec 2026) ----------

# One NIFTY option, made up, in each of two files. NIFTY's lot for the December 2026 contract is
# 65 (NSE_NIFTY.yaml). Bought at 100.00 and sold at 110.00, 130 units = 2 lots:
#   (110.00 - 100.00) x 130 = 1,300.00, whichever way the file counts.
O_HEADER = ("Symbol", "Side", "Qty", "Price", "Date", "Time")
O_PICKS = {
    "symbol": "Symbol",
    "side": "Side",
    "quantity": "Qty",
    "price": "Price",
    "date": "Date",
    "time": "Time",
    "exchange": "none",
}
IN_UNITS = textwrap.dedent(
    """\
    Symbol,Side,Qty,Price,Date,Time
    NIFTY26DEC24000CE,BUY,130,100.00,17-11-2026,09:30:00
    NIFTY26DEC24000CE,SELL,130,110.00,17-11-2026,14:00:00
    """
).encode()
IN_LOTS = IN_UNITS.replace(b",130,", b",2,")


def _columns_up_to_unit(client, content: bytes) -> int:
    map_id = map_id_of(drop(client, ("options.csv", content)))
    confirm_all(client, map_id, O_PICKS, O_HEADER)
    return map_id


def _trip_sizes(engine, imp: m.Import) -> list[tuple[str, int, Decimal]]:
    with make_session(engine) as sess:
        rows = sess.scalars(select(m.Trip).where(m.Trip.import_id == imp.id)).all()
        return sorted((t.symbol, int(t.quantity), t.gross) for t in rows)


def test_a_file_in_units_shows_units_as_scopes_pick_and_reads_as_written(fresh, engine):
    map_id = _columns_up_to_unit(fresh, IN_UNITS)
    text = said(main_of(fresh.get(f"/upload/columns/{map_id}").text))
    # 130 is a whole number of NIFTY's 65-lots, and a lot of 65 is more than one: units.
    assert "Quantity in Units Scope's pick" in text
    assert "Scope's pick is units. Tap it to confirm, or tap the other." in text
    tap(fresh, map_id, "unit", "units")
    read(fresh, map_id)
    assert _trip_sizes(engine, imports(engine)[-1]) == [("NIFTY", 130, Decimal("1300.00"))]


def test_a_file_in_lots_has_no_pick_and_lots_multiplies_by_the_contracts_lot(fresh, engine):
    map_id = _columns_up_to_unit(fresh, IN_LOTS)
    text = said(main_of(fresh.get(f"/upload/columns/{map_id}").text))
    # 2 is not a whole number of 65-lots, so Scope can't tell: no pick.
    assert "Quantity in No pick" in text
    assert "Scope can't tell from your file. Tap one." in text
    tap(fresh, map_id, "unit", "lots")
    read(fresh, map_id)
    # 2 lots x 65 = 130 units; (110.00 - 100.00) x 130 = 1,300.00, as the file in units.
    assert _trip_sizes(engine, imports(engine)[-1]) == [("NIFTY", 130, Decimal("1300.00"))]


def test_a_contract_with_no_known_lot_size_in_lots_is_refused_with_its_reason(fresh, engine):
    # TCS options have no profile here, so no lot size: refused, never guessed. NIFTY reads.
    stock = IN_LOTS + b"TCS26DEC3400CE,BUY,1,50.00,17-11-2026,10:00:00\n"
    map_id = _columns_up_to_unit(fresh, stock)
    assert "Quantity in No pick" in said(main_of(fresh.get(f"/upload/columns/{map_id}").text))
    tap(fresh, map_id, "unit", "lots")
    read(fresh, map_id)
    imp = imports(engine)[-1]
    with make_session(engine) as sess:
        reasons = sess.scalars(
            select(m.ImportRow.reason).where(
                m.ImportRow.import_id == imp.id, m.ImportRow.status == "REJECTED"
            )
        ).all()
    assert reasons == ["no lot size is known for NSE:TCS, so a quantity in lots can't be read"]
    assert _trip_sizes(engine, imp) == [("NIFTY", 130, Decimal("1300.00"))]


def test_the_unit_is_one_of_two_taps_and_nothing_else(fresh, engine):
    map_id = _columns_up_to_unit(fresh, IN_UNITS)
    html = main_of(fresh.get(f"/upload/columns/{map_id}").text)
    assert re.findall(r'name="column" value="(lots|units)"', html) == ["lots", "units"]
    assert not re.search(r'<input(?![^>]*type="hidden")[^>]*>', html)
    refused = fresh.post(
        f"/upload/columns/{map_id}",
        data={"csrf_token": token_for(fresh), "field": "unit", "column": "dozens"},
        follow_redirects=False,
    )
    assert refused.status_code == 400
    assert "Tap lots or units." in said(refused.text)
    with make_session(engine) as sess:
        assert "unit" not in json.loads(sess.get(m.ColumnMap, map_id).columns)


def test_a_share_file_has_no_pick_for_the_unit():
    from services.production.ctr.intake import confirmed

    columns = {**A_PICKS}
    # Shares only: a share's lot is one share, so lots and units read alike: Scope can't tell.
    assert confirmed.unit_pick(columns, [LAYOUT_A]) is None
    assert confirmed.unit_pick({**O_PICKS, "unit": "units"}, [IN_UNITS]) == "units"
    assert confirmed.unit_pick({**O_PICKS}, [IN_LOTS]) is None


# ---------- a share's symbol, a summary line, and BSE ----------


@pytest.mark.parametrize("written", ["TOTAL", "Grand Total", "SUBTOTAL", "Net", "SUB-TOTAL"])
def test_a_summary_word_is_never_read_as_a_share(written):
    from datetime import datetime
    from zoneinfo import ZoneInfo

    when = datetime(2026, 11, 17, 10, 0, tzinfo=ZoneInfo("Asia/Kolkata"))
    with pytest.raises(RowRejected, match="labels a summary line"):
        symbols.DECODERS["trading_symbol"].decode({"symbol": written}, None, when)


@pytest.mark.parametrize("written", ["RELIANCE LTD", "TCS/EQ", "INFY.NS", "#123"])
def test_a_symbol_that_does_not_look_like_an_exchange_symbol_is_refused(written):
    from datetime import datetime
    from zoneinfo import ZoneInfo

    when = datetime(2026, 11, 17, 10, 0, tzinfo=ZoneInfo("Asia/Kolkata"))
    with pytest.raises(RowRejected, match="neither a share's symbol nor a contract's"):
        symbols.DECODERS["trading_symbol"].decode({"symbol": written}, None, when)


# A file with an exchange column: RELIANCE bought and sold on BSE, 10 at 1,300.00 and 1,310.00
# -> (1,310.00 - 1,300.00) x 10 = 100.00, on BSE; and a TOTAL line, refused.
E_HEADER = ("Symbol", "Exch", "Side", "Qty", "Price", "Date", "Time")
WITH_EXCHANGE = textwrap.dedent(
    """\
    Symbol,Exch,Side,Qty,Price,Date,Time
    RELIANCE,BSE,BUY,10,1300.00,17-11-2026,09:30:00
    RELIANCE,BSE,SELL,10,1310.00,17-11-2026,14:00:00
    TOTAL,,,20,2610.00,17-11-2026,15:30:00
    """
).encode()


def test_with_an_exchange_column_confirmed_a_bse_share_is_read_on_bse(fresh, engine):
    map_id = map_id_of(drop(fresh, ("bse.csv", WITH_EXCHANGE)))
    text = said(main_of(fresh.get(f"/upload/columns/{map_id}").text))
    assert "Exchange Exch Scope's pick" in text
    picks = {**O_PICKS, "exchange": "Exch", "unit": "units"}
    confirm_all(fresh, map_id, picks, E_HEADER)
    read(fresh, map_id)
    imp = imports(engine)[-1]
    with make_session(engine) as sess:
        rows = sess.scalars(select(m.Trip).where(m.Trip.import_id == imp.id)).all()
        assert [(t.exchange, t.symbol, t.gross) for t in rows] == [
            ("BSE", "RELIANCE", Decimal("100.00"))
        ]
        reasons = sess.scalars(
            select(m.ImportRow.reason).where(
                m.ImportRow.import_id == imp.id, m.ImportRow.status == "REJECTED"
            )
        ).all()
    assert len(reasons) == 1, reasons  # the TOTAL line, never a trade
