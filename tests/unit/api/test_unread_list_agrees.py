"""TICKET-1420: on "What we could not read", every count under "The rows behind this" agrees
with the "Rows set aside" table at the top of the page.

Found in train 6 UAT: with one row that could not be read, the table read "Rows set aside
1 row" while the list under it opened "Every row we set aside, and why. 0 rows." (it counted
only the rows Scope excluded) and then "... Each one says why. 1 rows." The card on chapter 4
read "1 row set aside, listed" and opened that page.

The gate:
1. Every count on the page agrees with the table at its top.
2. No "1 rows": one row is "1 row".
3. The card's link counts what the page lists.
4. The import check is unchanged.

The names are 1327's (#469), as the table under "Rows set aside" says them: rows that couldn't
be read, the broker's own lines, rows that repeat a trade already in the file.

Every file here is made up. Each expected count is worked by hand from the file, in the
comment beside it, not read back from the code.
"""

from __future__ import annotations

import re
from html import unescape

from scripts import make_fyers_fixture as fixture
from services.production.ctr.adapters import table
from tests.helpers.form_token import token_for
from tests.helpers.scope_facts import fact_page
from tests.helpers.upload import DUPES, the_import, upload

CLEAN = (DUPES / "clean.csv").read_bytes()
# One row with no price: 1 couldn't be read, 0 excluded, so 1 row set aside.
UNREADABLE = CLEAN + (
    b"2026-10-14,15:00:00,WIDGETOIL 19 NOV 5000 CALL,BUY,INTRADAY,MCX,Commodity,100,,,Traded\n"
)
# Two rows with no price: 2 couldn't be read, so 2 rows set aside.
TWO_UNREADABLE = UNREADABLE + (
    b"2026-10-14,15:10:00,WIDGETOIL 19 NOV 5000 CALL,SELL,INTRADAY,MCX,Commodity,100,,,Traded\n"
)
DUPLICATED = (DUPES / "duplicated_block.csv").read_bytes()

# Fyers: two made-up call pairs and the broker's offsetting entry: 0 couldn't be read,
# 1 broker's own line, so 1 row set aside.
NDIR = next(r for r in fixture.THIS_YEAR if r[9].startswith("NDIR"))
F1 = [
    r
    for r in fixture.THIS_YEAR
    if r[0] == "NIFTY26N1724000CE" and r[1].startswith("11 Nov") and r[3] == "Intraday"
]
F2 = [r for r in fixture.THIS_YEAR if r[0] == "SENSEX26N1982000CE"]
ONE_BROKER_LINE = fixture.build([*F2, NDIR, *F1])

SET_ASIDE = re.compile(r"<dt>Rows set aside</dt>\s*<dd[^>]*>(.*?)</dd>", re.S)
KIND = re.compile(r'<span class="import__kind">(.*?)</span>', re.S)
EVIDENCE = re.compile(r'<section class="evidence".*?</section>', re.S)
CAPTION = re.compile(r'<p class="evidence__caption[^"]*">(.*?)</p>', re.S)
TABLE = re.compile(r"<table class=\"table\">.*?</table>", re.S)
FOOT = re.compile(r'<span class="num">([^<]*)</span> (rows?) set aside, listed')
COUNTED = re.compile(r"(\d+) (rows?)\.$")


def text(html: str) -> str:
    """As he reads it: tags out, entities (the apostrophe) back to characters."""
    return unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)).strip())


def table_total(page: str) -> int:
    """The figure in the table at the top, "Rows set aside N row(s)"."""
    cell = SET_ASIDE.search(page).group(1)
    return int(text(KIND.sub("", cell)).split()[0])


def kinds(page: str) -> dict[str, int]:
    """The table's line per kind under "Rows set aside": its words and its count."""
    cell = SET_ASIDE.search(page).group(1)
    out = {}
    for k in KIND.findall(cell):
        n, words = text(k).split(" ", 1)
        out[words] = int(n)
    return out


def captions(page: str) -> list[str]:
    """Each line under "The rows behind this", as he reads it."""
    return [text(c) for c in CAPTION.findall(EVIDENCE.search(page).group(0))]


def counted(caption: str) -> int:
    found = COUNTED.search(caption)
    assert found, f"no count at the end of {caption!r}"
    return int(found.group(1))


def listed(page: str) -> int:
    """Every row listed under "The rows behind this", counted one by one."""
    section = EVIDENCE.search(page).group(0)
    rows = 0
    for t in TABLE.findall(section):
        if "Row in your file" in t:
            rows += t.count("<tr><td>")
    return rows


def the_page(client) -> str:
    response = client.get("/mirror/fact/unread")
    assert response.status_code == 200
    return response.text


def card_foot(client) -> int:
    found = FOOT.search(client.get("/mirror/chapter/4").text)
    assert found, "the card has no foot line"
    return int(text(found.group(1)))


# ---------- gate 1: every count on the page agrees with the table at its top ----------


def test_one_row_we_could_not_read_is_one_row_set_aside_in_the_list_too(client, engine):
    upload(client, content=UNREADABLE)
    page = the_page(client)
    # 1 couldn't be read + 0 excluded = 1 set aside, in the table and in the list.
    assert table_total(page) == 1
    lines = captions(page)
    assert lines[0] == "Every row we set aside, and why. 1 row."
    assert "Rows we could not read. Kept, not discarded. Each one says why. 1 row." in lines
    # No line names a broker's own line or a repeat, for there are none.
    assert not any("broker" in line or "repeat" in line for line in lines)


def test_one_broker_line_is_listed_under_its_own_name(client, engine):
    upload(client, content=ONE_BROKER_LINE)
    page = the_page(client)
    # 0 couldn't be read + 1 broker's own line = 1 set aside.
    assert table_total(page) == 1
    assert kinds(page) == {"is the broker's own line": 1}
    lines = captions(page)
    assert lines[0] == "Every row we set aside, and why. 1 row."
    assert "The broker's own lines. 1 row." in lines
    assert not any(line.startswith("Rows we could not read") for line in lines)


def test_a_row_he_confirmed_as_a_repeat_is_listed_under_its_own_name(client, engine):
    """Confirming one group of two identical rows sets aside the second: 1 row, a repeat."""
    upload(client, content=DUPLICATED)
    check = client.get(f"/imports/{the_import(engine)}").text
    group = re.search(r'name="dup_group" value="([^"]+)"', check).group(1)
    response = client.post(
        f"/imports/{the_import(engine)}/confirm-duplicates",
        data={"dup_group": group, "csrf_token": token_for(client)},
        follow_redirects=False,
    )
    assert response.status_code == 303
    page = the_page(client)
    assert table_total(page) == 1
    lines = captions(page)
    assert lines[0] == "Every row we set aside, and why. 1 row."
    assert "Rows that repeat a trade already in the file. 1 row." in lines


def test_every_kind_together_each_count_matches_its_line_in_the_table():
    """Made-up rows, one of each kind: row 3 the broker's own line, row 5 a repeat he
    confirmed, row 9 a row we could not read. 1 + 1 + 1 = 3 set aside."""
    page = fact_page(
        "unread",
        unread={
            "excluded": [(3, table.NOT_A_TRADE), (5, "You told us this row repeats a trade.")],
            "rejected": [(9, "No date")],
            "refused": [],
        },
    )
    assert table_total(page) == 3
    assert kinds(page) == {
        "couldn't be read": 1,
        "is the broker's own line": 1,
        "repeats a trade already in the file": 1,
    }
    assert captions(page) == [
        "Every row we set aside, and why. 3 rows.",
        "The broker's own lines. 1 row.",
        "Rows that repeat a trade already in the file. 1 row.",
        "Rows we could not read. Kept, not discarded. Each one says why. 1 row.",
    ]
    # The rows listed, counted one by one: 3, the table's figure.
    assert listed(page) == 3


def test_the_kinds_listed_add_up_to_the_first_line():
    """Two broker's own lines and two rows we could not read: 2 + 2 = 4."""
    page = fact_page(
        "unread",
        unread={
            "excluded": [(3, table.NOT_A_TRADE), (4, table.NOT_A_TRADE)],
            "rejected": [(9, "No date"), (10, "No price")],
            "refused": [],
        },
    )
    lines = captions(page)
    assert lines[0] == "Every row we set aside, and why. 4 rows."
    assert counted(lines[0]) == table_total(page) == sum(counted(x) for x in lines[1:]) == 4
    assert listed(page) == 4


# ---------- gate 2: no "1 rows" ----------


def test_one_row_is_never_said_as_rows(client, engine):
    upload(client, content=UNREADABLE)
    assert "1 rows" not in text(the_page(client))


def test_two_rows_stay_plural(client, engine):
    upload(client, content=TWO_UNREADABLE)
    lines = captions(the_page(client))
    # 2 couldn't be read = 2 set aside.
    assert lines[0] == "Every row we set aside, and why. 2 rows."
    assert "Rows we could not read. Kept, not discarded. Each one says why. 2 rows." in lines


# ---------- gate 3: the card's link counts what the page lists ----------


def test_the_cards_link_counts_what_the_page_lists(client, engine):
    upload(client, content=UNREADABLE)
    page = the_page(client)
    # The card says 1 set aside; the page's first line says 1; one row is listed.
    assert card_foot(client) == counted(captions(page)[0]) == listed(page) == 1


# ---------- gate 4: the import check is unchanged ----------


def test_the_import_check_still_reads_as_it_did(client, engine):
    upload(client, content=UNREADABLE)
    check = text(client.get(f"/imports/{the_import(engine)}").text)
    assert "1 row couldn't be read." in check
    assert "Rows set aside 1 row 1 couldn't be read" in check
    assert "1 row we could not read" in check
    # The page's new captions are the page's, not the check's.
    assert "Every row we set aside, and why." not in check
    assert "The broker's own lines." not in check


# ---------- what must not be there ----------


def test_the_list_never_says_none_set_aside_beside_a_row_set_aside(client, engine):
    """The old list read "Every row we set aside, and why. 0 rows." over a row set aside."""
    upload(client, content=UNREADABLE)
    assert "Every row we set aside, and why. 0 rows." not in text(the_page(client))


def test_a_clean_file_says_none_set_aside_and_lists_nothing(client, engine):
    upload(client, content=CLEAN)
    page = the_page(client)
    # 0 couldn't be read + 0 excluded = 0.
    assert table_total(page) == 0
    assert captions(page) == ["Every row we set aside, and why. 0 rows."]
    assert listed(page) == 0


def test_one_trade_refused_is_one_trade():
    """The same page's refused list: one made-up refusal is "1 trade", not "1 trades"."""
    page = fact_page(
        "unread", unread={"excluded": [], "rejected": [], "refused": ["A short option"]}
    )
    assert "Every trade refused. 1 trade." in captions(page)
    assert "1 trades" not in text(page)
