"""TICKET-1157: the wins page's level line agrees with its count.

With one level trade the line reads the signed singular, "1 trade finished level and is in neither
count." (D9 signed by rikk on the ticket, comment 17831, the same sentence the Journals card ships).
With several it stays "N trades finished level and are in neither count."

Counts are worked by hand from the nets (make(nets) builds one same-day trip per net; a net of 0 is a
level trade, a positive net a winner, a negative net a loser):

* ONE_LEVEL = [100]*3 + [-50]*2 + [0]  -> 3 winners, 2 losers, 1 level trade (6 trades).
* TWO_LEVEL = [100]*3 + [-50]*2 + [0]*2 -> 3 winners, 2 losers, 2 level trades (7 trades).
* THREE_LEVEL = [100]*3 + [-50]*2 + [0]*3 -> 3 winners, 2 losers, 3 level trades (8 trades).
* NO_LEVEL = [100]*3 + [-50]*2 -> no level trade: the line is absent, as today.
"""

from __future__ import annotations

from tests.helpers.math_of_trading import make
from tests.helpers.scope_chapters import readable
from tests.helpers.scope_facts import fact_page

ONE_LEVEL = [100] * 3 + [-50] * 2 + [0]
TWO_LEVEL = [100] * 3 + [-50] * 2 + [0] * 2
THREE_LEVEL = [100] * 3 + [-50] * 2 + [0] * 3
NO_LEVEL = [100] * 3 + [-50] * 2

SIGNED_SINGULAR = (
    "1 trade finished level and is in neither count."  # 17831, copied from the comment
)


def _wins_text(nets) -> str:
    return readable(fact_page("math", make(nets)))


def test_one_level_trade_reads_the_signed_singular():
    text = _wins_text(ONE_LEVEL)
    assert SIGNED_SINGULAR in text, text
    assert "1 trades finished level" not in text, text
    assert "1 trade finished level and are" not in text, text


def test_two_level_trades_keep_the_plural():
    text = _wins_text(TWO_LEVEL)
    assert "2 trades finished level and are in neither count." in text, text
    assert "finished level and is" not in text, text


def test_three_level_trades_keep_the_plural():
    text = _wins_text(THREE_LEVEL)
    assert "3 trades finished level and are in neither count." in text, text
    assert "finished level and is" not in text, text


def test_no_level_trade_shows_no_level_line():
    text = _wins_text(NO_LEVEL)
    assert "finished level" not in text, text
