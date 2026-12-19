"""TICKET-1303: two follow-ups to a reading made from the columns the trader confirmed (1288).

Gate (the ticket):
1. When a checked reader lands for a broker but doesn't take this trader's particular export,
   the read-again offer must not keep returning and changing nothing. Offer it only when the
   checked reader takes the stored file; otherwise keep the confirmed reading and say nothing.
2. On a column-confirmed reading, /charges either reads the charges file the same way as for a
   checked reader, or says plainly that charges can't be added until Scope has a checked reader
   for that broker. It never offers a file it will ignore.

Proposed for gate 2: the second branch. 1288's ruling (comment 18604, gate 2) says the pages say
"Before charges" until a reader for that broker exists, so a charges file is not added to a
confirmed reading: /charges says so and takes no file, and a charges file kept from an earlier
record is not put against it either.

Every file here is made up; the trades are layout A (tests/helpers/confirmed_columns.py).
"""

from __future__ import annotations

import textwrap

import pytest
from sqlalchemy import func, select

from services.production.ctr.adapters import filemap
from services.production.ctr.intake import outcomes as oc
from services.production.db import models as m
from services.production.db.session import make_session
from tests.helpers import worlds
from tests.helpers.admin_page import row_of, view
from tests.helpers.confirmed_columns import (
    LINE,
    a_record,
    drop,
    imports,
    main_of,
    said,
)
from tests.helpers.form_token import token_for

OFFER = "Scope reads files differently"
KOTAK = "Kotak Securities"

# The sentence /charges says on a confirmed reading. New words, for D9 on this ticket; typed
# here from the PR's list, not read from the code.
NO_CHARGES = (
    "Charges can't be added until Scope has a checked reader for Kotak Securities. "
    "Until then, your result is before charges."
)
NOTHING_ADDED = "Nothing was added."

# A made-up charges file in the shape the charges step reads (Date, Total Charges), on one of
# layout A's days (17 Nov 2026).
CHARGES = b"Date,Total Charges\n2026-11-17,40.00\n"

# A made-up Dhan file over layout A's days: one RELIANCE round trip, read by Dhan's checked reader.
DHAN = (
    b"Date,Time,Name,Buy/Sell,Order,Exchange,Segment,Quantity/Lot,Trade Price,Trade Value,"
    b"Status\n2026-11-17,10:00:00,RELIANCE,BUY,DELIVERY,NSE,Equity,10,1300.00,13000.00,Traded\n"
    b"2026-11-18,10:00:00,RELIANCE,SELL,DELIVERY,NSE,Equity,10,1310.00,13100.00,Traded\n"
)


@pytest.fixture()
def fresh(engine):
    return worlds.client_of(worlds.TWO_TRADERS, engine)


def _kotak_checked(tmp_path, columns: list[str]):
    """A stand-in for a checked Kotak reader landing: a verified map chosen by ``columns``."""
    path = tmp_path / "kotak_filemap.yaml"
    path.write_text(
        textwrap.dedent(
            f"""\
            broker: Kotak Securities
            adapter_id: kotak_trades_v1
            version: "1"
            verified: true
            verified_on: "2026-12-18"
            quantity_unit: units
            exports:
              - {{broker_name: Trade file, where_it_lives: Reports, is_the_one_we_need: true}}
            read:
              broker_id: kotak
              file: [csv]
              header: {{columns: [{", ".join(columns)}]}}
              order: [side, timestamp, instrument, quantity, price]
              timestamp:
                column: Trade Date Time
                formats: ["%d-%m-%Y %H:%M:%S"]
                unreadable: "unreadable {{raw!r}}"
              side: {{column: B/S, buy: [B], sell: [S], unknown: "unknown {{label!r}}"}}
              quantity: {{column: Traded Qty}}
              price: {{column: Trade Price, not_positive: "not positive {{price}}"}}
              instrument: {{decoder: trading_symbol, columns: {{symbol: Contract}}}}
              fixture: ""
              golden: ""
            """
        )
    )
    return oc.read_by(filemap.load(path).read, path)


READ_COLUMNS = ["Contract", "B/S", "Traded Qty", "Trade Price", "Trade Date Time"]
# Kotak's checked reader, for an export with a column layout A does not have: it takes no file
# in layout A, so reading his file again would read it from his confirmed columns once more.
OTHER_EXPORT = [*READ_COLUMNS, "Settlement No"]


def _pages(imp_id: int) -> tuple[str, ...]:
    return ("/", "/mirror", "/numbers", "/account", f"/imports/{imp_id}")


def _reads_differently(app, engine) -> str:
    """The admin page's column for him. A test trader is development data, which the page
    leaves out, so he is marked as a real trader first."""
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader).where(m.Trader.login_id == worlds.LOGIN_ID)).one()
        trader.development_data = False
        sess.commit()
    return row_of(view(app, engine), worlds.LOGIN_ID)["reads_differently"]


# ---------- gate 1: the read-again offer, only when the checked reader takes his file ----------


def test_a_checked_reader_that_does_not_take_his_export_offers_nothing(
    fresh, engine, monkeypatch, tmp_path
):
    imp = a_record(fresh, engine)
    monkeypatch.setattr(oc, "ADAPTERS", (*oc.ADAPTERS, _kotak_checked(tmp_path, OTHER_EXPORT)))
    line = LINE.format(broker=KOTAK)
    for path in _pages(imp.id):
        page = fresh.get(path)
        assert page.status_code == 200, path
        assert OFFER not in said(page.text), path
        assert f"/imports/{imp.id}/read-again" not in page.text, path
    # the confirmed reading stays, and says so
    assert said(fresh.get("/mirror").text).count(line) == 1
    # asked anyway, nothing is written: no new reading that changes nothing
    again = fresh.post(
        f"/imports/{imp.id}/read-again",
        data={"csrf_token": token_for(fresh)},
        follow_redirects=False,
    )
    assert again.status_code == 303
    assert again.headers["location"] == f"/imports/{imp.id}"
    assert [i.id for i in imports(engine)] == [imp.id]


def test_the_admin_page_says_it_would_read_no_differently(fresh, engine, monkeypatch, tmp_path):
    a_record(fresh, engine)
    monkeypatch.setattr(oc, "ADAPTERS", (*oc.ADAPTERS, _kotak_checked(tmp_path, OTHER_EXPORT)))
    assert _reads_differently(fresh.app, engine) == "no"


def test_a_checked_reader_that_takes_his_export_is_still_offered(
    fresh, engine, monkeypatch, tmp_path
):
    imp = a_record(fresh, engine)
    monkeypatch.setattr(oc, "ADAPTERS", (*oc.ADAPTERS, _kotak_checked(tmp_path, READ_COLUMNS)))
    for path in _pages(imp.id):
        assert f"/imports/{imp.id}/read-again" in fresh.get(path).text, path
    assert OFFER in said(fresh.get("/mirror").text)
    assert _reads_differently(fresh.app, engine) == "yes"


def test_two_checked_readers_that_both_take_his_export_offer_nothing_and_raise_nothing(
    fresh, engine, monkeypatch, tmp_path
):
    """The reader choice is the one a file's reading makes: two maps that both take his header
    choose none (``select_adapter``), so every page shows and offers nothing."""
    imp = a_record(fresh, engine)
    one, two = tmp_path / "one", tmp_path / "two"
    one.mkdir()
    two.mkdir()
    both = (_kotak_checked(one, READ_COLUMNS), _kotak_checked(two, READ_COLUMNS))
    monkeypatch.setattr(oc, "ADAPTERS", (*oc.ADAPTERS, *both))
    for path in _pages(imp.id):
        page = fresh.get(path)
        assert page.status_code == 200, path
        assert f"/imports/{imp.id}/read-again" not in page.text, path
    assert _reads_differently(fresh.app, engine) == "no"


# ---------- gate 2: /charges says plainly, and offers no file it would ignore ----------


def test_charges_says_plainly_and_offers_no_file(fresh, engine):
    imp = a_record(fresh, engine)
    page = fresh.get(f"/imports/{imp.id}/charges")
    assert page.status_code == 200
    html = main_of(page.text)
    assert NO_CHARGES in said(html)
    assert 'type="file"' not in html
    assert f'action="/imports/{imp.id}/charges"' not in html
    # what the page says for a checked reader's record would not be true here
    assert "add it here" not in said(html)
    assert "A file from your broker is not open yet" not in said(html)


def test_a_charges_file_posted_anyway_is_refused_and_nothing_is_kept(fresh, engine):
    imp = a_record(fresh, engine)
    with make_session(engine) as sess:
        files_before = sess.scalar(select(func.count()).select_from(m.RawFile))
    posted = fresh.post(
        f"/imports/{imp.id}/charges",
        data={"csrf_token": token_for(fresh)},
        files={"file": ("charges.csv", CHARGES, "text/csv")},
        follow_redirects=False,
    )
    assert posted.status_code == 400
    assert f"{NO_CHARGES} {NOTHING_ADDED}" in said(main_of(posted.text))
    assert 'type="file"' not in main_of(posted.text)
    with make_session(engine) as sess:
        assert sess.scalar(select(func.count()).select_from(m.ChargeStatement)) == 0
        assert sess.scalar(select(func.count()).select_from(m.RawFile)) == files_before


def test_a_charges_file_from_an_earlier_record_is_not_put_against_it(fresh, engine):
    # His Dhan record first, read by Dhan's checked reader, with a charges file for 17 Nov.
    assert drop(fresh, ("dhan.csv", DHAN), broker="dhan").status_code == 303
    dhan = imports(engine)[-1]
    assert dhan.adapter_id == "dhan_tradebook_v1"
    added = fresh.post(
        f"/imports/{dhan.id}/charges",
        data={"csrf_token": token_for(fresh)},
        files={"file": ("charges.csv", CHARGES, "text/csv")},
        follow_redirects=False,
    )
    assert added.status_code == 303
    assert "Less charges from your broker's file" in said(
        fresh.get(f"/imports/{dhan.id}/charges").text
    )
    # Then a Kotak file over the same days, read from the columns he confirms.
    imp = a_record(fresh, engine)
    assert imp.adapter_id.startswith("confirmed_columns_v1:")
    for path in ("/mirror", f"/imports/{imp.id}/charges"):
        text = said(fresh.get(path).text)
        assert "Less charges from your broker's file" not in text, path
    assert NO_CHARGES in said(fresh.get(f"/imports/{imp.id}/charges").text)


def test_a_checked_readers_record_still_takes_a_charges_file(fresh, engine):
    """The negative space: the sentence is said only where it is true."""
    assert drop(fresh, ("dhan.csv", DHAN), broker="dhan").status_code == 303
    dhan = imports(engine)[-1]
    html = main_of(fresh.get(f"/imports/{dhan.id}/charges").text)
    assert 'type="file"' in html
    assert "checked reader" not in said(html)
