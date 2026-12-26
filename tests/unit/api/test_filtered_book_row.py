"""A report filtered to one book names that book on its "Your books" row (TICKET-1116).

Scope home folds a book under NAMED_BOOK_MINIMUM (20) trades into "Other options". That is
right for the whole record, and wrong once the trader has chosen the book: the page says
"Showing 2025 only, in WIDGETOIL options." and the row under it must carry that name.

Made-up record, worked out here before any run:

* NIFTY options, 20 round trips on 20 weekdays of January 2024, each bought for 5,000 and
  sold for 5,100: +100 each, so 20 trades and +2,000 together.
* WIDGETOIL options, 2 round trips in November 2025: bought 10, sold 12 on the 3rd (+200),
  and bought 10, sold 9 on the 4th (-100), each of 100 units: 2 trades before any charges.

WIDGETOIL has 2 trades, under 20, so the whole record folds it into "Other options": that
row is 2 trades, and NIFTY's is 20. Filtered to WIDGETOIL, the row is that book's own, 2
trades, under its own name, and nothing of NIFTY's. The amount is not pinned: the page
takes charges off it, and the same two trades are the whole of "Other options" unfiltered,
so the filtered row's amount must be exactly that row's.
"""

from __future__ import annotations

import re
from urllib.parse import urlencode

from tests.helpers.read_again import HEADER, send, words

JAN_WEEKDAYS = [
    f"2024-01-{d:02d}"
    for d in (1, 2, 3, 4, 5, 8, 9, 10, 11, 12, 15, 16, 17, 18, 19, 22, 23, 24, 25, 26)
]


def _nifty(day: str, time: str, side: str, value: int) -> str:
    return (
        f"{day},{time},NIFTY 29 FEB 20000 CALL,{side},INTRADAY,NSE,Derivative,50,"
        f"{value / 50:.2f},{value:.2f},Traded"
    )


def _widget(day: str, time: str, side: str, price: str) -> str:
    return (
        f"{day},{time},WIDGETOIL 19 DEC 5000 CALL,{side},INTRADAY,MCX,Commodity,100,{price},"
        f"{int(price.split('.')[0]) * 100:.2f},Traded"
    )


RECORD = (
    "\n".join(
        [
            HEADER,
            *(
                row
                for day in JAN_WEEKDAYS
                for row in (
                    _nifty(day, "09:30:00", "BUY", 5000),
                    _nifty(day, "09:40:00", "SELL", 5100),
                )
            ),
            _widget("2025-11-03", "11:00:00", "BUY", "10.00"),
            _widget("2025-11-03", "11:30:00", "SELL", "12.00"),
            _widget("2025-11-04", "11:00:00", "BUY", "10.00"),
            _widget("2025-11-04", "11:30:00", "SELL", "9.00"),
        ]
    ).encode()
    + b"\n"
)

SMALL = "WIDGETOIL options"


def choose(client, period: str = "all", book: str = ""):
    return client.get(
        "/mirror/filter?" + urlencode({"period": period, "book": book, "next": "/mirror"}),
        follow_redirects=False,
    )


def books_row(client) -> str:
    """What the trader reads under "Your books": the chart's rows, one a book, without the
    instruments folded under "Other options". Moved by hand (rikk's ninth review of Scope home, 26 Dec 2026): home's list under the
    chart left; the chart's rows carry the same names, results and trades, in the same order."""
    page = client.get("/mirror").text
    rows = page.split('<ol class="books-chart__rows"', 1)[1].split("</ol>", 1)[0]
    return words(rows.split(">", 1)[1]).strip()


def test_filtered_to_a_small_book_the_row_carries_its_own_name(client):
    send(client, RECORD)
    choose(client, book=SMALL)
    row = books_row(client)
    assert row.startswith(SMALL), row
    assert "Other options" not in row, row


def _amount(row: str) -> str:
    """The signed rupee amount printed right after the row's name."""
    return re.match(r"(?:Other options|[A-Z]+ options) ([+−-]₹[\d,]+)", row).group(1)


def test_the_filtered_row_holds_only_that_books_figures(client):
    send(client, RECORD)
    folded = _amount(books_row(client)[books_row(client).index("Other options") :])
    choose(client, book=SMALL)
    row = books_row(client)
    assert "2 trades" in row and _amount(row) == folded, (row, folded)
    assert "NIFTY" not in row and "20 trades" not in row and "2,000" not in row, row


def test_a_year_and_a_small_book_says_what_it_shows_and_names_the_row_the_same(client):
    send(client, RECORD)
    choose(client, "2025", SMALL)
    assert "Showing 2025 only, in WIDGETOIL options." in words(client.get("/mirror").text)
    row = books_row(client)
    assert row.startswith(SMALL) and "Other options" not in row, row


def test_unfiltered_a_small_book_still_folds_into_other_options(client):
    send(client, RECORD)
    row = books_row(client)
    assert row.startswith("NIFTY options"), row
    assert re.search(r"Other options [+−-]₹[\d,]+ 2 trades", row), row
    assert SMALL not in row, row


def test_a_year_alone_does_not_unfold_a_small_book(client):
    send(client, RECORD)
    choose(client, "2025")
    row = books_row(client)
    assert row.startswith("Other options"), row
    assert SMALL not in row, row
