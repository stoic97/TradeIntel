"""TICKET-1379: the fact-page tour opens by itself at most once per trader, not once per page.

On staging it opened on one fact page, was closed, and opened again on the next. tour.js has no
JavaScript harness (its tests read the script and the rendered page), so this pins the script's
seen mark: one mark shared by every fact page, set when he closes the tour, presses Esc or reaches
its end, and never built from the page's own key. Guide me still opens the tour on every fact page.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from services.production.api import scope_map as S

ROOT = Path(__file__).resolve().parents[3]
TOUR_JS = ROOT / "services/production/api/static/js/tour.js"
PAGES = [f.key for c in S.CHAPTERS for f in c.facts]


def _js() -> str:
    return TOUR_JS.read_text(encoding="utf-8")


def _body(js: str, name: str) -> str:
    start = js.index(f"function {name}(")
    end = js.index("\n  }\n", start)
    return js[start:end]


# ---------- gate 1: it opens by itself at most once per trader ----------


def test_the_seen_mark_is_one_mark_for_every_fact_page():
    js = _js()
    marks = re.findall(r'"scope-tour-seen:[^"]*"', js)
    assert marks == ['"scope-tour-seen:facts"']
    assert not re.search(r'"scope-tour-seen:[^"]*"\s*\+', js)
    assert 'getAttribute("data-tour")' not in js


def test_closing_the_tour_sets_the_mark():
    """Close, Done and running past the last card all go through close(); Esc does too."""
    js = _js()
    assert "markSeen()" in _body(js, "close")
    assert "close();" in _body(js, "show")
    esc = js[js.index('"Escape"') :]
    assert "close();" in esc[: esc.index("});")]


def test_homes_guide_never_sets_the_fact_pages_mark():
    """Home's guide opens only from the button; opening it must not stop the fact pages' first tour."""
    body = _body(_js(), "markSeen")
    assert re.search(r"if \(!auto\) \{\s*return;\s*\}", body)
    assert body.index("!auto") < body.index("setItem")


def test_storage_refused_still_means_it_may_open_again():
    body = _body(_js(), "markSeen")
    assert "try {" in body and "catch (e)" in body


# ---------- gate 2: Guide me still opens it on demand, on any fact page ----------


def test_guide_me_opens_the_tour_without_asking_the_mark():
    js = _js()
    assert re.search(
        r'button\.addEventListener\("click", function \(\) \{\s*show\(0\);\s*\}\);', js
    )


@pytest.mark.parametrize("key", PAGES)
def test_every_fact_page_carries_guide_me_and_its_tour(client, key):
    html = client.get(S.fact_href(key, lens=False)).text
    assert re.search(r"<[^>]*\bdata-tour-open\b[^>]*>", html)
    root = re.search(r'<div class="tour"[^>]*>', html)
    assert root is not None
    assert "data-tour-auto" not in root.group(0)
    assert "data-tour-card" in html
    assert re.search(r'<script src="/static/js/tour\.js\?v=[0-9a-f]{10}" defer></script>', html)
