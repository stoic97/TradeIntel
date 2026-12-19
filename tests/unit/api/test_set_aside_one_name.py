"""TICKET-1327: on the import check, "set aside" names one thing.

From Megha's review of #465: the import check's first line counted unreadable rows as "set
aside", while "Rows set aside" below it counted only the broker's own lines, so a file with
one unreadable row read 1 above 0. The ruling on the ticket (Rikk, as founder): one name,
one thing. The first line says what it is, "1 row couldn't be read." / "N rows couldn't be
read."; "Rows set aside" is every row not read as a trade, with one line per kind under it,
each with its count ("N couldn't be read", "N are the broker's own lines"). The duplicates
part of the first line is unchanged.

Every file here is made up. Each expected count is worked by hand from the file, in the
comment beside it, not read back from the code.
"""

from __future__ import annotations

import re
from html import unescape

from scripts import make_fyers_fixture as fixture
from tests.helpers.form_token import token_for
from tests.helpers.upload import DUPES, the_import, upload

CLEAN = (DUPES / "clean.csv").read_bytes()
# One row with no price: we cannot read it. 1 unreadable, 0 broker lines.
UNREADABLE = CLEAN + (
    b"2026-10-14,15:00:00,WIDGETOIL 19 NOV 5000 CALL,BUY,INTRADAY,MCX,Commodity,100,,,Traded\n"
)
# Two rows with no price: 2 unreadable.
TWO_UNREADABLE = UNREADABLE + (
    b"2026-10-14,15:10:00,WIDGETOIL 19 NOV 5000 CALL,SELL,INTRADAY,MCX,Commodity,100,,,Traded\n"
)
# The block's three rows each appear twice (3 possible duplicates), plus one row with no
# price (1 unreadable).
BOTH = (DUPES / "duplicated_block.csv").read_bytes() + (
    b"2026-10-15,15:00:00,WIDGETOIL 19 NOV 5000 CALL,BUY,INTRADAY,MCX,Commodity,100,,,Traded\n"
)
DUPLICATED = (DUPES / "duplicated_block.csv").read_bytes()

# Fyers: a NIFTY weekly call pair on 11 Nov and a SENSEX one on 12 Nov, with the broker's
# offsetting entry. A second offsetting entry, its id changed, makes 2 broker lines and 0
# unreadable rows.
NDIR = next(r for r in fixture.THIS_YEAR if r[9].startswith("NDIR"))
NDIR_2 = (*NDIR[:8], "NDIR0000002", "NDIR0000002")
F1 = [
    r
    for r in fixture.THIS_YEAR
    if r[0] == "NIFTY26N1724000CE" and r[1].startswith("11 Nov") and r[3] == "Intraday"
]
F2 = [r for r in fixture.THIS_YEAR if r[0] == "SENSEX26N1982000CE"]
ONE_BROKER_LINE = fixture.build([*F2, NDIR, *F1])
TWO_BROKER_LINES = fixture.build([*F2, NDIR, NDIR_2, *F1])

ASKS = re.compile(
    r'<h1 class="title">What we read</h1>\s*<p class="lead import__asks">(.*?)</p>', re.S
)
SET_ASIDE = re.compile(r"<dt>Rows set aside</dt>\s*<dd[^>]*>(.*?)</dd>", re.S)


def text(html: str) -> str:
    """As he reads it: tags out, entities (the apostrophe) back to characters."""
    return unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)).strip())


def check(client, engine) -> str:
    return client.get(f"/imports/{the_import(engine)}").text


def first_line(page: str) -> str | None:
    found = ASKS.search(page)
    return text(found.group(1)) if found else None


def set_aside(page: str) -> tuple[str, list[str]]:
    """The "Rows set aside" figure, and the line for each kind under it."""
    found = SET_ASIDE.search(page)
    assert found, "no Rows set aside on the import check"
    cell = found.group(1)
    kinds = [text(k) for k in re.findall(r'<span class="import__kind">(.*?)</span>', cell, re.S)]
    figure = text(re.sub(r'<span class="import__kind">.*?</span>', "", cell, flags=re.S))
    return figure, kinds


# ---------- gate 1: one unreadable row, no broker line ----------


def test_one_unreadable_row_is_said_as_couldnt_be_read_in_the_first_line(client, engine):
    upload(client, content=UNREADABLE)
    assert first_line(check(client, engine)) == "1 row couldn't be read."


def test_one_unreadable_row_is_counted_in_rows_set_aside_with_its_kind_under_it(client, engine):
    upload(client, content=UNREADABLE)
    assert set_aside(check(client, engine)) == ("1 row", ["1 couldn't be read"])


def test_two_unreadable_rows_are_said_and_counted(client, engine):
    upload(client, content=TWO_UNREADABLE)
    page = check(client, engine)
    assert first_line(page) == "2 rows couldn't be read."
    assert set_aside(page) == ("2 rows", ["2 couldn't be read"])


# ---------- gate 2: two broker lines, no unreadable row ----------


def test_two_broker_lines_ask_nothing_so_there_is_no_first_line(client, engine):
    assert upload(client, content=TWO_BROKER_LINES).headers["location"] == "/"
    page = check(client, engine)
    assert first_line(page) is None
    assert "import__asks" not in page


def test_two_broker_lines_are_counted_in_rows_set_aside_with_their_kind_under_it(client, engine):
    upload(client, content=TWO_BROKER_LINES)
    assert set_aside(check(client, engine)) == ("2 rows", ["2 are the broker's own lines"])


def test_one_broker_line_is_said_in_the_singular(client, engine):
    upload(client, content=ONE_BROKER_LINE)
    assert set_aside(check(client, engine)) == ("1 row", ["1 is the broker's own line"])


# ---------- the duplicates part, and a row he confirmed ----------


def test_the_duplicates_part_of_the_first_line_is_unchanged(client, engine):
    upload(client, content=BOTH)
    page = check(client, engine)
    assert first_line(page) == ("1 row couldn't be read. 3 trades may be duplicates; confirm them.")
    # Possible duplicates are kept, not set aside: only the unreadable row is.
    assert set_aside(page) == ("1 row", ["1 couldn't be read"])


def test_a_row_he_confirmed_as_a_repeat_is_its_own_kind(client, engine):
    """Confirming one group of two identical rows sets aside the second: 1 row, said in the
    words the page already uses for it ("repeat a trade already in the file")."""
    upload(client, content=DUPLICATED)
    page = check(client, engine)
    group = re.search(r'name="dup_group" value="([^"]+)"', page).group(1)
    response = client.post(
        f"/imports/{the_import(engine)}/confirm-duplicates",
        data={"dup_group": group, "csrf_token": token_for(client)},
        follow_redirects=False,
    )
    assert response.status_code == 303
    assert set_aside(check(client, engine)) == (
        "1 row",
        ["1 repeats a trade already in the file"],
    )


# ---------- what must not be on the page ----------


def test_set_aside_no_longer_names_the_unreadable_rows_in_the_first_line(client, engine):
    upload(client, content=BOTH)
    page = text(check(client, engine))
    assert "set aside: we could not read" not in page
    assert "were set aside" not in page and "was set aside" not in page
    assert "Of these, not trades" not in page


def test_a_clean_file_has_no_kind_line(client, engine):
    upload(client, content=CLEAN)
    assert set_aside(check(client, engine)) == ("0 rows", [])
