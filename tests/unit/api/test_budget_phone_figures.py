"""The day-limit block of /budget holds its figures together on a phone (TICKET-974).

Rikk's browser read of /budget at 01816f3e, on a 360 px phone, found three layout faults. The
words are signed and do not change; these tests pin the markup, never pixels.

  1. A signed rupee figure never breaks between its minus and its amount. Journal's "Net -"
     wrap was fixed the same way in 1114: the figure sits in one .num span and app.css holds
     that span on one line. Here the sentences are <p class="mirror table-note">, a place the
     1114 rule did not list.
  2. "The trades after the line came to -X" has its .num span, like the other two figures.
  3. The day count's link ("24 days went past ...") is a tap target of at least 44 px: it carries
     the tap-target class, and app.css gives that class the repo's 44 px (--tap-min).

The expected figures are worked by hand in test_day_limit's docstring (limit Rs 1,000, the
Sep 2024 fixture): two days past, ended at -1300 + -1500 = -2,800 between them, and the trades
after the line -200 + -300 = -500.
"""

from __future__ import annotations

import html as htmllib
import re
from pathlib import Path

import pytest

from tests.helpers.css_nowrap import nowrap as _nowrap
from tests.helpers.day_limit_page import declare, section, tradebook
from tests.helpers.upload import upload

CSS = Path("services/production/api/static/css/app.css")
TOKENS = Path("services/production/api/static/css/tokens.css")
MINUS = "−"


@pytest.fixture()
def block_html(client, engine) -> str:
    assert upload(client, content=tradebook()).status_code == 303
    declare(engine, "1000", "2024-09-12")
    page = client.get("/budget").text
    found = re.search(r'<section[^>]*id="day-limit".*?</section>', page, re.DOTALL)
    assert found, "the day-limit block"
    return found.group(0)


def _rules(css: str) -> list[tuple[list[str], str]]:
    stripped = re.sub(r"/\*.*?\*/", "", css, flags=re.DOTALL)
    return [
        ([x.strip() for x in selectors.split(",")], body)
        for selectors, body in re.findall(r"([^{}]+)\{([^}]*)\}", stripped)
    ]


def _inner(span_inner: str) -> str:
    return htmllib.unescape(re.sub(r"<[^>]+>", "", span_inner))


def _sentence(block: str, opening: str) -> str:
    found = re.search(
        r'<p class="mirror table-note">' + re.escape(opening) + r".*?</p>", block, re.DOTALL
    )
    assert found, opening
    return found.group(0)


# ---------- Fix 1: the minus and the amount are one non-breaking figure ----------


def test_ended_at_figure_is_one_num_span_with_its_sign(block_html):
    sentence = _sentence(block_html, "Those days ended at")
    spans = re.findall(r'<span class="num">(.*?)</span>', sentence, re.DOTALL)
    assert [_inner(s) for s in spans] == [f"{MINUS}₹2,800"], sentence


def test_after_the_line_figure_is_one_num_span_with_its_sign(block_html):
    sentence = _sentence(block_html, "The trades after the line came to")
    spans = re.findall(r'<span class="num">(.*?)</span>', sentence, re.DOTALL)
    assert [_inner(s) for s in spans] == [f"{MINUS}₹500"], sentence


def test_a_num_span_in_a_table_note_is_held_on_one_line_by_app_css():
    """1114's rule, reused: a .num inside the sentence's .table-note has white-space: nowrap."""
    assert _nowrap("num", "table-note")


# ---------- Fix 2: the after-the-line figure is marked as a figure, like the others ----------


def test_every_rupee_in_the_block_sits_in_a_num_span(block_html):
    for sentence in re.findall(r'<p class="mirror table-note">.*?</p>', block_html, re.DOTALL):
        left = re.sub(r'<span class="num">.*?</span>', "", sentence, flags=re.DOTALL)
        assert "₹" not in htmllib.unescape(re.sub(r"<[^>]+>", "", left)), sentence


def test_the_three_counts_are_three_num_spans(block_html):
    assert len(re.findall(r'<span class="num">', block_html)) == 3


# ---------- Fix 3: the count link is a 44 px tap target ----------


def test_the_day_count_link_carries_the_tap_target_class(block_html):
    sentence = _sentence(block_html, '<span class="num">')
    link = re.search(r"<a ([^>]*)>", sentence)
    assert link, sentence
    classes = re.search(r'class="([^"]*)"', link.group(1)).group(1).split()
    assert "figure-link" in classes and "figure-link--tap" in classes, classes
    assert _inner(sentence).startswith("2 days went past your day limit.")


def test_the_tap_target_class_is_at_least_44_px_in_app_css():
    tokens = TOKENS.read_text(encoding="utf-8")
    assert re.search(r"--tap-min:\s*44px", tokens), "the repo's tap size"
    bodies = [
        body
        for selectors, body in _rules(CSS.read_text(encoding="utf-8"))
        if ".figure-link--tap" in selectors
    ]
    assert bodies, "no .figure-link--tap rule in app.css"
    joined = " ".join(bodies)
    assert re.search(r"min-height:\s*(var\(--tap-min\)|44px)", joined), joined
    assert re.search(r"display:\s*inline-(block|flex)", joined), (
        "a link's box takes a height only when it is not inline"
    )


# ---------- Negative space: no new words, no draft marker ----------


def test_the_words_are_unchanged(block_html):
    words = section(f'<section id="day-limit">{block_html}</section>')
    assert "2 days went past your day limit." in words
    assert f"Those days ended at {MINUS}₹2,800 between them." in words
    assert f"The trades after the line came to {MINUS}₹500." in words
    assert "pending" not in words.lower() and "draft" not in words.lower()
