"""Chapter 2's card draws the books under the minimum as one line (TICKET-1230).

The wins-and-losses page already folds them. The card says the same words on one plain row, and
the card's one link opens that page with the fold open. Both split the books by the same rule:
a book's same-day trades, level ones included, against the minimum.

Every record below is made up. The pages are read through the routes.
"""

from __future__ import annotations

import re
from html import unescape

import pytest

from services.production.api import routes_mirror as RM
from services.production.mirror import metrics as mx
from tests.helpers.form_token import token_for
from tests.helpers.math_of_trading import make
from tests.helpers.scope_chapters import readable

FOLD = '<details class="books-fold">'
OPENED = '<details class="books-fold" id="small-books" open>'
PLAIN_HREF = "/mirror/fact/math?enter=lens"


def book(symbol: str, trades: int) -> list:
    return make(([100, -50] * trades)[:trades], symbol=symbol)


SMALL = {"ALPHA": 29, "BRAVO": 7, "CHARLIE": 4, "DELTA": 3, "ECHO": 2, "FOXTROT": 1}
BIG = book("WIDGET", 30)
# 32 trades, 27 of them won or lost: not folded, and no rate either
LEVEL = make([100] * 14 + [-100] * 13 + [0] * 5, symbol="LEVEL")
RECORD = BIG + LEVEL + [t for symbol, n in SMALL.items() for t in book(symbol, n)]
NAMES = [f"{symbol} options" for symbol in SMALL]


@pytest.fixture()
def read(client, monkeypatch):
    """Point the report's routes at a made-up record, and read a page."""
    client.post("/upload/demo", data={"csrf_token": token_for(client)})
    real = RM.loader.load_for

    def of(trips: list):
        monkeypatch.setattr(
            RM.loader, "load_for", lambda sess, trader, *a: (trips, real(sess, trader)[1])
        )

        def get(url: str) -> str:
            response = client.get(url)
            assert response.status_code == 200, url
            return response.text

        return get

    return of


def card(chapter: str) -> str:
    """The one link on chapter 2 that holds the book table."""
    links = re.findall(r'<a class="story-card[^"]*" href="[^"]*">.*?</a>', chapter, re.DOTALL)
    found = [a for a in links if 'data-table="books"' in a]
    assert len(found) == 1
    return found[0]


def href(link: str) -> str:
    return unescape(re.search(r'href="([^"]*)"', link)[1])


def rows(html: str, table: str) -> list[str]:
    body = re.search(rf'data-table="{table}".*?<tbody>(.*?)</tbody>', html, re.DOTALL)
    return re.findall(r"<tr[^>]*>.*?</tr>", body[1], re.DOTALL) if body else []


def cells(row: str) -> list[str]:
    return [readable(c) for c in re.findall(r"<td[^>]*>(.*?)</td>", row, re.DOTALL)]


def lines(link: str) -> list[str]:
    return [r for r in rows(link, "books") if "smaller book" in r]


def summary(page: str) -> str:
    found = re.findall(r"<summary[^>]*>(.*?)</summary>", page, re.DOTALL)
    [fold] = [s for s in found if "smaller book" in s]
    return readable(fold)


def test_six_small_books_are_one_line_and_no_row_each(read):
    link = card(read(RECORD)("/mirror/chapter/2"))
    assert len(lines(link)) == 1
    assert cells(lines(link)[0]) == ["6 smaller books, under 30 same-day trades each"]
    for name in NAMES:
        assert name not in readable(link), name


def test_the_line_is_plain_text_and_the_card_is_one_link(read):
    link = card(read(RECORD)("/mirror/chapter/2"))
    assert len(lines(link)) == 1
    for focusable in ("<a ", "<details", "<summary", "<button", "tabindex"):
        assert focusable not in link[1:], focusable
    assert href(link) == f"{PLAIN_HREF}&books=open#small-books"


def test_the_card_and_the_page_fold_the_same_books(read):
    get = read(RECORD)
    link, page = card(get("/mirror/chapter/2")), get("/mirror/fact/math")
    on_card = [c[0] for c in map(cells, rows(link, "books")) if len(c) == 1 and "options" in c[0]]
    shown = [cells(r)[0] for r in rows(page, "books")]
    folded = [cells(r)[0] for r in rows(page, "small-books")]
    assert on_card == shown
    assert sorted(folded) == sorted(NAMES)
    assert [cells(r)[0] for r in lines(link)] == [summary(page)]
    assert summary(page).split()[0] == str(len(folded))


def test_thirty_trades_with_under_thirty_won_or_lost_keep_their_own_row(read):
    get = read(RECORD)
    link, page = card(get("/mirror/chapter/2")), get("/mirror/fact/math")
    card_rows = [cells(r) for r in rows(link, "books")]
    at = card_rows.index(["LEVEL options"])
    assert card_rows[at + 1] == ["", "32", "not enough trades to say"]
    assert ["LEVEL options", "32", "not enough trades to say"] in map(cells, rows(page, "books"))


def test_the_cards_link_opens_the_page_at_its_fold(read):
    get = read(RECORD)
    link = href(card(get("/mirror/chapter/2")))
    assert "books=open" in link
    opened = get(link.split("#")[0])
    assert opened.count(OPENED) == 1 and link.endswith("#small-books")
    has = {cells(r)[0]: cells(r)[1:] for r in rows(opened, "small-books")}
    assert has == {f"{s} options": [str(n), "not enough trades to say"] for s, n in SMALL.items()}
    assert "under 30 same-day trades each" in summary(opened)


def test_without_the_parameter_the_fold_is_closed_and_nothing_else_differs(read):
    get = read(RECORD)
    closed = get("/mirror/fact/math?enter=lens")
    assert FOLD in closed and 'id="small-books"' not in closed
    opened = get("/mirror/fact/math?enter=lens&books=open")
    assert opened.replace(OPENED, FOLD) == closed


def test_every_small_books_trades_still_open(read):
    get = read(RECORD)
    for symbol, n in SMALL.items():
        listed = get(f"/mirror/fact/math/trades?book={symbol}+options")
        assert listed.count('<article class="trade">') == n, symbol


def test_with_no_small_book_the_card_is_as_before(read):
    link = card(read(BIG + LEVEL)("/mirror/chapter/2"))
    assert href(link) == PLAIN_HREF
    assert not lines(link)


def test_the_minimum_is_the_pages_own():
    assert mx.BOOK_ROW_MINIMUM == 30
    assert max(SMALL.values()) == mx.BOOK_ROW_MINIMUM - 1 and len(BIG) == mx.BOOK_ROW_MINIMUM
