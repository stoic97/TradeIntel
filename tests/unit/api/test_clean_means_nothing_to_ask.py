"""TICKET-1325: clean means nothing he needs to act on, and the import check says what it needs.

The founder's ruling on the earlier ticket's UAT (Jira comment 18694, 19 Dec 2026): a trade
Scope's own rate table cannot price is Scope's gap, not his, so it does not stop a first
upload going straight home; the pages keep saying "before charges" for it. Clean is no row
set aside and no suspected duplicate to confirm. When the import check does show first, its
first line says what it needs from him ("N rows couldn't be read", in the words ruled on
1327, and "N trades may be duplicates; confirm them"), and it never shows with nothing to
ask.

Every file here is made up. The expected counts are worked by hand from the files, in the
comments beside them, not read back from the code.
"""

from __future__ import annotations

import re

from sqlalchemy import select

from services.production.api.routes_identity import landing_for, record_is_clean
from services.production.charges import record as charge_record
from services.production.db import models as m
from services.production.db.session import make_session
from tests.helpers.form_token import token_for
from tests.helpers.upload import DUPES, the_import, upload

CLEAN = (DUPES / "clean.csv").read_bytes()
# Two made-up trades of a BSE share, bought and sold the same day. The rate table has rows
# for NSE shares and for derivatives only, so this one trade has no rate: unpriced by
# Scope's own table, while the file's two other trades are priced.
UNPRICED_CONTRACT = CLEAN + (
    b"2026-10-14,11:00:00,WIDGETCO,BUY,INTRADAY,BSE,Equity,10,100.00,1000.00,Traded\n"
    b"2026-10-14,11:30:00,WIDGETCO,SELL,INTRADAY,BSE,Equity,10,101.00,1010.00,Traded\n"
)
# One row with no price: we cannot read it, so 1 row is set aside.
UNREADABLE = CLEAN + (
    b"2026-10-14,15:00:00,WIDGETOIL 19 NOV 5000 CALL,BUY,INTRADAY,MCX,Commodity,100,,,Traded\n"
)
# Two rows with no price: 2 rows set aside.
TWO_UNREADABLE = UNREADABLE + (
    b"2026-10-14,15:10:00,WIDGETOIL 19 NOV 5000 CALL,SELL,INTRADAY,MCX,Commodity,100,,,Traded\n"
)
# The block's three rows each appear twice: three pairs of identical rows, so 3 trades that
# may be one trade recorded twice.
DUPLICATED = (DUPES / "duplicated_block.csv").read_bytes()
# The same block, plus one row with no price: 1 row set aside and 3 possible duplicates.
BOTH = DUPLICATED + (
    b"2026-10-15,15:00:00,WIDGETOIL 19 NOV 5000 CALL,BUY,INTRADAY,MCX,Commodity,100,,,Traded\n"
)

ASKS = re.compile(
    r'<h1 class="title">What we read</h1>\s*<p class="lead import__asks">(.*?)</p>', re.S
)


def text(html: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", html)).strip()


def first_line(client, engine) -> str | None:
    """The import check's first line after its title, when it is the ask."""
    found = ASKS.search(client.get(f"/imports/{the_import(engine)}").text)
    return text(found.group(1)) if found else None


def landing(engine) -> str:
    with make_session(engine) as sess:
        return landing_for(sess, sess.scalars(select(m.Trader)).one())


# ---------- gate 1: unpriced by Scope's table is still clean ----------


def test_the_file_really_has_a_trade_the_rate_table_cannot_price(client, engine):
    upload(client, content=UNPRICED_CONTRACT)
    with make_session(engine) as sess:
        imp = sess.get(m.Import, the_import(engine))
        assert charge_record.not_priced_count(sess, imp) == 1  # the BSE trade, by hand
        assert record_is_clean(sess, imp)


def test_a_first_upload_with_an_unpriced_contract_goes_straight_home(client):
    assert upload(client, content=UNPRICED_CONTRACT).headers["location"] == "/"


def test_through_htmx_it_goes_straight_home_without_the_read_screen(client):
    r = client.post(
        "/upload",
        data={"csrf_token": token_for(client)},
        files={"file": ("tradebook.csv", UNPRICED_CONTRACT, "text/csv")},
        headers={"HX-Request": "true"},
        follow_redirects=False,
    )
    assert r.headers.get("HX-Redirect") == "/"  # 1373: no read screen before home
    assert "Your file is read." not in r.text and "Continue" not in r.text


def test_a_trader_whose_only_gap_is_scopes_rate_table_lands_on_home(client, engine):
    upload(client, content=UNPRICED_CONTRACT)
    assert landing(engine) == "/"
    assert client.get("/", follow_redirects=False).status_code == 200


def test_the_pages_still_say_the_unpriced_trade_has_no_calculated_charge(client):
    """Where the money went, on its chapter and on its own page, says so for the one BSE trade
    (the file's only unpriced trade, by hand), counted in Before and After charges."""
    upload(client, content=UNPRICED_CONTRACT)
    said = (
        "1 trade has no calculated charge: Before and After charges count it with no charge "
        "taken off."
    )
    assert said in text(client.get("/mirror/chapter/1").text)
    assert said in text(client.get("/mirror/fact/charges").text)


# ---------- gate 2: when the import check shows first, its first line asks ----------


def test_a_row_set_aside_sends_him_to_the_check_whose_first_line_says_so(client, engine):
    assert (
        upload(client, content=UNREADABLE).headers["location"] == f"/imports/{the_import(engine)}"
    )
    assert first_line(client, engine) == "1 row couldn't be read."


def test_rows_set_aside_are_counted_in_the_first_line(client, engine):
    upload(client, content=TWO_UNREADABLE)
    assert first_line(client, engine) == "2 rows couldn't be read."


def test_suspected_duplicates_send_him_to_the_check_whose_first_line_asks_him_to_confirm(
    client, engine
):
    assert upload(client, content=DUPLICATED).headers["location"] == (
        f"/imports/{the_import(engine)}"
    )
    assert first_line(client, engine) == "3 trades may be duplicates; confirm them."


def test_both_asks_share_the_first_line(client, engine):
    upload(client, content=BOTH)
    assert first_line(client, engine) == (
        "1 row couldn't be read. 3 trades may be duplicates; confirm them."
    )


def test_the_check_of_a_clean_record_asks_nothing(client, engine):
    """Reached from its link, never first: no ask line, and none of the ask's words."""
    upload(client, content=UNPRICED_CONTRACT)
    page = client.get(f"/imports/{the_import(engine)}").text
    assert "import__asks" not in page
    assert "set aside:" not in page and "couldn't be read" not in page
    assert "may be duplicates" not in page and "may be a duplicate" not in page
