"""A fact in a state draws no empty evidence section, and no blank busiest day [TICKET-1173].

A record whose every position was held past the day has no same-day trade, so facts
that read same-day trades say "not enough trades yet" or "not in your file". The state
box stays (a fact in a state is never hidden); what must not appear is "The trades
behind this ... 0 trades" under it, or "Every trade on , in every book".
The record is made up from the contract fixture's four positions held past the day.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from services.production.api import scope_facts as SF
from services.production.api import scope_map as S
from services.production.mirror import metrics as mx
from tests.helpers.scope_chapters import IMP, readable
from tests.helpers.scope_facts import fact_page

HELD_IDS = {"h03", "h06", "h09", "h11"}
ALL_HELD = [
    t
    for t in mx.load_trips(
        json.loads(Path("tests/fixtures/mirror_contract/held_past_day.json").read_text())
    )
    if t.trip_id in HELD_IDS
]
KEYS = [f.key for c in S.CHAPTERS for f in c.facts]  # "share" has no page of its own
EVIDENCE = re.compile(r'<section class="evidence".*?</section>', re.DOTALL)
EMPTY_COUNT = re.compile(r"(?<![\d,])0 trades\b")
THIN = re.compile(r"\d+ (?:losing )?trades? measured[^.;]*; this needs \d+")


def test_the_record_has_no_same_day_trade():
    assert len(ALL_HELD) == 4
    assert not mx.same_day_trips(ALL_HELD)


@pytest.mark.parametrize("key", KEYS)
def test_no_fact_page_draws_an_evidence_section_with_no_trades(key):
    """Gate line 3's "0 trades" is read as the evidence section's count: a state box's own
    "0 trades measured; this needs 30" stays (handoff 4), and so do true counts of 0
    elsewhere, such as the unread page's refused-trades row."""
    for section in EVIDENCE.findall(fact_page(key, ALL_HELD)):
        text = readable(section)
        if "The trades behind this" in text:
            assert not EMPTY_COUNT.search(text), text


@pytest.mark.parametrize("key", KEYS)
def test_no_fact_page_prints_a_blank_day(key):
    assert "on ," not in readable(fact_page(key, ALL_HELD))


@pytest.mark.parametrize("key", ["after", "after-close"])
def test_the_state_box_sentence_is_not_said_while_the_fact_is_unworked(key):
    """This record has no stored readings, so the fact is unworked: the minimum is not its reason."""
    page = readable(fact_page(key, ALL_HELD))
    assert not THIN.search(page)
    assert "Not worked out yet" in page


@pytest.mark.parametrize("key", KEYS)
def test_a_state_with_no_trade_behind_it_draws_no_evidence_section(key):
    f = SF.facts(SF.record_context(ALL_HELD), IMP)[key]
    page = fact_page(key, ALL_HELD)
    if f["state"] and not f["trade_count"]:
        assert "The trades behind this" not in readable(page)


def test_the_state_box_stays_on_the_busiest_page():
    assert SF.facts(SF.record_context(ALL_HELD), IMP)["busiest"]["state"] == "not-enough"
    page = fact_page("busiest", ALL_HELD)
    assert "result-state--not-enough" in page
    assert "Not enough trades yet" in readable(page)


def test_the_busiest_day_line_is_drawn_only_with_a_busiest_day():
    page = readable(fact_page("busiest", ALL_HELD))
    assert "Every trade on" not in page
