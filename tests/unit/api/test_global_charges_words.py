"""A Dhan Global Transactions upload carries Dhan's own charges: the charges step says they came
from his file and offers no charges file, and "Where the money went" names them as Dhan's own.

The label is read from the record (which file the charges came from) through one words table,
so a separate charges file and a broker connection each keep their own true label, and a
trade-level record with no charges column keeps the calculated wording.

A made-up Global file of one row, worked by hand:
    7 Apr, NIFTY 23100 CE (9 Apr), 65 units, bought 3,250.00 and sold 3,900.00
    before charges  +650.00
    Dhan's charges  5.00 + 0.90 + 2.00 + 0.01 + 0.09 + 2.00 + 0.00 = 10.00
    after charges   +640.00
"""

from __future__ import annotations

import html as entities
import re
from decimal import Decimal as D
from pathlib import Path

from sqlalchemy import select

from services.production.charges import record
from services.production.charges import waterfall as W
from services.production.ctr.intake import persist
from services.production.ctr.intake import pipeline as pl
from services.production.db import models as m
from services.production.db.session import make_session
from tests.helpers.dhan_joined_files import global_file
from tests.helpers.form_token import token_for
from tests.helpers.upload import upload

OWN_FROM_FILE = "Dhan's own charges, from your file"
OWN_FROM_CONNECTION = "Dhan's own charges, from your connection"
CHARGES_FILE = "your charges file"
ADD_OFFER = "If your broker gives you a file of what you were charged"
TRADE_LEVEL = Path("data/fixtures/duplicates/clean.csv")  # made up; Dhan's trade-level shape

ROWS = [
    ("07 Apr 2026 00:00:00", "OPT NIFTY 09 Apr 2026 23100 CE", "NSE", "800002", "65",
     "3250.00", "65", "3900.00", "5.00", "0.90", "2.00", "0.01", "0.09", "2.00", "0.00",
     "640.00"),
]  # fmt: skip
ONE_ROW = global_file(ROWS).encode()


def words(html: str) -> str:
    html = re.sub(r"<(script|style|svg)\b.*?</\1>", " ", html, flags=re.DOTALL)
    html = re.sub(r"</?(span|a)\b[^>]*>", "", html)
    return entities.unescape(" ".join(re.sub(r"<[^>]+>", " ", html).split()))


def _steps(html: str) -> list[str]:
    return [entities.unescape(s) for s in re.findall(r'class="wf-step__name">([^<]+)<', html)]


def _import(engine) -> m.Import:
    with make_session(engine) as sess:
        imp = sess.scalars(select(m.Import).order_by(m.Import.id.desc())).first()
        assert imp is not None
        sess.expunge(imp)
        return imp


def _global(client, engine) -> m.Import:
    assert upload(client, content=ONE_ROW, name="global.csv").status_code == 303
    return _import(engine)


def _connected(engine) -> int:
    """The same made-up row, as a broker connection's fetch stores it (broker_fetch._ingest)."""
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader)).first()
        plan = pl.plan_import(
            pl.text_of(ONE_ROW),
            context=pl.ImportContext(
                trader_id=str(trader.id),
                source_account="A",
                code_version="test",
                export_date="2026-04-08",
                export_date_source="connection",
                charges=pl.ChargesInput(),
            ),
        )
        imp = persist.write_plan(
            sess,
            trader=trader,
            plan=plan,
            raw_sha256="c" * 64,
            original_name="dhan-connection.csv",
            stored_path="x",
            size=len(ONE_ROW),
        )
        sess.commit()
        return imp.id


# ---------- the charges step ----------


def test_the_charges_step_says_the_charges_came_from_his_file_and_offers_none(client, engine):
    imp = _global(client, engine)
    response = client.get(f"/imports/{imp.id}/charges")
    assert response.status_code == 200
    page = words(response.text)
    assert OWN_FROM_FILE in page
    assert "₹10" in page  # Dhan's figure, worked by hand above
    assert "+₹650" in page and "+₹640" in page
    assert "Add charges" not in page
    assert ADD_OFFER not in page
    assert CHARGES_FILE not in page
    assert 'name="file"' not in response.text  # no charges file is asked for


def test_what_we_read_offers_no_charges_file_for_a_global_upload(client, engine):
    imp = _global(client, engine)
    page = words(client.get(f"/imports/{imp.id}").text)
    assert "Add charges" not in page
    assert CHARGES_FILE not in page


# ---------- Where the money went ----------


def test_where_the_money_went_names_dhans_own_charges_from_his_file(client, engine):
    _global(client, engine)
    html = client.get("/mirror/fact/charges").text
    assert _steps(html) == [OWN_FROM_FILE]
    assert CHARGES_FILE not in words(html)


def test_the_waterfall_step_is_dhans_own_and_after_charges_is_the_file_s(client, engine):
    imp = _global(client, engine)
    with make_session(engine) as sess:
        trader = sess.get(m.Trader, imp.trader_id)
        record_imp = sess.get(m.Import, imp.id)
        # every trade of the import; loader.load_for would leave this record's unit (contract-days)
        # current in the test's own context for the tests after it
        got = W.build(W.load(sess, trader, record_imp), None)
    assert [s.name for s in got.steps] == [OWN_FROM_FILE]
    assert got.charges == D("10.00")
    assert got.after == D("640.00")


# ---------- the label comes from the record, through one table ----------


def test_the_record_says_where_its_charges_came_from(client, engine):
    imp = _global(client, engine)
    connected = _connected(engine)
    assert upload(client, TRADE_LEVEL).status_code == 303
    calculated = _import(engine)
    with make_session(engine) as sess:
        assert record.own_charges(sess, sess.get(m.Import, imp.id)) == "file"
        assert record.own_charges(sess, sess.get(m.Import, connected)) == "connection"
        assert record.own_charges(sess, sess.get(m.Import, calculated.id)) is None


def test_one_words_table_names_each_source():
    assert W.own_name("Dhan", "file") == OWN_FROM_FILE
    assert W.own_name("Dhan", "connection") == OWN_FROM_CONNECTION
    assert W.NAMES["file"] == "Charges from your charges file"  # a separate file keeps its own
    assert W.NAMES["tradebook"] == "Charges in your tradebook"


def test_a_connection_s_own_charges_are_from_his_connection(client, engine):
    imp_id = _connected(engine)
    page = words(client.get(f"/imports/{imp_id}/charges").text)
    assert OWN_FROM_CONNECTION in page
    assert OWN_FROM_FILE not in page
    html = client.get("/mirror/fact/charges").text
    assert _steps(html) == [OWN_FROM_CONNECTION]


# ---------- a trade-level record keeps 1413's wording ----------


def test_a_trade_level_record_keeps_the_calculated_step(client, engine):
    assert upload(client, TRADE_LEVEL).status_code == 303
    imp = _import(engine)
    page = words(client.get(f"/imports/{imp.id}/charges").text)
    assert "Charges (calculated, not from your broker)" in page
    assert OWN_FROM_FILE not in page
    assert CHARGES_FILE not in page


# ---------- negative: "your charges file" only where he uploaded one ----------


def test_no_page_says_your_charges_file_unless_he_uploaded_one(client, engine):
    imp = _global(client, engine)
    for url in (f"/imports/{imp.id}", f"/imports/{imp.id}/charges", "/mirror/fact/charges", "/"):
        assert CHARGES_FILE not in words(client.get(url).text), url


def test_the_step_refuses_a_charges_file_for_a_global_upload(client, engine):
    imp = _global(client, engine)
    response = client.post(
        f"/imports/{imp.id}/charges",
        files={"file": ("charges.csv", b"Date,Total Charges\n2026-04-07,1.00\n", "text/csv")},
        data={"csrf_token": token_for(client)},
        follow_redirects=False,
    )
    assert response.status_code == 400
    with make_session(engine) as sess:
        assert sess.scalars(select(m.ChargeStatement)).first() is None


def test_a_record_of_dhans_two_files_names_dhans_own_and_offers_no_file(client, engine):
    """Dhan's trade-level file read with Global Transactions (tests/helpers/dhan_joined_files):
    day B's 10.00 is Dhan's own, from Global, and so is day A's 10.00, the set-aside Global row's
    charges given to that day's trade-level fills: 10.00 + 10.00 = 20.00. The trade opened in
    the trade-level file is worked out from the rates, and is not called Dhan's."""
    from tests.helpers.dhan_joined_files import GLOBAL_TEXT, TRADE_TEXT

    answer = client.post(
        "/upload",
        data={"csrf_token": token_for(client), "broker": "dhan"},
        files=[
            ("file", ("TRADE_HISTORY_CSV_made_up.csv", TRADE_TEXT.encode(), "text/csv")),
            ("file", ("global.csv", GLOBAL_TEXT.encode(), "text/csv")),
        ],
        follow_redirects=False,
    )
    assert answer.status_code == 303
    response = client.get(f"/imports/{_import(engine).id}/charges")
    page = words(response.text)
    assert f"{OWN_FROM_FILE} ₹20 " in page
    assert "Charges Scope worked out from the published rates" in page
    assert CHARGES_FILE not in page and ADD_OFFER not in page
    assert 'name="file"' not in response.text
