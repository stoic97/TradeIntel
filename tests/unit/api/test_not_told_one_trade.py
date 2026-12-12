"""The last page, "What we have not told you", says "1 trade" for a normal day of one (TICKET-1192).

Every record below is synthetic and hand-written: one trade on 01 Sep and one on 03 Sep, six on
02 Sep. The normal day (the median day) is 1, so the page says "Your normal day is 1 trade."
With two on each quiet day the median is 2, and the page stays plural. The busiest card on
chapter 3 writes the same sentence by the same rule, from one shared macro.
"""

from __future__ import annotations

from pathlib import Path

from tests.helpers.chapter_three_describes import one_day
from tests.helpers.scope_chapters import readable
from tests.helpers.scope_facts import fact_page

TEMPLATES = Path(__file__).parents[3] / "services/production/api/templates"


def record(quiet: int) -> list:
    return (
        one_day([10] * quiet, "2026-09-01")
        + one_day([50, -300, -100, 200, -70, 1000], "2026-09-02")
        + one_day([10] * quiet, "2026-09-03")
    )


def test_a_normal_day_of_one_trade_is_written_singular_on_the_last_page():
    page = readable(fact_page("not-told", record(1)))
    assert "Your normal day is 1 trade. Your busiest was 02 Sep 2026, at 6 trades." in page
    assert "1 trades" not in page


def test_a_normal_day_of_two_trades_stays_plural_on_the_last_page():
    page = readable(fact_page("not-told", record(2)))
    assert "Your normal day is 2 trades. Your busiest was 02 Sep 2026, at 6 trades." in page


def test_the_last_page_and_the_busiest_card_share_one_rule():
    for name in ("scope/facts/not-told.html", "scope/cards/busiest.html"):
        source = (TEMPLATES / name).read_text()
        assert "normal_day_is(days)" in source, name
        assert "days.normal_day == 1" not in source, name
