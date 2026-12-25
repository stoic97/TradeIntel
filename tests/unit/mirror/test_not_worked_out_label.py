"""TICKET-1214: a fact whose figures aren't worked out yet says so in its label.

The founder's ruling (comment 18194 on 899, label signed under D9): a state label states the real
reason. When a fact's figures aren't worked out yet, its box reads "Not worked out yet", matching
its sentence "its figures aren't worked out yet". "Not enough trades yet" stays where there really
are too few trades, with its counts.

Three facts can be wholly unworked: the minute before you bought, after you clicked, after you
closed. Each is shown here in both states, on made-up stored readings (the shared record's 40
trades, with readings laid out below), through the box, the chapter's list row, and the dial.

    unworked   no trade has a stored reading                       -> "Not worked out yet"
    too few    10 trades measured, the other 30 have a reason     -> "Not enough trades yet"
    mixed      10 trades measured, the other 30 have no reading   -> "Not enough trades yet": the
               reason the page can't count is the 10, not the 30; the 30 are listed under it

The words are the signed ones, as literal text; nothing is read back from the code under test.
"""

from __future__ import annotations

import html
import re
from decimal import Decimal

import pytest

from tests.helpers.scope_chapters import TRIPS, chapter_page
from tests.helpers.scope_facts import fact_page

UNWORKED = "Not worked out yet"
TOO_FEW = "Not enough trades yet"
KEYS = ("before", "after", "after-close")
CHAPTER_OF = {"before": 2, "after": 2, "after-close": 3}

MEASURED = 10  # under the 30 each of these facts needs
NO_SERIES = "no price series for this market"
FLAT = (Decimal(0),) + (Decimal(3),) * 30


def _stored(rest: str) -> dict:
    """Readings for the first MEASURED trades; every other trade has a reason (``rest`` is
    "reason") or no reading at all ("none")."""
    ids = [t.trip_id for t in TRIPS]
    bars, closed = {}, {}
    for i, tid in enumerate(ids):
        if i < MEASURED:
            bars[tid] = {
                "underlying": "NIFTY",
                "reason": None,
                "path": FLAT,
                "short": False,
                "prior": {"d": 1, "x": None, "b": 1, "a": {"30": 1}},
            }
            closed[tid] = {
                "underlying": "NIFTY",
                "reason": None,
                "after_exit": FLAT,
                "took": Decimal(1),
            }
        elif rest == "reason":
            bars[tid] = {
                "underlying": "NIFTY",
                "reason": NO_SERIES,
                "path": (),
                "short": False,
                "prior": {"d": 1, "x": "no series for the underlying"},
            }
            closed[tid] = {
                "underlying": "NIFTY",
                "reason": NO_SERIES,
                "after_exit": (),
                "took": None,
            }
    return {"bars": {"trades": bars, "random": {}}, "bars_after_close": closed}


UNWORKED_RECORD = None  # no stored readings at all
TOO_FEW_RECORD = _stored("reason")
MIXED_RECORD = _stored("none")


def _tags(page: str) -> list[str]:
    """The words on each result-state tag, as a person reads them."""
    return [
        html.unescape(t).strip()
        for t in re.findall(
            r'class="result-state__tag">(?:<svg.*?</svg>)?([^<]+)<', page, flags=re.DOTALL
        )
    ]


def _row(page: str, key: str) -> str:
    """The chapter's phone-list row for a fact, as text."""
    got = re.search(
        rf'<li class="scope__list-row" data-fact="{key}".*?</li>', page, flags=re.DOTALL
    )
    assert got, f"no list row for {key}"
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", got.group(0))).split())


BLOCKS = re.compile(
    r"</?(?:p|div|li|ul|ol|section|article|h[1-6]|br|figure|figcaption|table|tr|td|th|thead|"
    r"tbody|header|footer|nav|main|aside|form|button|label|summary|details)\b[^>]*>",
    re.IGNORECASE,
)


def _plain(page: str) -> str:
    """The page as a person reads it: a block ends a line, an inline tag (a span round a number)
    adds no space."""
    return " ".join(html.unescape(re.sub(r"<[^>]+>", "", BLOCKS.sub(" ", page))).split())


# ---------- gate 1 and 3: the box of an unworked fact ----------


@pytest.mark.parametrize("key", KEYS)
def test_a_fact_with_no_figures_worked_out_says_not_worked_out_yet(key):
    page = fact_page(key, stored=UNWORKED_RECORD)
    assert _tags(page) == [UNWORKED], key
    assert TOO_FEW not in _plain(page), key
    assert "result-state--not-enough" in page, "the hatched swatch is reused: no new state colour"


def test_the_unworked_box_keeps_the_sentence_it_always_had():
    page = _plain(fact_page("before", stored=UNWORKED_RECORD))
    assert "Its figures aren't worked out yet." in page


# ---------- gate 2 and 3: the box of a fact with too few trades ----------


@pytest.mark.parametrize("key", KEYS)
@pytest.mark.parametrize("record", [TOO_FEW_RECORD, MIXED_RECORD], ids=["reasons", "mixed"])
def test_a_fact_with_too_few_trades_still_says_not_enough_trades_yet(key, record):
    page = fact_page(key, stored=record)
    assert _tags(page) == [TOO_FEW], key
    assert UNWORKED not in _plain(page).replace("its figures aren't worked out yet", ""), key
    assert "this needs 30." in _plain(page), key  # its counts


def test_the_counts_stay_with_the_too_few_state():
    assert "10 trades measured; this needs 30." in _plain(
        fact_page("before", stored=TOO_FEW_RECORD)
    )
    assert "10 trades measured in NIFTY; this needs 30." in _plain(
        fact_page("after", stored=TOO_FEW_RECORD)
    )
    assert "8 losing trades measured in NIFTY; this needs 30." in _plain(
        fact_page("after-close", stored=TOO_FEW_RECORD)
    )


def test_a_mixed_fact_lists_what_isnt_worked_out_under_the_too_few_label():
    page = _plain(fact_page("before", stored=MIXED_RECORD))
    assert "its figures aren't worked out yet (30)" in page


# ---------- the same state said short: the chapter's list rows ----------


@pytest.mark.parametrize("key", KEYS)
def test_the_list_row_of_an_unworked_fact_says_not_worked_out_yet(key):
    row = _row(chapter_page(CHAPTER_OF[key], stored=UNWORKED_RECORD), key)
    assert row.endswith(UNWORKED + "."), row
    assert TOO_FEW not in row


@pytest.mark.parametrize("key", KEYS)
def test_the_list_row_of_a_too_few_fact_says_not_enough_trades_yet(key):
    row = _row(chapter_page(CHAPTER_OF[key], stored=TOO_FEW_RECORD), key)
    assert row.endswith(TOO_FEW + "."), row
    assert UNWORKED not in row


# ---------- the card and the dial ----------


@pytest.mark.parametrize("key", KEYS)
def test_the_card_and_the_dial_say_the_same(key):
    n = CHAPTER_OF[key]
    unworked = chapter_page(n, stored=UNWORKED_RECORD)
    assert UNWORKED in _tags(unworked)
    assert "not worked" in unworked and "out yet" in unworked  # the wedge's two lines
    few = chapter_page(n, stored=TOO_FEW_RECORD)
    assert TOO_FEW in _tags(few)


def test_a_chapter_with_one_unworked_and_one_too_few_fact_keeps_each_its_own_words():
    """After you clicked has no reading at all; the minute before has too few: one chapter, two reasons."""
    stored = {
        "bars": {
            "trades": {
                t.trip_id: {
                    "underlying": "NIFTY",
                    "reason": None,
                    "path": FLAT,
                    "short": False,
                    "prior": None,
                }
                for t in TRIPS[:MEASURED]
            },
            "random": {},
        }
    }
    page = chapter_page(2, stored=stored)
    assert _row(page, "before").endswith(UNWORKED + ".")  # no stored prior-minute reading
    assert _row(page, "after").endswith(TOO_FEW + ".")  # ten measured paths
