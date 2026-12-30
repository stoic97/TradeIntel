"""Scope's "Where the money went" card (and Home) print the same Before charges and charges in
all as the charges page, to the rupee, on a record whose rounding would split them.

Both read the two figures from one place, the charges page's (``charges_view.ends``): Before
and After charges each rounded once, half away from zero (``formatting.to_the_rupee``), the
charges their difference. The card's result is rounded once too, and its Before charges is the
result plus those charges. The page's lines are the charges shared out, so each page still adds
up to its own result.

A made-up waterfall, worked by hand before the run (re-worked for 1497's rounding; under
1490's cut toward zero these were After 880, charges 120, lines 81 + 39):

    before charges          +1,000.30   rounds to 1,000 (.30, down)
    Brokerage                  80.30    rounds to 80, remainder .30 down
    GST                        39.30    rounds to 39, remainder .30 down
    charges in all            119.60    alone would round to 120 (.60, up)
    after charges             +880.70   rounds to 881 (.70, up)

    The page: Before 1,000, After 881, charges 1,000 - 881 = 119. The lines round to 80 + 39
    = 119, which is the charges, so none moves: 1,000 - 80 - 39 = 881.
    The card rounding the charges alone would print 120, so Before charges 881 + 120 = 1,001:
    Before a rupee higher and the charges a rupee higher than the page, the ticket's split.
    From one place the card prints charges 119 and Before charges 881 + 119 = 1,000.

The same record with its charges from the file, one line of 119.60: alone it rounds to 120, a
rupee past the page's 119, so it moves the one rupee back: the page prints 1,000, -119, 881 and
the card charges 119.
"""

from __future__ import annotations

from decimal import Decimal as D

import pytest

from services.production.api import charges_view, home_numbers
from services.production.charges import waterfall as W

CALCULATED = (("BROKERAGE", "Brokerage", "80.30"), ("GST", "GST", "39.30"))
FROM_FILE = (("own", "Charges, from the file", "119.60"),)
RESULT = 881  # the card's result, rounded once from 880.70 (.70, up)


def _record(steps) -> W.Waterfall:
    made = tuple(W.Step(k, n, D(a), frozenset({"t1"})) for k, n, a in steps)
    return W.Waterfall(D("1000.30"), made, D("880.70"), ("t1",), 0)


@pytest.mark.parametrize(
    ("steps", "lines"), [(CALCULATED, [-80, -39]), (FROM_FILE, [-119])], ids=["rates", "file"]
)
def test_the_card_prints_the_pages_before_charges_and_charges(steps, lines):
    wf = _record(steps)
    page = charges_view.view(wf, {})
    card_charges = home_numbers.charges_of(wf)
    assert card_charges == 119
    assert RESULT + card_charges == 1000  # the card's Before charges
    assert (page["total"], page["after"]) == (119, D("880.70"))
    assert [r["stepped"] for r in page["rows"]] == lines
    # Each page's own lines still add up to its own result.
    assert 1000 + sum(r["stepped"] for r in page["rows"]) == RESULT
    assert charges_view.ends(wf) == (1000, 119, 881)
