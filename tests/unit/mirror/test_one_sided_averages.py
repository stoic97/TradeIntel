"""TICKET-1448: a side with at least one trade shows its average; a side with none shows none.

Figures that need both sides (win size vs loss size, the break-even) stay hidden until both
exist. Ruled on TICKET-1371, comment 19227.

Every record here is made up, and every expected value worked by hand:
  WON    30 winners: 15 of 100 and 15 of 200. Average win 4,500 / 30 = 150.
  LOST   30 losers: 15 of -40 and 15 of -60. Average loss 1,500 / 30 = 50.
  LEVEL  30 trades of 0. Neither side.
  BOTH   WON then LOST: average win 150, loss 50, ratio 3.0, break-even 50 / 200 = 25%.
"""

from __future__ import annotations

import re
from decimal import Decimal
from html import unescape

import pytest

from services.production.api import charges_view as cv
from services.production.api import home_numbers as hn
from services.production.api import home_progress as hp
from services.production.api import numbers, process
from services.production.api import scope_facts as sf
from services.production.api import scope_map as sm
from services.production.charges import waterfall as W
from services.production.mirror import metrics as mx
from tests.helpers.math_of_trading import make, only_book
from tests.helpers.scope_chapters import chapter_page
from tests.helpers.scope_facts import fact_page

D = Decimal
WON_NETS = [100] * 15 + [200] * 15
LOST_NETS = [-40] * 15 + [-60] * 15
WON = make(WON_NETS)
LOST = make(LOST_NETS)
LEVEL = make([0] * 30)
BOTH = make(WON_NETS + LOST_NETS)

# record -> (average win, average loss as a positive figure)
SIDES = {
    "won": (WON, D(150), None),
    "lost": (LOST, None, D(50)),
    "level": (LEVEL, None, None),
    "both": (BOTH, D(150), D(50)),
}


def _waterfall(trips):
    return W.build(
        [
            W.TripCharge(
                trip_id=t.trip_id,
                trading_day=t.trading_day,
                gross=t.net + 1,
                source="tradebook",
                components={"own": D(1)},
            )
            for t in trips
        ],
        trips,
    )


def _tiles(trips) -> dict:
    shown = hn.numbers(trips, sm.trade_nets(trips), _waterfall(trips), gross_only=False)
    return {t["label"]: None if t["fig"] is None else t["fig"].value for t in shown["performance"]}


def _text(html: str) -> str:
    html = re.sub(r"<(script|style|svg)\b.*?</\1>", " ", html, flags=re.S)
    return " ".join(unescape(re.sub(r"<[^>]+>", " ", html)).split())


def _sizes_tables(page: str) -> str:
    """Every book's table of averages on the fact page."""
    return " ".join(map(_text, re.findall(r'data-table="sizes".*?</table>', page, re.DOTALL)))


@pytest.mark.parametrize("name", SIDES)
def test_each_side_has_its_average_on_its_own(name):
    trips, win, loss = SIDES[name]
    be = mx.break_even(trips)
    assert (be.average_winner, be.average_loser) == (win, loss)
    assert be.percent == (D(25) if name == "both" else None)


@pytest.mark.parametrize("name", SIDES)
def test_homes_tiles_show_the_side_that_has_trades(name):
    trips, win, loss = SIDES[name]
    tiles = _tiles(trips)
    assert tiles["Average win"] == win
    assert tiles["Average loss"] == (None if loss is None else -loss)
    assert tiles["Win/loss ratio"] == (D("3.0") if name == "both" else None)
    assert tiles["Needed to break even"] == (D(25) if name == "both" else None)


@pytest.mark.parametrize("name", SIDES)
def test_homes_progress_and_the_numbers_page_agree_with_the_tiles(name):
    trips, win, loss = SIDES[name]
    kpis = hp.kpis(trips)
    assert (kpis["winner"], kpis["loser"]) == (win, loss)
    assert kpis["ratio"] == (D("3.0") if name == "both" else None)
    assert kpis["even"] == (D(25) if name == "both" else None)
    tiles = numbers.build(trips, {}, gross=False)["tiles"]
    assert tiles["winner"]["value"] == win
    assert tiles["loser"]["value"] == (None if loss is None else -loss)


@pytest.mark.parametrize("name", SIDES)
def test_the_book_row_agrees_with_homes_tiles(name):
    trips, win, loss = SIDES[name]
    row = only_book(trips).whole
    assert (row.average_winner, row.average_loser) == (win, loss)
    assert (row.break_even_percent is None) == (name != "both")
    assert (row.winner_needed is None) == (name != "both")


def test_a_book_with_one_side_prints_that_average_on_the_fact_page():
    # Two books: WIDGET only won, GADGET only lost, so the record has both sides.
    trips = WON + make(LOST_NETS, symbol="GADGET")
    table = _sizes_tables(fact_page("math", trips))
    assert "2025 Winners ₹150" in table and "2025 Losers — —" in table, table
    assert "2025 Winners — —" in table and "2025 Losers ₹50" in table, table


@pytest.mark.parametrize("name", ["won", "lost"])
def test_a_one_sided_records_fact_page_prints_no_average(name):
    # The page needs a winner and a loser at all, and says "not enough" until it has both.
    page = fact_page("math", SIDES[name][0])
    assert 'data-table="sizes"' not in page and "average winner" not in _text(page).lower()


@pytest.mark.parametrize("name", SIDES)
def test_the_fact_page_and_the_card_say_the_two_sizes_only_with_both(name):
    trips = SIDES[name][0]
    chapter = sm.chapter_of("math")[0].number
    for page in (_text(fact_page("math", trips)), _text(chapter_page(chapter, trips))):
        said = "Your average winner was ₹150 and your average loser ₹50." in page
        assert said == (name == "both")
        if name != "both":
            assert "Your average winner was" not in page
            assert "you break even at" not in page


def test_the_charges_line_says_the_average_winner_without_a_loser():
    view = cv.view(_waterfall(WON), sf.record_context(WON, _waterfall(WON)))
    assert view["jolt"]["winner"] == D(150)


def test_winners_and_no_losses_is_not_called_no_winners():
    line = process._small_losses(WON)
    said = "".join(str(getattr(p, "shown", p)) for p in line.parts)
    assert "No winners" not in said, said
