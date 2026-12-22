"""TICKET-1377: on a trades list the report filter at the top names the book the list shows.

The report filter reads its own choice (the cookie ``/mirror/filter`` sets); the list reads its
own ``?book=``. A link such as ``/mirror/fact/risk/trades?book=NIFTY+options`` chose the list's
book only, so the list and its Book dropdown said NIFTY options while the bar said "All · All
books". On a trades list the bar now names the list's book, and a choice in either control
leaves both on the same book. Which trades any page reads is unchanged.

Made-up file, two books over two years:

    NIFTY options      January 2024 and January 2025
    WIDGETOIL options  November 2025

By trade: 2 Jan 2024 NIFTY a loser, opened 09:30 (in its first 30 minutes); 7 Jan 2025 NIFTY a
winner, 09:30; 3 Nov 2025 WIDGETOIL a winner, opened 11:00 (MCX opens 09:00: the rest). So 2024
holds no winner and nothing opened after the first 30 minutes.
"""

from __future__ import annotations

import html
import re
from datetime import date
from decimal import Decimal
from urllib.parse import parse_qs, urlsplit

import pytest

from tests.helpers.contracts import expiry_text
from tests.helpers.read_again import HEADER, send, words

NIFTY, WIDGET = "NIFTY options", "WIDGETOIL options"
LIST = "/mirror/fact/risk/trades"

SUMMARY = re.compile(r'<summary class="report-filter__summary[^"]*">([^<]*)</summary>')
CHOICE = re.compile(
    r'<a class="report-filter__choice" href="([^"]*)"( aria-current="true")?>(.*?)</a>'
)
COUNT = re.compile(r'\s*<span class="report-filter__count">.*$', re.S)
TAG = re.compile(r"<[^>]+>")
BOOK_SELECT = re.compile(r'<select class="field__input" name="book">(.*?)</select>', re.S)
SELECTED = re.compile(r'<option value="([^"]*)" selected>')
SHOW_EVERYTHING = re.compile(r'<a\b[^>]*href="([^"]*)"[^>]*>\s*Show everything\s*</a>')


def _nifty(day: str, side: str, value: int, units: int, time: str) -> str:
    expiry = expiry_text("NSE", "NIFTY", date.fromisoformat(day))
    return (
        f"{day},{time},NIFTY {expiry} 20000 CALL,{side},INTRADAY,NSE,Derivative,{units},"
        f"{value / units:.2f},{value:.2f},Traded"
    )


def _widget(day: str, side: str, price: str, time: str) -> str:
    return (
        f"{day},{time},WIDGETOIL 19 NOV 5000 CALL,{side},INTRADAY,MCX,Commodity,100,{price},"
        f"{Decimal(price) * 100:.2f},Traded"
    )


FILE = (
    "\n".join(
        [
            HEADER,
            _nifty("2024-01-02", "BUY", 5000, 50, "09:30:00"),
            _nifty("2024-01-02", "SELL", 4500, 50, "09:40:00"),
            _nifty("2025-01-07", "BUY", 7500, 75, "09:30:00"),
            _nifty("2025-01-07", "SELL", 7800, 75, "09:40:00"),
            _widget("2025-11-03", "BUY", "10.00", "11:00:00"),
            _widget("2025-11-03", "SELL", "12.00", "11:30:00"),
        ]
    ).encode()
    + b"\n"
)


@pytest.fixture()
def reader(client):
    send(client, FILE)
    return client


def bar_says(page: str) -> str:
    (said,) = {html.unescape(s).strip() for s in SUMMARY.findall(page)}
    return said


def chips(page: str) -> dict[str, tuple[str, bool]]:
    """Each choice on the bar, by what it reads: its address and whether it is the current one."""
    out = {}
    for href, current, inner in CHOICE.findall(page):
        label = html.unescape(TAG.sub("", COUNT.sub("", inner))).strip()
        out[label] = (html.unescape(href), bool(current))
    return out


def bar_book(page: str) -> str | None:
    """The book the bar marks as chosen; None for All books."""
    (book,) = {k for k, (_h, on) in chips(page).items() if on and k not in ("All", "2024", "2025")}
    return None if book == "All books" else book


def list_book(page: str) -> str | None:
    """The book the list's own Book dropdown has selected; None when it is on All or not drawn."""
    found = BOOK_SELECT.search(page)
    if found is None:
        return None
    chosen = SELECTED.findall(found.group(1))
    return html.unescape(chosen[0]) if chosen else None


def back_to(href: str) -> tuple[str, dict[str, list[str]]]:
    """Where a bar link comes back to after /mirror/filter: the path and its query."""
    (nxt,) = parse_qs(urlsplit(href).query)["next"]
    parts = urlsplit(nxt)
    return parts.path, parse_qs(parts.query)


def test_a_list_opened_with_a_book_names_that_book_at_the_top(reader):
    page = reader.get(LIST, params={"book": NIFTY}).text
    assert list_book(page) == NIFTY
    assert bar_says(page) == f"All · {list_book(page)}"
    assert bar_book(page) == list_book(page)
    assert chips(page)["All books"][1] is False
    assert f"Showing {NIFTY} only." in words(page)


@pytest.mark.parametrize("book", [NIFTY, WIDGET])
def test_choosing_a_book_in_the_list_changes_the_bar(reader, book):
    # The list's form is a GET: choosing in its dropdown opens the list with ?book=.
    page = reader.get(LIST, params={"book": book, "year": "2025"}).text
    assert list_book(page) == book
    assert bar_book(page) == book
    assert bar_says(page).endswith(f" · {book}")


def test_choosing_a_book_on_the_bar_changes_the_list(reader):
    page = reader.get(LIST, params={"book": NIFTY, "year": "2025", "sort": "oldest"}).text
    href, _on = chips(page)[WIDGET]
    path, query = back_to(href)
    assert path == LIST
    assert "book" not in query  # the bar's book is the book: the list's own is dropped
    assert query == {"year": ["2025"], "sort": ["oldest"]}  # the list's other filters kept
    after = reader.get(href).text
    assert bar_book(after) == WIDGET
    assert list_book(after) in (None, WIDGET)
    assert NIFTY not in {list_book(after), bar_book(after)}


def test_all_books_on_the_bar_clears_the_list_book_too(reader):
    page = reader.get(LIST, params={"book": NIFTY, "year": "2025"}).text
    href, _on = chips(page)["All books"]
    path, query = back_to(href)
    assert (path, query) == (LIST, {"year": ["2025"]})
    after = reader.get(href).text
    assert bar_book(after) is None
    assert list_book(after) is None


def test_a_period_on_the_bar_keeps_the_list_book_and_filters(reader):
    page = reader.get(LIST, params={"book": NIFTY, "sort": "oldest", "page": "1"}).text
    href, _on = chips(page)["2025"]
    path, query = back_to(href)
    assert (path, query) == (LIST, {"book": [NIFTY], "sort": ["oldest"]})
    after = reader.get(href).text
    assert bar_says(after) == f"2025 · {NIFTY}"
    assert list_book(after) == NIFTY


def test_show_everything_drops_the_book_and_keeps_the_other_filters(reader):
    page = reader.get(LIST, params={"book": NIFTY, "sort": "oldest"}).text
    found = {html.unescape(h) for h in SHOW_EVERYTHING.findall(page)}
    assert len(found) == 1, "the bar says the list is filtered to its book, with a way back"
    (href,) = found
    assert back_to(href) == (LIST, {"sort": ["oldest"]})
    after = reader.get(href).text
    assert bar_book(after) is None and list_book(after) is None


def test_a_list_book_is_not_remembered_on_other_pages(reader):
    # The list's book names the bar on that list only: the report's own choice is untouched, so
    # no other page reads fewer trades after a list link.
    reader.get(LIST, params={"book": NIFTY})
    assert bar_book(reader.get("/mirror").text) is None
    assert bar_book(reader.get(LIST).text) is None


# A list opened by another page's link carries that link's filters. Under a report period that
# leaves no trade of one (2024: no winner), the list can't apply it here, but Show everything
# clears the period and must come back with it, so the list then opens what the link asked for.
CARRIED = {
    "result": "winners",
    "opening": "rest",
    "line": "worst",  # a Your process line
    "fall": "deepest",
    "limit": "after",
    "rules": "governed",
}
NOT_READ = {
    "result": "sideways",
    "opening": "lunch",
    "line": "not-a-line",
    "fall": "shallow",
    "limit": "weeks",
    "rules": "kept",
    "year": "1999",
    "half": "first",  # a filter of another fact's list
}


def under_2024(client) -> None:
    client.get(
        "/mirror/filter?period=2024&book=&next=%2Fmirror",
        follow_redirects=False,
    )


def show_everything(page: str) -> str:
    found = {html.unescape(h) for h in SHOW_EVERYTHING.findall(page)}
    assert len(found) == 1, "a filtered page links Show everything once"
    (href,) = found
    return href


@pytest.mark.parametrize(("name", "value"), CARRIED.items(), ids=list(CARRIED))
def test_show_everything_keeps_a_filter_the_opening_link_chose(reader, name, value):
    under_2024(reader)
    page = reader.get(LIST, params={name: value, "page": "1"}).text
    assert back_to(show_everything(page)) == (LIST, {name: [value]})


@pytest.mark.parametrize(("name", "value"), CARRIED.items(), ids=list(CARRIED))
def test_a_period_keeps_a_filter_the_opening_link_chose(reader, name, value):
    under_2024(reader)
    page = reader.get(LIST, params={name: value}).text
    href, _on = chips(page)["2025"]
    assert back_to(href) == (LIST, {name: [value]})


def test_a_filter_the_list_never_reads_is_not_carried(reader):
    under_2024(reader)
    page = reader.get(LIST, params={**NOT_READ, "sort": "oldest"}).text
    assert back_to(show_everything(page)) == (LIST, {"sort": ["oldest"]})
    for label, (href, _on) in chips(page).items():
        assert back_to(href) == (LIST, {"sort": ["oldest"]}), label
