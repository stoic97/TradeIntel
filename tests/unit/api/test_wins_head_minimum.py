"""TICKET-1154: the head of "Your wins and losses" shows its rate only when wins + losses reach 30.

The head is the page's lead element: the hero figure and the sentence under it. The rest of the
page already applies the minimum through mirror.metrics.rate_has_enough (wins + losses, a level
trade in neither count, ruled in 1133's comment 17775, option b). The head must ask the same
question. The same two made-up records as 1133's test, worked by hand before any run:

Record A: 30 trades, exactly 1 of them level.
  5 winners, 24 losers, 1 level. Wins + losses = 5 + 24 = 29, under 30: the head is too few.
  No rate anywhere in the head: no "of 100", no hero rate.

Record B: 31 trades, exactly 1 of them level.
  5 winners, 25 losers, 1 level. Wins + losses = 5 + 25 = 30, at the minimum: the rate shows.
  5 / 30 = 16.67 -> 16.7 -> "17 of 100".

The too-few words are the ones signed in the ticket's comment 17804 (D9, candidate 1 and the whole
presentation, singulars right), pinned literally below with the counts filled in:
  "Not enough trades to say how many of 100 made money: {winners} winners against {losers} losers."
Singular cases (1 winner, 1 loser), in the too-few case and in the shown case, are pinned below.
"""

from __future__ import annotations

import re

from tests.helpers.math_of_trading import make
from tests.helpers.scope_chapters import readable
from tests.helpers.scope_facts import fact_page

RECORD_A = [100] * 5 + [-50] * 24 + [0]  # 30 trades, 29 decided
RECORD_B = [100] * 5 + [-50] * 25 + [0]  # 31 trades, 30 decided

# The signed sentence of 17804, copied from the comment; the counts are filled in per record.
SIGNED = "Not enough trades to say how many of 100 made money: {winners} winners against {losers} losers."
TOO_FEW_A = SIGNED.format(winners=5, losers=24)
LEVEL = "1 trade finished level and is in neither count."


def _head(nets) -> str:
    """The readable text of the head: from the fact's chapter line to the first figure of the body."""
    text = readable(fact_page("math", make(nets)))
    start = text.index("FACT")
    end = text.index("Every trade, by how it ended")
    return text[start:end]


def _hero(nets) -> str:
    page = fact_page("math", make(nets))
    found = re.search(r'<div class="fact__figure">(.*?)</div>', page, re.DOTALL)
    assert found, page[:500]
    return readable(found[0]).strip()


def test_record_a_head_says_too_few_in_the_signed_words():
    head = _head(RECORD_A)
    assert TOO_FEW_A in head, head
    assert "trades made money" not in head, head


def test_record_a_head_holds_no_rate_figure():
    head = _head(RECORD_A)
    assert not re.search(r"\d+ of 100", head), head  # the words say "how many of 100", no figure
    assert "break even" not in head, head  # the break-even line is hidden with the rate
    assert _hero(RECORD_A) == "—", _hero(RECORD_A)


def test_record_a_head_keeps_the_level_and_holding_lines():
    head = _head(RECORD_A)
    assert LEVEL in head, head
    assert "Your winners were open a median of" in head, head


def test_record_b_head_shows_the_rate():
    head = _head(RECORD_B)
    assert "17 of 100 trades made money: 5 winners against 25 losers." in head, head
    assert "Not enough trades to say" not in head, head
    assert "17 of 100" in _hero(RECORD_B), _hero(RECORD_B)
    # Break even: average loser 50 over (winner 100 + loser 50) = 1/3 -> 33 of 100, typed before the run.
    assert (
        "Your average winner was ₹100 and your average loser ₹50. "
        "At those sizes, you break even at 33 of 100."
    ) in head, head
    assert LEVEL in head, head


def _says(nets, sentence: str) -> str:
    head = _head(nets)
    assert sentence in head, head
    return head


def test_too_few_with_one_winner_says_1_winner():
    nets = [100] + [-50] * 28 + [0]  # 29 decided: too few
    head = _says(
        nets, "Not enough trades to say how many of 100 made money: 1 winner against 28 losers."
    )
    assert "1 winners" not in head, head


def test_too_few_with_one_loser_says_1_loser():
    nets = [100] * 28 + [-50] + [0]  # 29 decided: too few
    head = _says(
        nets, "Not enough trades to say how many of 100 made money: 28 winners against 1 loser."
    )
    assert "1 losers" not in head, head


def test_shown_case_with_one_winner_says_1_winner():
    nets = [100] + [-50] * 29 + [0]  # 30 decided: the rate shows
    head = _head(nets)
    assert "trades made money: 1 winner against 29 losers." in head, head
    assert "1 winners" not in head, head


def test_shown_case_with_one_loser_says_1_loser():
    nets = [100] * 29 + [-50] + [0]  # 30 decided: the rate shows
    head = _head(nets)
    assert "trades made money: 29 winners against 1 loser." in head, head
    assert "1 losers" not in head, head
