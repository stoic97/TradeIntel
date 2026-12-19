"""TICKET-1299: the clock's three hour labels use P&L attribution terms.

On the desk-terms ticket (comment 18608, signed in 18609) the three labels became "Largest
detractor" (the counted hour with the largest net loss), "Detractor" (every other counted hour below
zero) and "Top contributor" (the counted hour with the largest net gain). The rules are unchanged.
The guard allows only these three, by name; the old three are refused again like any verdict word.
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from services.production.mirror import metrics as mx
from services.shared.schemas import scope_v1 as s
from tests.helpers import no_claims as NC

try:
    from services.production.mirror import hour_labels as HL
except ImportError:
    HL = None  # type: ignore[assignment]

# The signed words, typed from comment 18608 (signed in 18609).
LARGEST, DETRACTOR, TOP = "Largest detractor", "Detractor", "Top contributor"
OLD = ("Biggest leak", "Drain", "Your best window")


def test_the_labels_are_the_desk_terms():
    assert HL is not None
    assert (HL.LARGEST_DETRACTOR, HL.DETRACTOR, HL.TOP_CONTRIBUTOR) == (LARGEST, DETRACTOR, TOP)


def test_the_rules_are_unchanged_on_a_hand_worked_clock():
    # Four counted hours (30 trades each): 09:00 -100, 10:00 -400, 11:00 +250, 12:00 +50.
    # Largest net loss: 10:00. The other loss: 09:00. Largest gain: 11:00. 12:00: no label.
    few = s.ResultState.INSUFFICIENT_SAMPLE
    hours = [
        mx.ClockHour(h, Decimal(n), 30, Decimal(n) / 30, False, None, few)
        for h, n in ((9, "-100"), (10, "-400"), (11, "250"), (12, "50"))
    ]
    assert HL.hour_labels(hours) == {10: LARGEST, 9: DETRACTOR, 11: TOP}


def test_only_the_new_labels_are_allowed_and_only_on_the_clock():
    assert set(NC.ALLOWED_VERDICT_LABELS) == {LARGEST, DETRACTOR, TOP}
    assert all(place == "scope/_clock_book.html" for place in NC.ALLOWED_VERDICT_LABELS.values())


@pytest.mark.parametrize("old", OLD)
def test_the_old_labels_are_refused_again(old):
    assert NC.verdict_words_in(old, allowed=True) != []


def test_the_desk_words_are_refused_outside_their_label():
    assert NC.verdict_words_in("Largest detractor", allowed=True) == []
    assert NC.verdict_words_in("This book is a detractor.") != []
    assert NC.verdict_words_in("Your top contributor was Monday.") != []
