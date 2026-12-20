"""TICKET-1299: three labels on the clock page's hour rows: "Largest detractor", "Detractor" and
"Top contributor" (renamed by hand from "Biggest leak", "Drain" and "Your best window" on the
desk-terms ticket, comment 18608, signed in 18609).

rikk's founder ruling of 18 Dec (1284, comment 18542) reverses the verdict-word line for these
three labels by name, and 821's "never your best hour" headline rule for this one place. The words
and where they show are D9-signed on the ticket (comment 18565, signed in 18566). Each label sits
on one hour row of a book's clock, inside that hour's link to its trades. An hour under the page's
minimum of 30 same-day trades gets no label.

Worked by hand from the clock_by_book.json fixture, from its own docstring in
test_clock_by_book.py, never from program output:

  WIDGETOIL options, hours with 30 or more trades:
    19:00  30 trades    +700   -> the largest gain       -> "Top contributor"
    20:00  40 trades  -5,500   -> the largest loss       -> "Largest detractor"
    21:00  30 trades  -4,500   -> another counted loss   -> "Detractor"
    18:00  29 trades  -4,700   -> under 30: no label, though it lost more than 21:00
    22:00   3 trades    +150   -> under 30: no label
  WIDGETIDX options:
    10:00  30 trades  +3,000   -> "Top contributor"
    09:00 (4) and 18:00 (29)   -> under 30: no label; no counted loss, so no leak and no drain
  WIDGETGOLD options: 11:00, 2 trades -> no label
"""

from __future__ import annotations

import json
import re
from decimal import Decimal
from pathlib import Path

import pytest

from services.production.api import scope_facts as SF
from services.production.mirror import metrics as mx
from services.shared.schemas import scope_v1 as s
from tests.helpers import no_claims as NC
from tests.helpers.scope_facts import fact_page

try:
    from services.production.mirror import hour_labels as HL
except ImportError:  # before the build: every test fails on the assertion below
    HL = None  # type: ignore[assignment]


@pytest.fixture(autouse=True)
def _built():
    assert HL is not None, "services.production.mirror.hour_labels does not exist yet"
    assert hasattr(NC, "ALLOWED_VERDICT_LABELS"), "no_claims has no allowed-label list yet"


TRIPS = mx.load_trips(
    json.loads(Path("tests/fixtures/mirror_contract/clock_by_book.json").read_text())
)
OIL, IDX, GOLD = "WIDGETOIL options", "WIDGETIDX options", "WIDGETGOLD options"
CTX = SF.record_context(TRIPS)

# The signed words, typed from comment 18608 (signed in 18609), which renamed 18565's.
LEAK, DRAIN, BEST = "Largest detractor", "Detractor", "Top contributor"

EXPECTED = {
    OIL: {19: BEST, 20: LEAK, 21: DRAIN},
    IDX: {10: BEST},
    GOLD: {},
}


def clock(book: str) -> mx.BookClock:
    return next(c for c in CTX["clocks"] if c.book == book)


# ---------- gate 1: each label's rule, on the hand-worked fixture ----------


def test_the_words_are_the_signed_words():
    assert (HL.LARGEST_DETRACTOR, HL.DETRACTOR, HL.TOP_CONTRIBUTOR) == (LEAK, DRAIN, BEST)


@pytest.mark.parametrize("book", [OIL, IDX, GOLD])
def test_each_books_hours_carry_the_labels_worked_by_hand(book):
    assert HL.hour_labels(clock(book).hours) == EXPECTED[book]


FEW = s.ResultState.INSUFFICIENT_SAMPLE


def test_a_tie_goes_to_the_hour_with_more_trades_then_the_earlier():
    hours = [
        mx.ClockHour(9, Decimal(-500), 30, Decimal(-500) / 30, False, None, FEW),
        mx.ClockHour(10, Decimal(-500), 31, Decimal(-500) / 31, False, None, FEW),
        mx.ClockHour(11, Decimal(800), 30, Decimal(800) / 30, False, None, FEW),
        mx.ClockHour(12, Decimal(800), 30, Decimal(800) / 30, False, None, FEW),
    ]
    assert HL.hour_labels(hours) == {10: LEAK, 9: DRAIN, 11: BEST}


def test_an_hour_at_zero_is_neither_a_loss_nor_a_gain():
    hours = [mx.ClockHour(9, Decimal(0), 30, Decimal(0), False, None, FEW)]
    assert HL.hour_labels(hours) == {}


# ---------- gate 2: no label under the page's minimum ----------


def test_an_hour_under_the_minimum_gets_no_label_however_large():
    eighteen = next(h for h in clock(OIL).hours if h.hour == 18)
    assert eighteen.trips == 29 and eighteen.net == Decimal(-4700)
    assert 18 not in HL.hour_labels(clock(OIL).hours)
    assert HL.MINIMUM == mx.CLOCK_MINIMUM_TRADES == 30


# ---------- gate 3: each label opens the trades behind its hour ----------

PAGE = fact_page("clock", TRIPS)


def _row(book: str, hour: int) -> str:
    """The table row for one hour of one book, as the page renders it."""
    section = PAGE.split(f'aria-label="{book}"', 1)[1].split("</section>", 1)[0]
    rows = re.findall(r"<tr>.*?</tr>", section, flags=re.S)
    return next(r for r in rows if f">{hour:02d}:00" in r)


@pytest.mark.parametrize(
    "book,hour,label", [(OIL, 19, BEST), (OIL, 20, LEAK), (OIL, 21, DRAIN), (IDX, 10, BEST)]
)
def test_the_label_sits_inside_the_hours_link_to_its_trades(book, hour, label):
    row = _row(book, hour)
    link = re.search(r'<a href="([^"]+)">(.*?)</a>', row, flags=re.S)
    assert link is not None, row
    assert label in link.group(2)
    assert f"hour={hour}" in link.group(1)


def test_no_other_hour_row_carries_a_label():
    labelled = {(b, h) for b, hours in EXPECTED.items() for h in hours}
    for c in CTX["clocks"]:
        for h in c.hours:
            if (c.book, h.hour) in labelled:
                continue
            row = _row(c.book, h.hour)
            for word in (LEAK, DRAIN, BEST):
                assert word not in row, (c.book, h.hour, word)


def test_each_label_shows_once_per_hour_and_nowhere_else_on_the_page():
    text = re.sub(r"<[^>]+>", " ", PAGE)
    assert text.count(LEAK) == 1
    assert text.count(DRAIN) == 1
    assert text.count(BEST) == 2


# ---------- gate 4: allowed by name only; every other verdict word stays refused ----------


def test_the_three_labels_are_the_only_verdict_words_allowed_and_only_here():
    assert set(NC.ALLOWED_VERDICT_LABELS) == {LEAK, DRAIN, BEST}
    assert all(place == "scope/_clock_book.html" for place in NC.ALLOWED_VERDICT_LABELS.values())


@pytest.mark.parametrize(
    "sentence",
    ["Your worst window was 10:00.", "Your weak spot is Mondays.", "This book is bleeding."],
)
def test_another_verdict_word_is_still_refused(sentence):
    assert NC.verdict_words_in(sentence) != []


def test_the_allowed_labels_pass_only_as_the_whole_label():
    assert NC.verdict_words_in("Largest detractor", allowed=True) == []
    assert NC.verdict_words_in("a detractor in the morning", allowed=True) != []


def test_the_label_strings_live_in_one_module_and_no_template_spells_a_verdict_word():
    root = Path("services/production")
    for path in sorted(root.rglob("*.py")):
        if path.as_posix().endswith("mirror/hour_labels.py"):
            continue
        source = path.read_text(encoding="utf-8")
        for word in (LEAK, BEST):
            assert word not in source, (path.as_posix(), word)
    for path in sorted((root / "api" / "templates").rglob("*.html")):
        assert NC.verdict_words_in(path.read_text(encoding="utf-8")) == [], path.as_posix()
