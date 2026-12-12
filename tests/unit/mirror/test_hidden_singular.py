"""TICKET-1174: "What your tradebook has been hiding" says "1 same-day trade", not "1 same-day trades".

Two lines of the page write a book's same-day trade count beside its noun:
  - the small-books fold: "{n} same-day trades: not enough trades yet."
  - a book at the row minimum whose days cannot be split: "{n} same-day trades, on too few days
    to split into two halves."
The gate (Pawan, 5 Dec 2026, comment 17899): a book with one same-day trade reads "1 same-day
trade" on both lines; two or more read "trades" as before. No other word on the page changes.

Worked by hand, before any run. Made-up books, one trade a day, all closed the day they opened:
  BIG book:    30 trades -> at the minimum of 30, so the book is counted and the fact leaves its
                            "Not enough trades yet" state; without one counted book the page draws
                            no per-book line at all
  WIDGET book: 1 trade   -> "1 same-day trade"
  GADGET book: 2 trades  -> "2 same-day trades"
The small two are under the real minimum, so they sit in the fold (first line). The second line is only
reached by a book at the row minimum; no real book has one trade and thirty, so the minimum is
lowered to 1 for those renders, which is the one thing that puts a one-trade book on that line.
"""

from __future__ import annotations

import re

import pytest

from services.production.mirror import metrics as mx
from tests.helpers.math_of_trading import make
from tests.helpers.scope_chapters import readable
from tests.helpers.scope_facts import fact_page

BIG = make([100, -50] * 15, symbol="BIG", start_id=100)  # 30 same-day trades on 30 days
ONE = BIG + make([100], symbol="WIDGET")
TWO = BIG + make([100, -50], symbol="GADGET", start_id=10)
BOTH = ONE + make([100, -50], symbol="GADGET", start_id=10)


def _page(trips) -> str:
    html = fact_page("hidden", trips)
    assert 'data-table="hidden"' in html, (
        "the fact is in its not-enough state: no book line is drawn"
    )
    return html


def _text(trips) -> str:
    return readable(_page(trips))


def test_a_book_with_one_trade_in_the_fold_says_trade():
    text = _text(ONE)
    assert "1 same-day trade: not enough trades yet." in text, text
    assert "1 same-day trades" not in text, text


def test_a_book_with_one_trade_on_its_own_line_says_trade(monkeypatch):
    monkeypatch.setattr(mx, "BOOK_ROW_MINIMUM", 1)
    text = _text(ONE)
    assert "1 same-day trade, on too few days to split into two halves." in text, text
    assert "1 same-day trades" not in text, text


def test_two_trades_stay_trades_on_both_lines(monkeypatch):
    assert "2 same-day trades: not enough trades yet." in _text(TWO)
    monkeypatch.setattr(mx, "BOOK_ROW_MINIMUM", 1)
    assert "2 same-day trades, on too few days to split into two halves." in _text(TWO)


def test_one_book_of_each_reads_right_side_by_side():
    text = _text(BOTH)
    assert "1 same-day trade: not enough trades yet." in text, text
    assert "2 same-day trades: not enough trades yet." in text, text


@pytest.mark.parametrize("minimum", [30, 1])
def test_the_count_link_names_its_trade_in_the_singular(monkeypatch, minimum):
    """The count is a link; what a screen reader is told it opens agrees with the words beside it."""
    monkeypatch.setattr(mx, "BOOK_ROW_MINIMUM", minimum)
    html = _page(ONE)
    labels = re.findall(r'aria-label="([^"]*)"', html)
    assert "1 trade: open the trades behind it" in labels, labels
    assert "1 trades: open the trades behind it" not in labels, labels
