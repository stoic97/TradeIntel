"""TICKET-1165: no template ships a stale review marker.

Rule 20(a)'s pre-push sweep, as a test. A template under services/production/api/templates/
fails here if it carries "pending D9", "Draft pending", "GATE DRAFT", or an angle-bracket
placeholder such as <sha> or <…> (anything in angle brackets that is not an HTML or SVG tag).
Markers inside HTML and Jinja comments count too: a draft note left in a comment is still a
draft note. The patterns live in tests/helpers/stale_markers.py, one line each.

ALLOWED is every marker still on main that is not this ticket's to remove, with its ticket and
owner. It may only shrink: a new marker fails, and an entry whose marker has gone must be
deleted.
"""

from __future__ import annotations

from collections import Counter
from pathlib import Path

import pytest

from tests.helpers import stale_markers as SM

ROOT = Path(__file__).resolve().parents[3]
TEMPLATES = ROOT / "services" / "production" / "api" / "templates"

# (template, marker as found, lower-cased) -> (how many, ticket and owner).
ALLOWED: dict[tuple[str, str], tuple[int, str]] = {
    # 907's /budget words were merged before D9 sign-off (907, comment 17119: "must be D9-signed
    # by Rikk"). The notes were added by Megha (c3c80ad0, 1034adc1); no D9 signature for these
    # words is recorded on 907, so the note is not this ticket's to remove. Owner: rikk (D9).
    ("_against.html", "pending d9"): (1, "907; D9 sign-off owed by rikk; notes added by Megha"),
    ("_capital_shares.html", "pending d9"): (
        1,
        "907; D9 sign-off owed by rikk; notes added by Megha",
    ),
    ("budget.html", "pending d9"): (2, "907; D9 sign-off owed by rikk; notes added by Megha"),
    # Not a placeholder: the route /admin/traders/<id>, named in a Jinja comment (875, Megha).
    ("admin_trader.html", "<id>"): (1, "875; a route parameter in a comment, owner Megha"),
}

CLEAN = """{% extends "layout.html" %}
{#- A note about the page. Signed in D9 on 3 Dec. -#}
{% block content %}
<!-- the hero -->
<section class="hero"><h1 class="display">{{ title }}</h1>
  <p class="body">You traded {{ n }} days.<br>Each one counts.</p>
  {% if a < b and c > d %}<span>{{ x if y < z else w }}</span>{% endif %}
  <tr{% if row.control %} data-control="{{ row.control }}"{% endif %}><td>1</td></tr>
  <{{ tag }} class="mirror">{{ line }}</{{ tag }}>
  <svg viewBox="0 0 10 10"><path d="M0 0V5"/><rect width="5" height="5"></rect></svg>
  <input class="field__input" id="value" name="value"
    inputmode="decimal" required>
</section>
{% endblock %}
"""

ONE_EACH = {
    "pending D9": "<p>New words are pending D9 sign-off.</p>",
    "Draft pending": "<p>Draft pending the copy owner.</p>",
    "GATE DRAFT": "<h2>GATE DRAFT</h2>",
    "<sha>": "<p>Built from <sha>.</p>",
    "<…>": "<p>The total was <…> rupees.</p>",
    "<PR number>": "<!-- see <PR number> -->",
}


def scan(text: str, path: str) -> list[tuple[str, int, str]]:
    return SM.scan(text, path)


def test_a_clean_template_passes() -> None:
    assert scan(CLEAN, "clean.html") == []


@pytest.mark.parametrize("marker", sorted(ONE_EACH))
def test_each_marker_fails_with_file_line_and_marker(marker: str) -> None:
    text = CLEAN.replace("{% endblock %}", ONE_EACH[marker] + "\n{% endblock %}")
    line = text.splitlines().index(ONE_EACH[marker]) + 1
    assert scan(text, "page.html") == [("page.html", line, marker)]


@pytest.mark.parametrize("text", ["pending d9", "Pending  D9", "draft PENDING", "Gate Draft"])
def test_word_markers_are_case_insensitive(text: str) -> None:
    assert len(scan(f"<p>{text}</p>", "page.html")) == 1


def test_markers_inside_comments_are_still_caught() -> None:
    text = "{#- New words pending D9. -#}\n<!-- GATE DRAFT -->\n{#- from <sha> -#}\n"
    assert [(line, m) for _, line, m in scan(text, "c.html")] == [
        (1, "pending D9"),
        (2, "GATE DRAFT"),
        (3, "<sha>"),
    ]


def test_a_marker_on_a_later_line_of_a_multiline_comment_names_its_own_line() -> None:
    text = "<p>one</p>\n{#- first line\n   second line, pending D9. -#}\n"
    assert scan(text, "m.html") == [("m.html", 3, "pending D9")]


def test_every_pattern_is_one_entry_in_one_list() -> None:
    names = [p[0] for p in SM.PATTERNS]
    assert {"pending D9", "Draft pending", "GATE DRAFT", "placeholder"} <= set(names)


def _found() -> list[tuple[str, int, str]]:
    found = []
    for path in sorted(TEMPLATES.rglob("*")):
        if path.is_file():
            rel = path.relative_to(TEMPLATES).as_posix()
            found += scan(path.read_text(encoding="utf-8"), rel)
    return found


def test_no_template_on_main_carries_a_stale_marker() -> None:
    found = _found()
    counts = Counter((p, m.lower()) for p, _, m in found)
    over = [
        f"{p}:{line}: stale marker {m!r}"
        for p, line, m in found
        if counts[(p, m.lower())] > ALLOWED.get((p, m.lower()), (0, ""))[0]
    ]
    assert not over, "stale review markers in templates:\n" + "\n".join(over)


def test_allowed_only_shrinks() -> None:
    counts = Counter((p, m.lower()) for p, _, m in _found())
    gone = [
        f"{key}: allowed {n}, found {counts[key]}; lower or delete the entry"
        for key, (n, _) in ALLOWED.items()
        if counts[key] < n
    ]
    assert not gone, "\n".join(gone)
