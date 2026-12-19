"""TICKET-1319: on a phone the five-mark ladder wraps under its label instead of running off the edge.

Found in the 19 Dec browser review at 390 px: on every report page the ladder row puts the label
and the five marks in one flex line, and the marks ended 45-75 px past the viewport. The fix the
ticket asks for: under the phone breakpoint the row may wrap, so the marks take their own line
under the label, and the marks may wrap inside their own list rather than leave the row. Desktop
keeps the one-line row exactly as it was.

Where it lands is a browser fact, measured on the PR in headless Chromium at 390 and 360 px on the
sample record, every fact page. Pinned here: the phone block of app.css lets the row and the marks
wrap; the rules outside it are the ones typed below from main at 377d4139, so the wide row is
unchanged; and every fact page draws the label first and the five marks after it in one row, the
order the wrap depends on.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from services.production.api import scope_map as S

APP_CSS = re.sub(
    r"/\*.*?\*/",
    "",
    Path("services/production/api/static/css/app.css").read_text(encoding="utf-8"),
    flags=re.DOTALL,
)
PHONE = "@media (max-width: 599px)"

# Typed from app.css on main at 377d4139, before this ticket: the row and the marks on wide screens.
WIDE = {
    ".ladder-row": "display: flex; align-items: center; gap: var(--space-2); margin: var(--space-2) 0 0;",
    ".ladder": "display: flex; gap: var(--space-1); list-style: none; margin: 0; padding: 0;",
}

ROW = re.compile(
    r'<div class="ladder-row">\s*<span class="ladder__of[^"]*">(.*?)</span>\s*'
    r'<ol class="ladder" data-ladder="[^"]+">(.*?)</ol>\s*</div>',
    re.DOTALL,
)


def _blocks(css: str, at: str) -> list[str]:
    """The bodies of every block of css that opens with at, nested braces and all."""
    out = []
    for start in [m.end() for m in re.finditer(re.escape(at) + r"\s*\{", css)]:
        depth, i = 1, start
        while depth:
            depth += {"{": 1, "}": -1}.get(css[i], 0)
            i += 1
        out.append(css[start : i - 1])
    return out


def _rules(css: str, selector: str) -> list[str]:
    return [
        " ".join(body.split())
        for sel, body in re.findall(r"([^{}@]+)\{([^{}]*)\}", css)
        if selector in [x.strip() for x in sel.split(",")]
    ]


def _outside_media(css: str) -> str:
    for at in set(re.findall(r"@media[^{]+", css)):
        for body in _blocks(css, at.strip()):
            css = css.replace(body, "")
    return css


PHONE_CSS = " ".join(_blocks(APP_CSS, PHONE))


def test_on_a_phone_the_ladder_row_wraps_so_the_marks_go_under_the_label():
    assert any(
        re.search(r"flex-wrap:\s*wrap", body) for body in _rules(PHONE_CSS, ".ladder-row")
    ), _rules(PHONE_CSS, ".ladder-row")


def test_on_a_phone_the_five_marks_wrap_inside_their_list_rather_than_leave_the_row():
    assert any(re.search(r"flex-wrap:\s*wrap", body) for body in _rules(PHONE_CSS, ".ladder")), (
        _rules(PHONE_CSS, ".ladder")
    )


@pytest.mark.parametrize("selector", list(WIDE))
def test_on_a_wide_screen_the_ladder_row_is_as_it_was(selector):
    assert _rules(_outside_media(APP_CSS), selector) == [WIDE[selector]]


@pytest.mark.parametrize("key", [f.key for c in S.CHAPTERS for f in c.facts])
def test_every_report_page_draws_the_label_then_its_five_marks_in_one_row(client, key):
    page = client.get(f"/mirror/fact/{key}").text
    rows = ROW.findall(page)
    assert len(rows) == 1, key
    label, marks = rows[0]
    assert label.strip(), key
    assert len(re.findall(r'<li class="ladder__mark', marks)) == 5, key
