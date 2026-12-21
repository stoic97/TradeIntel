"""TICKET-1352: "Rows set aside" counts the same rows on the import check, the page and the card.

1327 (#469) made "Rows set aside" on the import check every row not read as a trade: the rows
that couldn't be read plus the rows Scope excluded, with one line per kind under it. The
"What we could not read" fact page and its card on chapter 4 still put that label on the
excluded rows only, a smaller count. The ruling on 1327 (comment 18714, Rikk as founder):
the follow-up "makes them count the same set". So the page and the card say "Rows set aside"
for the import check's figure, and the page says its kinds in 1327's signed words (D9,
comment 18714):

    "N couldn't be read"
    "1 is the broker's own line" / "N are the broker's own lines"
    "1 repeats a trade already in the file" / "N repeat a trade already in the file"

Every file here is made up. Each expected count is worked by hand from the file, in the
comment beside it, not read back from the code.
"""

from __future__ import annotations

import re
from html import unescape

import pytest

from scripts import make_fyers_fixture as fixture
from tests.helpers.form_token import token_for
from tests.helpers.upload import DUPES, the_import, upload

CLEAN = (DUPES / "clean.csv").read_bytes()
# One row with no price: we cannot read it. 1 unreadable, 0 excluded, so 1 set aside.
UNREADABLE = CLEAN + (
    b"2026-10-14,15:00:00,WIDGETOIL 19 NOV 5000 CALL,BUY,INTRADAY,MCX,Commodity,100,,,Traded\n"
)
# Two rows with no price: 2 unreadable, 0 excluded, so 2 set aside.
TWO_UNREADABLE = UNREADABLE + (
    b"2026-10-14,15:10:00,WIDGETOIL 19 NOV 5000 CALL,SELL,INTRADAY,MCX,Commodity,100,,,Traded\n"
)
DUPLICATED = (DUPES / "duplicated_block.csv").read_bytes()

# Fyers: a NIFTY weekly call pair on 11 Nov and a SENSEX one on 12 Nov, with the broker's
# offsetting entry: 0 unreadable, 1 broker line, so 1 set aside. A second offsetting entry,
# its id changed, makes 2 broker lines, so 2 set aside.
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

LABEL = "Rows set aside"
"""The one name, as 1327 left it on the import check."""
SET_ASIDE = re.compile(r"<dt>Rows set aside</dt>\s*<dd[^>]*>(.*?)</dd>", re.S)
KIND = re.compile(r'<span class="import__kind">(.*?)</span>', re.S)
CARD = re.compile(r'<dl class="facts-list facts-list--card">.*?</dl>', re.S)
FOOT = re.compile(r'<span class="num">([^<]*)</span> (rows?) set aside, listed')

CHECK, PAGE, CARD_ON_CHAPTER = "import check", "page", "card"


def text(html: str) -> str:
    """As he reads it: tags out, entities (the apostrophe) back to characters."""
    return unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)).strip())


def places(client, engine) -> dict[str, str]:
    """The three places the count is said, as HTML: the import check, the "What we could not
    read" fact page, and the card for it on chapter 4."""
    chapter = client.get("/mirror/chapter/4")
    assert chapter.status_code == 200
    card = [c for c in CARD.findall(chapter.text) if LABEL in c]
    assert len(card) == 1, "no card on chapter 4 says Rows set aside"
    page = client.get("/mirror/fact/unread")
    assert page.status_code == 200
    return {
        CHECK: client.get(f"/imports/{the_import(engine)}").text,
        PAGE: page.text,
        CARD_ON_CHAPTER: card[0],
    }


def set_aside(html: str) -> tuple[str, list[str]]:
    """The "Rows set aside" figure, and the line for each kind under it."""
    found = SET_ASIDE.findall(html)
    assert len(found) == 1, f"Rows set aside said {len(found)} times"
    cell = found[0]
    return text(KIND.sub("", cell)), [text(k) for k in KIND.findall(cell)]


def card_foot(client) -> str:
    """The card's foot line, as he reads it."""
    found = FOOT.search(client.get("/mirror/chapter/4").text)
    assert found, "the card has no foot line"
    return f"{text(found.group(1))} {found.group(2)} set aside, listed"


# ---------- gate 1: the page and the card count what the import check counts ----------


def test_one_unreadable_row_is_set_aside_on_the_page_and_the_card(client, engine):
    upload(client, content=UNREADABLE)
    at = places(client, engine)
    # 1 unreadable + 0 excluded = 1 row set aside, everywhere.
    assert set_aside(at[CHECK]) == ("1 row", ["1 couldn't be read"])
    assert set_aside(at[PAGE]) == ("1 row", ["1 couldn't be read"])
    assert set_aside(at[CARD_ON_CHAPTER])[0] == "1 row"


def test_two_unreadable_rows_are_set_aside_on_the_page_and_the_card(client, engine):
    upload(client, content=TWO_UNREADABLE)
    at = places(client, engine)
    # 2 unreadable + 0 excluded = 2 rows.
    assert set_aside(at[PAGE]) == ("2 rows", ["2 couldn't be read"])
    assert set_aside(at[CARD_ON_CHAPTER])[0] == "2 rows"


def test_one_broker_line_is_said_on_the_page_in_its_signed_words(client, engine):
    upload(client, content=ONE_BROKER_LINE)
    at = places(client, engine)
    # 0 unreadable + 1 broker line = 1 row.
    assert set_aside(at[PAGE]) == ("1 row", ["1 is the broker's own line"])
    assert set_aside(at[CARD_ON_CHAPTER])[0] == "1 row"


def test_two_broker_lines_are_said_on_the_page_in_their_signed_words(client, engine):
    upload(client, content=TWO_BROKER_LINES)
    # 0 unreadable + 2 broker lines = 2 rows.
    assert set_aside(places(client, engine)[PAGE]) == ("2 rows", ["2 are the broker's own lines"])


def test_a_row_he_confirmed_as_a_repeat_is_its_own_kind_on_the_page(client, engine):
    """Confirming one group of two identical rows sets aside the second: 1 row."""
    upload(client, content=DUPLICATED)
    check = client.get(f"/imports/{the_import(engine)}").text
    group = re.search(r'name="dup_group" value="([^"]+)"', check).group(1)
    response = client.post(
        f"/imports/{the_import(engine)}/confirm-duplicates",
        data={"dup_group": group, "csrf_token": token_for(client)},
        follow_redirects=False,
    )
    assert response.status_code == 303
    at = places(client, engine)
    assert set_aside(at[PAGE]) == ("1 row", ["1 repeats a trade already in the file"])
    assert set_aside(at[CARD_ON_CHAPTER])[0] == "1 row"


def test_the_cards_foot_counts_the_same_rows(client, engine):
    upload(client, content=TWO_UNREADABLE)
    # 2 unreadable + 0 excluded = 2 rows, listed on the page it opens.
    assert card_foot(client) == "2 rows set aside, listed"


def test_the_cards_foot_says_one_row_in_the_singular(client, engine):
    upload(client, content=UNREADABLE)
    assert card_foot(client) == "1 row set aside, listed"


# ---------- gate 2: one name, one count, in all three places ----------


@pytest.mark.parametrize(
    "content",
    [CLEAN, UNREADABLE, TWO_UNREADABLE, ONE_BROKER_LINE, TWO_BROKER_LINES],
    ids=["clean", "one-unreadable", "two-unreadable", "one-broker-line", "two-broker-lines"],
)
def test_rows_set_aside_is_one_name_for_one_count_in_all_three_places(client, engine, content):
    upload(client, content=content)
    at = places(client, engine)
    said = {where: set_aside(html) for where, html in at.items()}
    # The label: said once in each place, in the same words.
    for where, html in at.items():
        assert text(html).count(LABEL) == 1, where
    # The figure: the same in all three.
    assert len({figure for figure, _ in said.values()}) == 1, said
    # The kinds: the page says the import check's lines, word for word.
    assert said[PAGE][1] == said[CHECK][1]


# ---------- what must not be there ----------


def test_the_page_and_card_never_say_none_set_aside_beside_a_row_we_could_not_read(client, engine):
    """The old page read "Rows set aside 0 rows" over a row we could not read."""
    upload(client, content=UNREADABLE)
    at = places(client, engine)
    for where in (PAGE, CARD_ON_CHAPTER):
        assert "Rows set aside 0 rows" not in text(at[where]), where


def test_a_clean_file_has_no_kind_line_on_the_page(client, engine):
    upload(client, content=CLEAN)
    assert set_aside(places(client, engine)[PAGE]) == ("0 rows", [])
