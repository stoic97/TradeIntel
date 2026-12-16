"""TICKET-1215: a fact's trades page with no filter and no trades says why there are none.

The contract record (the 40 made-up trips of tests/fixtures/mirror_contract) has no stored bar
readings, so the three facts read from them (the minute before you bought, after you clicked, after
you closed) are unworked: no trade is behind them. Its trips pay no charge, so "where the money
went" is not in the file.

Gate, in the ticket's words:
1. With no filter set and no trades behind the fact, the page does not say "No trades match these
   filters". It says why there are none, in the fact's own existing words ("Its figures aren't
   worked out yet." for an unworked fact).
2. With a filter set and nothing matching, it still says "No trades match these filters." with
   "Clear filters".
3. A fact with trades is unchanged.

Every expected sentence is the one the fact's own page prints (the literal below, taken from the
fact page's template and the ticket), never read back from the code that builds the trades page.
The filter that matches nothing is worked from the fixture file: the hour no winning trade opened in.
"""

from __future__ import annotations

import html
import json
import re
from datetime import datetime
from pathlib import Path

import pytest

NONE_MATCH = "No trades match these filters."
CLEAR = "Clear filters"
UNWORKED = "Its figures aren't worked out yet."
NOT_ENOUGH_TAG = "Not enough trades yet"
NO_CHARGE = (
    "No trade in this upload carries a charge: your file has none, and none were worked out for it."
)

FIXTURE = Path("tests/fixtures/mirror_contract/main.json")
UNWORKED_FACTS = ("before", "after", "after-close")


def readable(page: str) -> str:
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", page)).split())


def trades_page(client, key: str, query: str = "") -> str:
    got = client.get(f"/mirror/fact/{key}/trades{query}")
    assert got.status_code == 200, (key, query, got.status_code)
    return got.text


def an_hour_no_winner_opened_in() -> int:
    """Worked from the fixture: an hour some trade opened in, and no winning trade did."""
    trips = json.loads(FIXTURE.read_text())
    won = {datetime.fromisoformat(t["entry_ts"]).hour for t in trips if float(t["net"]) > 0}
    lost = {datetime.fromisoformat(t["entry_ts"]).hour for t in trips if float(t["net"]) < 0}
    only_losers = sorted(lost - won)
    assert only_losers, "the fixture has no hour that only losers opened in"
    return only_losers[0]


# ---------- gate 1: no filter, no trades: the page says why ----------


@pytest.mark.parametrize("key", UNWORKED_FACTS)
def test_an_unworked_fact_with_no_filter_says_its_figures_are_not_worked_out(client, key):
    text = readable(trades_page(client, key))
    assert NONE_MATCH not in text
    assert CLEAR not in text
    assert UNWORKED in text


@pytest.mark.parametrize("key", UNWORKED_FACTS)
def test_the_unworked_page_says_what_its_fact_page_says_of_the_state(client, key):
    fact = readable(client.get(f"/mirror/fact/{key}").text)
    assert NOT_ENOUGH_TAG in fact  # the fact page's own box, so the trades page is its twin
    text = readable(trades_page(client, key))
    assert NOT_ENOUGH_TAG in text


@pytest.mark.parametrize("key", UNWORKED_FACTS)
def test_a_stale_filter_on_an_unworked_fact_still_says_why_there_are_none(client, key):
    """Nothing is on offer to filter by, so a saved link's choice is ignored and the page is the same."""
    text = readable(trades_page(client, key, "?year=2026"))
    assert NONE_MATCH not in text
    assert UNWORKED in text


def test_a_fact_not_in_the_file_says_so_when_no_trade_is_behind_it(client):
    text = readable(trades_page(client, "charges"))
    assert NONE_MATCH not in text
    assert NO_CHARGE in text


# ---------- gate 2: a filter set and nothing matching: as today ----------


def test_a_filter_that_matches_nothing_still_says_no_trades_match_and_offers_clear_filters(client):
    hour = an_hour_no_winner_opened_in()
    page = trades_page(client, "risk", f"?result=winners&hour={hour}")
    text = readable(page)
    assert NONE_MATCH in text
    assert CLEAR in text
    assert UNWORKED not in text
    assert 'href="/mirror/fact/risk/trades"' in page


# ---------- gate 3: a fact with trades is unchanged ----------


def test_a_fact_with_trades_lists_them_and_says_neither(client):
    page = trades_page(client, "risk")
    text = readable(page)
    assert "40 trades." in text
    assert NONE_MATCH not in text
    assert UNWORKED not in text
    assert NOT_ENOUGH_TAG not in text
    assert CLEAR not in text
