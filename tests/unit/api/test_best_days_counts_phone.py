"""TICKET-1417: on a phone the best-days page's side-by-side counts read without a sideways scroll.

At 390 px the counts table was wider than its scroll box: its heading, a caption inside the table,
was cut mid-sentence and the worst-days column ran off the right edge. Pinned here: the heading
sits outside the box and names both the box and the table; under the phone breakpoint the cells
wrap, so both columns stay side by side in a real table, and nothing is hidden to make room; every
header says it heads a column. Structure only: no figure and no row count. Whether it fits is a
browser fact, measured at 360, 390, 768 and 1280 px on the PR.
"""

from __future__ import annotations

import re
from pathlib import Path

from tests.helpers.scope_chapters import readable, trips_from
from tests.helpers.scope_facts import fact_page

CSS = Path("services/production/api/static/css/pages/ten-days.css")
HEADING = "What four or five of each share"
COLUMNS = ["Your five best days", "Your five worst days"]
TEN_DAYS = trips_from([500, 400, 300, 200, 100, -100, -200, -300, -400, -500])


def _page() -> str:
    return fact_page("best-days", TEN_DAYS)


def _box(html: str) -> tuple[str, str]:
    """The scroll box that holds the counts table: its opening tag, and what is inside it."""
    found = re.search(
        r'(<div class="table-scroll"[^>]*>)((?:(?!</div>).)*ten-days-counts-table.*?)</div>',
        html,
        re.S,
    )
    assert found, "the counts table is not in a .table-scroll box"
    return found[1], found[2]


def _phone_rules() -> str:
    css = re.sub(r"/\*.*?\*/", "", CSS.read_text(encoding="utf-8"), flags=re.S)
    return " ".join(re.findall(r"@media \(max-width: 599px\) \{((?:[^{}]*\{[^{}]*\})*)\s*\}", css))


def test_the_heading_sits_above_the_scroll_box_and_is_said_once():
    html = _page()
    tag, inside = _box(html)
    assert HEADING not in readable(inside), "the heading scrolls away with the table"
    assert "<caption" not in inside
    assert HEADING in readable(html[: html.index(tag)])
    assert html.count(HEADING) == 1


def test_the_heading_names_the_box_and_the_table():
    html = _page()
    tag, inside = _box(html)
    heading = re.search(rf'<p[^>]*\bid="([^"]+)"[^>]*>\s*{HEADING}\s*</p>', html)
    assert heading, "the heading has no id to be named by"
    named = f'aria-labelledby="{heading[1]}"'
    assert named in tag
    assert named in re.search(r"<table[^>]*>", inside)[0]


def test_at_phone_widths_the_cells_wrap():
    rules = re.findall(r"([^{}]+)\{([^{}]*)\}", _phone_rules())
    wraps = [
        body
        for selectors, body in rules
        if ".ten-days-counts-table td" in [s.strip() for s in selectors.split(",")]
    ]
    assert any(re.search(r"white-space:\s*normal", body) for body in wraps), rules


def test_both_columns_stay_in_the_page_and_nothing_is_hidden():
    _, inside = _box(_page())
    headers = [readable(h).strip() for h in re.findall(r"<th[^>]*>(.*?)</th>", inside, re.S)]
    assert headers == ["", *COLUMNS]
    for row in re.findall(r"<tr>(.*?)</tr>", inside.split("<tbody>", 1)[1], re.S):
        cells = [readable(c).strip() for c in re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)]
        assert len(cells) == len(headers) and all(cells), row
    assert not re.search(r"display:\s*none|visibility:\s*hidden", CSS.read_text(encoding="utf-8"))


def test_every_header_says_it_heads_a_column():
    _, inside = _box(_page())
    opened = re.findall(r"<th\b[^>]*>", inside)
    assert opened and all('scope="col"' in th for th in opened), opened
