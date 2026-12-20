"""The busiest card says "1 trade", and chapter 2's card keeps book names whole (TICKET-1188).

Every record below is synthetic and hand-written.

Busiest card: one trade on 01 Sep and one on 03 Sep, six on 02 Sep. The normal day (the median
day) is 1, so the card says "Your normal day is 1 trade." With two on each quiet day the median
is 2, and the card stays plural.

Chapter 2's card: four books with long names, 30 same-day trades each. The card's table sits
inside the card's link, where no focusable scroll box may go, so each book's name gets a row of
its own across the whole table, above its figures. A name then wraps at its spaces, over the
table's full width, and never has to break mid-word in a narrow first column.
"""

from __future__ import annotations

import re
from pathlib import Path

from tests.helpers.chapter_three_describes import one_day
from tests.helpers.math_of_trading import make
from tests.helpers.scope_chapters import chapter_page, readable

# ---------- Busiest card: "1 trade", singular ----------


def busiest_record(quiet: int) -> list:
    return (
        one_day([10] * quiet, "2026-09-01")
        + one_day([50, -300, -100, 200, -70, 1000], "2026-09-02")
        + one_day([10] * quiet, "2026-09-03")
    )


def test_a_normal_day_of_one_trade_is_written_singular_on_the_busiest_card():
    page = readable(chapter_page(3, busiest_record(1)))
    assert "Your normal day is 1 trade. Your busiest was 02 Sep 2026, at 6 — 6.00× that." in page
    assert "1 trades" not in page


def test_a_normal_day_of_two_trades_stays_plural_on_the_busiest_card():
    page = readable(chapter_page(3, busiest_record(2)))
    assert "Your normal day is 2 trades. Your busiest was 02 Sep 2026, at 6 — 3.00× that." in page


# ---------- Chapter 2's card: book names on their own row ----------

NETS = [20] * 6 + [60] * 3 + [120] * 2 + [480] + [-30] * 9 + [-50] * 8 + [-1130]
LONG = ["CRUDEOIL", "NIFTY BANK", "NIFTY MIDCAP SELECT", "NIFTYNXT50"]


def long_names() -> list:
    trips = []
    for i, symbol in enumerate(LONG):
        trips += make(NETS, symbol=symbol, start_id=i * 100)
    trips += make([100] * 2, symbol="SMALL", start_id=900)  # under the minimum: the one line
    return trips


def card_link(page: str) -> str:
    """Chapter 2's math card: the link that holds the book table."""
    links = re.findall(r'<a class="story-card[^"]*" href="[^"]*">.*?</a>', page, re.DOTALL)
    found = [a for a in links if 'class="table math__table table--card"' in a]
    assert len(found) == 1
    return found[0]


def body_rows(card: str) -> list[str]:
    table = re.search(r"<tbody>(.*?)</tbody>", card, re.DOTALL)[1]
    return re.findall(r"<tr[^>]*>.*?</tr>", table, re.DOTALL)


def test_each_book_name_on_the_card_has_a_row_of_its_own_across_the_table():
    rows = body_rows(card_link(chapter_page(2, long_names())))
    for name in (
        "Crude options",
        "NIFTY BANK options",
        "NIFTY MIDCAP SELECT options",
        "NIFTYNXT50 options",
    ):
        own = [r for r in rows if name in readable(r)]
        assert len(own) == 1, name
        cells = re.findall(r"<td([^>]*)>(.*?)</td>", own[0], re.DOTALL)
        assert len(cells) == 1, (name, own[0])  # the name alone, no figure beside it
        assert 'colspan="5"' in cells[0][0], (name, own[0])  # as wide as the whole table
        assert "table__text" in cells[0][0]
    # the book under the minimum has no row of its own: it is in the one line (TICKET-1230)
    assert not [r for r in rows if "SMALL options" in readable(r)]
    assert [readable(r) for r in rows].count("1 smaller book, under 30 same-day trades") == 1


def test_each_name_row_is_followed_by_its_figures_with_no_name_in_their_row():
    rows = body_rows(card_link(chapter_page(2, long_names())))
    assert len(rows) == 9  # four books, a name row and a figures row each, and the one line
    for name_row, figures in zip(rows[:-1:2], rows[1::2], strict=True):
        assert "options" in readable(name_row)
        assert "options" not in readable(figures)
        first = re.search(r"<td[^>]*>(.*?)</td>", figures, re.DOTALL)[1]
        assert readable(first) == ""
        assert "data-state=" in figures


def test_the_cards_figures_are_unchanged():
    rows = body_rows(card_link(chapter_page(2, long_names())))

    def cells(row):
        return [readable(c) for c in re.findall(r"<td[^>]*>(.*?)</td>", row, re.DOTALL)]

    assert cells(rows[1]) == ["", "30", "40 of 100", "54 of 100", "₹150+₹65"]
    assert cells(rows[8]) == ["1 smaller book, under 30 same-day trades"]


def test_the_card_holds_no_scroll_box_or_focusable_element_inside_its_link():
    card = card_link(chapter_page(2, long_names()))
    assert "table-scroll" not in card
    assert "tabindex" not in card


def test_a_name_and_its_figures_read_as_one_row_with_no_rule_between_them():
    rows = body_rows(card_link(chapter_page(2, long_names())))
    assert all('class="table__text math__card-book" colspan="5"' in r for r in rows[:-1:2])
    css = (Path(__file__).parents[3] / "services/production/api/static/css/app.css").read_text()
    assert ".table--card td.math__card-book { border-bottom: 0; padding-bottom: 0; }" in css
