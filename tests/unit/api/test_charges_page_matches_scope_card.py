"""The charges page prints the same Before charges and charges in all as Scope's "Where the
money went" card, to the rupee, on a record whose rounding would split them.

Both read the two figures from one place: the result after charges cut once, the charges cut
once (``home_numbers.charges_of``, as the card and Home print them), and Before charges their
sum. The charge lines are the charges shared out, so the page still adds up to its own result.

A made-up waterfall, worked by hand before the run:

    before charges          +1,000.30
    Brokerage                  80.30    cut 80, remainder .30
    GST                        39.30    cut 39, remainder .30
    charges in all            119.60    cut 119
    after charges             +880.70   cut 880

    The card: result 880, charges 119, Before charges 880 + 119 = 999.
    The page until now: Before 1,000 (cut alone), After 880, charges 1,000 - 880 = 120.
    So Before charges was a rupee higher on the page and the charges a rupee higher too,
    the ticket's split. From one place the page prints 999, 119, 880; the lines cut to
    80 + 39 = 119, so none moves: 999 - 80 - 39 = 880.

The same record with its charges from the file, one line of 119.60: the page prints 999,
-119, 880.
"""

from __future__ import annotations

from decimal import Decimal as D

import pytest

from services.production.api import charges_view
from services.production.charges import waterfall as W

CALCULATED = (("BROKERAGE", "Brokerage", "80.30"), ("GST", "GST", "39.30"))
FROM_FILE = (("own", "Charges, from the file", "119.60"),)


def _record(steps) -> W.Waterfall:
    made = tuple(W.Step(k, n, D(a), frozenset({"t1"})) for k, n, a in steps)
    return W.Waterfall(D("1000.30"), made, D("880.70"), ("t1",), 0)


@pytest.mark.parametrize(
    ("steps", "lines"), [(CALCULATED, [-80, -39]), (FROM_FILE, [-119])], ids=["rates", "file"]
)
def test_the_page_prints_the_cards_before_charges_and_charges(steps, lines):
    got = charges_view.view(_record(steps), {})
    assert got["before"] == 999
    assert got["total"] == 119
    assert got["after"] == 880
    assert [r["stepped"] for r in got["rows"]] == lines
    # The page's own lines still add up to its own result.
    assert got["before"] + sum(r["stepped"] for r in got["rows"]) == got["after"]


def test_the_chart_titles_print_the_same_before_and_after():
    svg = str(charges_view.view(_record(CALCULATED), {})["svg"])
    assert "<title>Before charges: +₹999</title>" in svg
    assert "<title>After charges: +₹880</title>" in svg
