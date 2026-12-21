"""TICKET-1321: "Where the money came from" at phone width, and Home's day table.

Gate 1: no signed figure on chapter 1's card can wrap between its minus sign and the rupee sign.
Gate 2: the best and worst five's dates sit beside their bars, not in two lines above the chart.
Gate 3: "Every day as numbers" says in one line which months it covers, with "All your numbers".

Every history here is made up for the test; no trader's figures.
"""

from __future__ import annotations

import re
from pathlib import Path

from tests.helpers.scope_chapters import chapter_page, trips_from

CSS = Path("services/production/api/static/css")
SIGNED = re.compile("[−+]₹")
KEPT_WHOLE = re.compile(r'<span class="(?:nowrap|num num--(?:loss|gain|plain))">[^<]*</span>')
DAY = re.compile(r'money-days__day money-days__day--(left|right)">([^<]+)<')

# One trade a day from 01 Sep 2026: days 1 to 5 win 100 to 500, days 6 to 10 lose 200 to 600, so
# the whole is 1500 - 2000 = -500.
# Best five, biggest gain first: 05, 04, 03, 02, 01 Sep. Worst five: 10, 09, 08, 07, 06 Sep.
MIXED = [100, 200, 300, 400, 500, -200, -300, -400, -500, -600]
# Every day loses, 100 on 01 Sep to 1000 on 10 Sep: the best five are the five smallest losses,
# and a loss's bar runs left of the axis whichever list it is on.
ALL_LOST = [-100 * n for n in range(1, 11)]


def money_card(nets: list[int]) -> str:
    html = chapter_page(1, trips=trips_from(nets))
    cards = [
        c
        for c in re.findall(r'<a class="story-card[ "].*?</a>', html, re.DOTALL)
        if "Where the money came from" in c
    ]
    assert len(cards) == 1
    return cards[0]


def rules(sheet: Path, selector: str) -> str:
    """Every declaration a stylesheet gives this one selector."""
    css = re.sub(r"/\*.*?\*/", "", sheet.read_text(encoding="utf-8"), flags=re.DOTALL)
    return " ".join(
        body
        for selectors, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css)
        if selector in [x.strip() for x in selectors.split(",")]
    )


def test_no_signed_figure_on_the_card_can_wrap_after_its_sign():
    lines = [
        line
        for line in money_card(MIXED).splitlines()
        if 'class="mirror mirror--card"' in line
    ]
    assert any("Everything you closed the same day: " in x and "−₹" in x for x in lines)
    bare = [line.strip() for line in lines if SIGNED.search(KEPT_WHOLE.sub("", line))]
    assert not bare, bare


def test_each_date_sits_over_the_chart_across_the_axis_from_its_bar():
    card = money_card(MIXED)
    before, chart, after = card.partition('<svg class="chart"')
    assert chart and "Sep 2026" not in before, "the dates are still above the chart"
    assert '<span class="money-bars">' in before
    assert DAY.findall(after) == [
        ("left", "05 Sep 2026"),
        ("left", "04 Sep 2026"),
        ("left", "03 Sep 2026"),
        ("left", "02 Sep 2026"),
        ("left", "01 Sep 2026"),
        ("right", "10 Sep 2026"),
        ("right", "09 Sep 2026"),
        ("right", "08 Sep 2026"),
        ("right", "07 Sep 2026"),
        ("right", "06 Sep 2026"),
    ]


def test_a_best_day_that_lost_has_its_date_clear_of_its_bar():
    sides = [side for side, _ in DAY.findall(money_card(ALL_LOST))]
    assert sides == ["right"] * 10


def test_the_stylesheet_lays_the_dates_on_the_bars_rows():
    sheet = CSS / "pages" / "money-days.css"
    assert sheet.exists()
    assert "position: relative" in rules(sheet, ".money-bars")
    assert "position: absolute" in rules(sheet, ".money-days")
    # The chart draws ten rows, five for each list.
    assert "repeat(5, 1fr)" in rules(sheet, ".money-days__group")
    assert not rules(CSS / "app.css", ".money-days"), "app.css still stacks two lines"


def day_table(html: str) -> str:
    found = re.search(r'<details class="hy-details">.*?</details>', html, re.DOTALL)
    assert found, "no table on the card"
    return found.group(0)


def test_the_day_table_says_which_months_it_covers_with_the_way_to_every_day(client):
    table = day_table(client.get("/?tf=d").text)
    assert "Every day as numbers" in table
    assert (
        "This table covers the months the chart shows. "
        '<a class="link" href="/numbers">All your numbers ›</a></p>'
    ) in table
    assert table.index("All your numbers") < table.index("<table")


def test_the_week_table_gains_no_line(client):
    table = day_table(client.get("/?tf=w").text)
    assert "Every week as numbers" in table
    assert "the chart shows" not in table
