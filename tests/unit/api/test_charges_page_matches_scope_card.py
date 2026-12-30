"""Scope's "Where the money went" card (and Home) print the same Before charges and charges in
all as the charges page, to the rupee, on a record whose rounding would split them.

Both read the two figures from one place, the charges page's (``charges_view.ends``): Before
and After charges each cut once, the charges their difference. The card's result is cut once
too, and its Before charges is the result plus those charges. The page's lines are the charges
shared out, so each page still adds up to its own result.

A made-up waterfall, worked by hand before the run:

    before charges          +1,000.30   cut 1,000
    Brokerage                  80.30    cut 80, remainder .30
    GST                        39.30    cut 39, remainder .30
    charges in all            119.60
    after charges             +880.70   cut 880

    The page: Before 1,000, After 880, charges 1,000 - 880 = 120. The lines cut to 80 + 39
    = 119, a rupee short, so one moves; the remainders tie, so the earlier, Brokerage, takes
    it: 81 + 39 = 120, and 1,000 - 81 - 39 = 880.
    The card until now: charges cut alone, 119, so Before charges 880 + 119 = 999: Before a
    rupee lower and the charges a rupee lower than the page, the ticket's split.
    From one place the card prints charges 120 and Before charges 880 + 120 = 1,000.

The same record with its charges from the file, one line of 119.60: the page prints 1,000,
-120, 880 and the card charges 120.
"""

from __future__ import annotations

from decimal import Decimal as D

import pytest

from services.production.api import charges_view, home_numbers
from services.production.charges import waterfall as W

CALCULATED = (("BROKERAGE", "Brokerage", "80.30"), ("GST", "GST", "39.30"))
FROM_FILE = (("own", "Charges, from the file", "119.60"),)
RESULT = 880  # the card's result, cut once from 880.70


def _record(steps) -> W.Waterfall:
    made = tuple(W.Step(k, n, D(a), frozenset({"t1"})) for k, n, a in steps)
    return W.Waterfall(D("1000.30"), made, D("880.70"), ("t1",), 0)


@pytest.mark.parametrize(
    ("steps", "lines"), [(CALCULATED, [-81, -39]), (FROM_FILE, [-120])], ids=["rates", "file"]
)
def test_the_card_prints_the_pages_before_charges_and_charges(steps, lines):
    wf = _record(steps)
    page = charges_view.view(wf, {})
    card_charges = home_numbers.charges_of(wf)
    assert card_charges == 120
    assert RESULT + card_charges == 1000  # the card's Before charges
    assert (page["total"], page["after"]) == (120, D("880.70"))
    assert [r["stepped"] for r in page["rows"]] == lines
    # Each page's own lines still add up to its own result.
    assert 1000 + sum(r["stepped"] for r in page["rows"]) == RESULT
    assert charges_view.ends(wf) == (1000, 120, 880)
