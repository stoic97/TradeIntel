"""TICKET-1322: the unknown-header store keeps a line only when it heads a table.

The store must hold column names and nothing else. A preamble line (a client's name split into
cells, a report's title) could pass the old test of "at least three cells, no digit, no ``@``,
no long cell" and be kept. Under the founder's ruling of 19 Dec on the review of #464, a line
is kept only when it heads a table: at least three non-empty rows follow it in a run, each with
as many cells and each with a cell that reads as a number or a date. Of such lines, the one
with the most rows under it wins (then the widest). A cell that reads as a person's name or a
title (two or more words, none of them a column word) still keeps nothing.

1. A line that does not head a table keeps nothing.
2. A name- or title-like cell keeps nothing; made-up preambles in Fyers', Angel One's and
   Upstox's shapes, and the reviewer's three label-and-value shapes, keep nothing of
   themselves.
3. Every broker's header in the fixtures is still kept, as its map names it.
4. Every row stored under the first rule is deleted, once, by migration 0039.

Every name, code and figure here is made up.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest
import yaml
from sqlalchemy import select

from services.production.ctr.adapters import dhan_tradebook, groww_orders
from services.production.ctr.adapters.read_map import normalise
from services.production.ctr.intake import pipeline as pl
from services.production.ctr.intake import unknown_headers as uh
from services.production.db import models as m
from services.production.db.session import make_engine, make_session, run_migrations
from tests.helpers.upload import upload

ADAPTERS = Path("services/production/ctr/adapters")

# A table no broker's map reads: its header, then its first rows.
ROWS = "WIDGETCO,7,7,31.50\nGADGETCO,3,0,-12.25\nSPROCKETCO,0,4,8.75\n"
TABLE = "Symbol,Buy Qty,Sell Qty,Net Value\n" + ROWS
TABLE_NAMES = ("symbol", "buy qty", "sell qty", "net value")


def names_of(text: str) -> tuple[str, ...] | None:
    return uh.header_of(text)


# Gate 1: a line is kept only when it heads a table.


def test_a_line_with_no_table_under_it_keeps_nothing():
    text = "Zorbo,Quillfeather,Testerson\nClient Code,ZQ0000\nNo trades in this period\n"
    assert names_of(text) is None


def test_a_line_whose_rows_have_other_cells_keeps_nothing():
    text = "Trade Date,Trade Price,Quantity\n" + "2026-11-02,431.55\n" * 4
    assert names_of(text) is None


def test_a_line_whose_rows_hold_no_number_or_date_keeps_nothing():
    text = "Zorbo,Quillfeather,Testerson\n" + "Client,Branch,Desk\n" * 4
    assert names_of(text) is None


def test_two_rows_under_a_line_are_not_a_table():
    two = "".join(ROWS.splitlines(keepends=True)[:2])
    assert names_of("Symbol,Buy Qty,Sell Qty,Net Value\n" + two) is None


def test_a_header_over_three_rows_is_kept_and_blank_lines_between_are_skipped():
    assert names_of(TABLE) == TABLE_NAMES
    assert names_of(TABLE.replace("\n", "\n\n")) == TABLE_NAMES


def test_the_line_with_the_most_rows_under_it_wins_over_a_wider_one():
    wide = "Alpha,Beta,Gamma,Delta,Epsilon\n" + "a,1,b,c,d\n" * 3 + "\n"
    assert names_of(wide + TABLE + ROWS) == TABLE_NAMES


@pytest.mark.parametrize(
    "first_row",
    [
        "WIDGETCO,02-11-2026,7,BUY",
        "WIDGETCO,2026-11-02 09:31:00,7,BUY",
        "WIDGETCO,02 Nov 2026,abc,BUY",
        '"WIDGETCO","13 Nov 2026, 03:10:00 PM",abc,BUY',
        "WIDGETCO,1.1E+15,abc,BUY",
        'WIDGETCO,"1,563,607.50",abc,BUY',
    ],
)
def test_a_number_or_a_date_in_each_row_is_enough(first_row):
    text = "Symbol,When,Qty,Side\n" + f"{first_row}\n" * 3
    assert names_of(text) == ("symbol", "when", "qty", "side")


# Gate 2: a name or a title is never kept.


def test_a_cell_reading_as_a_name_or_title_keeps_nothing_even_over_rows():
    text = "Zorbo Quill,Madeup Holdings,Monthly Statement\n" + "12,2026-11-02,7\n" * 4
    assert names_of(text) is None


# The reviewer's three shapes on #464, with made-up names: a label-and-value preamble line,
# a single-word name, and a name beside a column word. Each keeps nothing of itself.
REAL = (
    "Symbol,Side,Qty,Price\nWIDGETCO,BUY,7,431.55\nWIDGETCO,SELL,7,436.10\nGADGETCO,BUY,3,98.20\n"
)
REAL_NAMES = ("symbol", "side", "qty", "price")
LABEL_AND_VALUE = "Client Name,Zorbo,Branch,Testville\nClient Code,ZQ1234,Mobile,9000000000\n"
SINGLE_WORD_NAME = "Name,Zorbo,City,Madeupur\nPAN,ABCDE0000F,Phone,9000000001\n"
NAME_BESIDE_A_COLUMN_WORD = "Name,Zorbo Total,City,Madeupur\n12,34,56,78\n"


@pytest.mark.parametrize(
    "preamble",
    [LABEL_AND_VALUE, SINGLE_WORD_NAME, NAME_BESIDE_A_COLUMN_WORD],
    ids=["label-and-value", "single-word-name", "name-beside-column-word"],
)
def test_the_reviewers_preambles_keep_nothing_alone_and_the_real_header_under_them(preamble):
    assert names_of(preamble) is None
    assert names_of(preamble + "\n" + REAL) == REAL_NAMES


FYERS_SHAPE = (
    "Report Title,Tradebook report\n"
    "Date Range,From 01/04/2026 to 31/03/2027\n"
    "Client Name,Zorbo,Quillfeather,Testerson,Madeup\n"
    "Client ID,ZQ0000\n"
    "PAN,\n"
    "\n" + TABLE
)
ANGEL_ONE_SHAPE = (
    "ClientCode,X000000\n"
    "DateOfDownload,01-12-2026\n"
    "Account Holder,Zorbo,Quill,Testerson,Madeupsky\n"
    "Charges Summary\n"
    "Total Trades,7\n"
    "\n"
    "TradeBook And Charges\n" + TABLE
)
UPSTOX_SHAPE = (
    "Trade Report\n"
    "\n"
    "UCC,000000\n"
    "Name,Zorbo Quill,Madeup Trader\n"
    "Address,Flat Nine,Testville Road,Madeup City,Nowhere State\n"
    "PAN,XXXXX0000X\n"
    "\n" + TABLE
)
PREAMBLE_WORDS = ("zorbo", "quill", "testerson", "madeup", "testville", "client", "address")


@pytest.mark.parametrize(
    "text", [FYERS_SHAPE, ANGEL_ONE_SHAPE, UPSTOX_SHAPE], ids=["fyers", "angel", "upstox"]
)
def test_a_made_up_preamble_in_a_brokers_shape_keeps_nothing_of_itself(text):
    kept = names_of(text)
    assert kept == TABLE_NAMES
    for word in PREAMBLE_WORDS:
        assert word not in " ".join(kept), word


def test_an_upload_in_fyers_shape_stores_the_table_header_and_none_of_the_preamble(client, engine):
    upload(client, content=FYERS_SHAPE.encode(), name="made_up.csv")
    with make_session(engine) as sess:
        stored = [r.columns for r in sess.scalars(select(m.UnknownHeader))]
    assert stored == [",".join(TABLE_NAMES)]


# Gate 3: every real header in the fixtures is still kept.


def _map_fixtures() -> list[tuple[str, tuple[str, ...]]]:
    out = []
    for path in sorted(ADAPTERS.glob("*_filemap.yaml")):
        doc = yaml.safe_load(path.read_text(encoding="utf-8"))
        found = _fixture_path(doc)
        if not found:
            continue
        columns = tuple(normalise(c) for c in doc["read"]["header"]["columns"])
        out.append((found, columns))
    return out


def _fixture_path(doc: dict) -> str | None:
    for value in doc.values():
        if isinstance(value, dict) and isinstance(value.get("fixture"), str):
            return value["fixture"]
    return None


MAP_FIXTURES = _map_fixtures()


def test_every_map_with_a_fixture_is_checked():
    named = {Path(f).name for f, _ in MAP_FIXTURES}
    for fixture in (
        "angelone_trades_sample.xlsx",
        "fyers_tradebook_sample.csv",
        "upstox_trades_sample.xlsx",
        "zerodha_tradebook_sample.csv",
    ):
        assert fixture in named, fixture


@pytest.mark.parametrize(
    "fixture,columns", MAP_FIXTURES, ids=[Path(f).stem for f, _ in MAP_FIXTURES]
)
def test_each_maps_fixture_still_keeps_its_header(fixture, columns):
    assert names_of(pl.text_of(Path(fixture).read_bytes())) == columns


def test_the_zerodha_workbook_keeps_its_header():
    doc = yaml.safe_load((ADAPTERS / "zerodha_filemap.yaml").read_text(encoding="utf-8"))
    columns = tuple(normalise(c) for c in doc["read"]["header"]["columns"])
    text = pl.text_of(Path("data/fixtures/zerodha_tradebook_sample.xlsx").read_bytes())
    assert names_of(text) == columns


def test_fyers_observed_header_is_kept_from_the_raw_file():
    from scripts import make_fyers_fixture as ffix

    text = ffix.build(observed=True).decode("utf-8")
    assert names_of(text) == tuple(normalise(c) for c in ffix.OBSERVED_HEADER)


@pytest.mark.parametrize(
    "fixture,header",
    [
        ("data/fixtures/dhan_tradebook_sample.csv", dhan_tradebook.HEADER),
        ("data/fixtures/groww_orders_sample.xlsx", groww_orders.HEADER),
    ],
    ids=["dhan", "groww"],
)
def test_the_coded_readers_fixtures_keep_their_header(fixture, header):
    text = pl.text_of(Path(fixture).read_bytes())
    assert names_of(text) == tuple(normalise(c) for c in header)


# Gate 4: every row stored under the first rule is deleted, once, by a migration. A stored
# row keeps neither the rows that were under it nor its case, so none can be judged again.

STORED_HEADER = "trade date,order execution time,trading symbol,buy sell,traded qty,trade price"
STORED_NAME = "client name,zorbo,branch,testville"


def _store(engine, columns: str) -> None:
    import hashlib

    at = datetime(2026, 12, 1, tzinfo=UTC)
    with make_session(engine) as sess:
        sess.add(
            m.UnknownHeader(
                key=hashlib.sha256(columns.encode("utf-8")).hexdigest(),
                columns=columns,
                seen_count=1,
                first_seen=at,
                last_seen=at,
            )
        )
        sess.commit()


def _stored(engine) -> list[str]:
    with make_session(engine) as sess:
        return [r.columns for r in sess.scalars(select(m.UnknownHeader))]


def test_the_migration_empties_the_table_once_and_it_refills_under_the_new_rule(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path / 'before.db'}")
    run_migrations(engine, "0038")  # the table as the first rule left it (main's head before this)
    _store(engine, STORED_HEADER)
    _store(engine, STORED_NAME)
    assert len(_stored(engine)) == 2
    run_migrations(engine)  # to head, through 0039
    assert _stored(engine) == []
    with make_session(engine) as sess:
        uh.note(sess, TABLE)
        sess.commit()
    assert _stored(engine) == [",".join(TABLE_NAMES)]
    engine.dispose()


def test_the_migration_imports_no_application_code():
    text = Path("migrations/versions/0039_unknown_header_emptied.py").read_text(encoding="utf-8")
    assert "services." not in text
    assert 'down_revision = "0038"' in text
