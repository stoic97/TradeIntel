"""TICKET-1290: Previous and Next say in one line what the page they lead to holds.

Each report page has one line, at most eight words, declared once in scope_map.PAGE_LINES; the
spine only draws it. A line says what the page shows, never a figure, a finding or a cause.

The lines below are typed from the D9 request on the ticket (comment 18550, signed by rikk in
18551, which also amends the "down" line to fit eight words), not read back from scope_map.
"""

from __future__ import annotations

import re
from html import unescape
from pathlib import Path

import pytest

from services.production.api import scope_map as S
from tests.helpers.no_claims import CLAIM_PATTERNS, NEVER_USED

SIGNED = {
    "hidden": "The counts your broker's statements don't show",
    "worst-days": "The five days with the largest losses",
    "best-days": "The five days with the largest gains",
    "money": "Your largest wins and losses, trade by trade",
    "charges": "Charges and taxes taken from each trade",
    "math": "How often you won, and by how much",
    "run": "Your longest string of losing trades",
    "clock": "Your results by the hour you traded",
    "held": "Your trades by how long you held them",
    "strikes": "Your single options by strike and expiry",
    "before": "The market in the minute before you bought",
    "after": "What the price did after your entry",
    "down": "What you did after two straight losses",
    "size": "Your trade size after a losing trade",
    "back-in": "How soon you traded again after closing",
    "same-way": "When you traded the same direction again",
    "next-day": "Your trading the day after a big day",
    "busiest": "The day you made the most trades",
    "after-close": "What the price did after you closed",
    "unread": "Which rows of your file we read",
    "risk": "Trades where your file gave a risk figure",
    "not-told": "What this report leaves out, and why",
}
LAST_LINE = "Your Journal, one day at a time"

ORDER = [f.key for f in S.PAGES]
SPINE = Path("services/production/api/templates/scope/_spine.html")
PAGE_CSS = Path("services/production/api/static/css/pages/spine-lines.css")
TAG = re.compile(r"<[^>]+>")


def _text(html: str) -> str:
    return " ".join(unescape(TAG.sub(" ", html)).split())


def _block(html: str, name: str) -> str:
    found = re.search(rf'<(\w+)\b[^>]*data-spine="{name}"[^>]*>(.*?)</\1>', html, re.DOTALL)
    assert found, f'no data-spine="{name}"'
    return found.group(2)


def _link(block: str, rel: str) -> str:
    found = re.search(rf'<a\b[^>]*rel="{rel}"[^>]*>(.*?)</a>', block, re.DOTALL)
    return found.group(1) if found else ""


# ---------- gate 1 and gate 4: one line per page, declared once ----------


def test_every_page_has_exactly_one_line_and_no_line_is_left_over():
    assert set(S.PAGE_LINES) == set(ORDER)


def test_the_lines_are_the_signed_words():
    assert dict(S.PAGE_LINES) == SIGNED
    assert S.LAST_STEP["line"] == LAST_LINE


@pytest.mark.parametrize("key", ORDER)
def test_previous_and_next_carry_the_line_of_the_page_they_lead_to(client, key):
    i = ORDER.index(key)
    html = client.get(f"/mirror/fact/{key}").text
    for name in ("pn", "rbar"):
        block = _block(html, name)
        nxt = _text(_link(block, "next"))
        want = LAST_LINE if i + 1 == len(ORDER) else SIGNED[ORDER[i + 1]]
        assert want in nxt, (key, name, nxt)
        if i > 0:
            assert SIGNED[ORDER[i - 1]] in _text(_link(block, "prev")), (key, name)


def test_the_spine_writes_no_line_of_its_own():
    template = SPINE.read_text(encoding="utf-8")
    for line in [*SIGNED.values(), LAST_LINE]:
        assert line not in template, line
    assert "line" in template  # it draws the step's line


# ---------- gate 3: what a line may not say ----------


@pytest.mark.parametrize("line", [*SIGNED.values(), LAST_LINE])
def test_a_line_is_short_and_holds_no_figure_verdict_or_cause(line):
    assert len(line.split()) <= 8, line
    assert not re.search(r"\d", line), line
    lowered = line.lower()
    for word in NEVER_USED:
        assert not re.search(rf"\b{re.escape(word)}\b", lowered), (line, word)
    for pattern, why in CLAIM_PATTERNS:
        assert not re.search(pattern, lowered), (line, why)


# ---------- gate 2: the phone ----------


def test_the_line_wraps_under_the_title_and_the_phone_bar_leaves_room_for_it():
    css = PAGE_CSS.read_text(encoding="utf-8")
    assert ".pn__line" in css and ".rbar__line" in css
    assert "white-space: normal" in css
    assert "@media (max-width: 820px)" in css
    assert ".screen:has(.rbar)" in css and "padding-bottom" in css
