"""TICKET-1239: "What we can check" and the factor map leave the trader's path.

They are reached from the page's own "How this page was worked ›" opener (it took the info panel's
lines, TICKET-1235) of the two report pages that linked to them, and from nowhere else in the report. Nothing is deleted: both addresses still answer, and the factor map
stays open to anyone (TICKET-921). The pages the signed screen map will retire are not here: that map
(TICKET-1219) does not exist yet.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from services.production.api import scope_map as S
from tests.helpers.openers import split

TEMPLATES = Path("services/production/api/templates")
LEFT = ("/eligibility", "/factors")
"""The routes that have left the path. A page the signed map retires is added here."""

LINK = re.compile(r'(?:href|action)="(/eligibility|/factors)["/?#]')

# The block a fact page fills inside its own opener (scope/fact.html).
IN_THE_PANEL = re.compile(r"{% block came_from %}.*?{% endblock %}", re.DOTALL)

OWN_PAGES = {"eligibility.html", "eligibility_unreadable.html", "factors.html"}

REPORT = [f"/mirror/chapter/{c.number}" for c in S.CHAPTERS] + [
    f"/mirror/fact/{f.key}" for c in S.CHAPTERS for f in c.facts
]
WHERE = {
    "/mirror/fact/unread": ("/eligibility", "What we can check"),
    "/mirror/fact/not-told": ("/factors", "Every factor Scope looks at, and how far each has got"),
}


def test_no_template_links_to_a_page_that_left_outside_the_pages_opener():
    found = {}
    for path in sorted(TEMPLATES.rglob("*.html")):
        name = path.relative_to(TEMPLATES).as_posix()
        if name in OWN_PAGES:
            continue
        for route in LINK.findall(IN_THE_PANEL.sub("", path.read_text(encoding="utf-8"))):
            found[name] = route
    assert found == {}


def test_the_guess_still_says_how_much_his_history_lets_us_check():
    """PRD 5.6 wants this said before the report. The founder made it one line on the guess screen
    (24 Oct 2026, the handoff's decision log), so the line stays; the page behind it left the walk
    (12 Nov 2026, tracker row FB-0154)."""
    guess = (TEMPLATES / "guess.html").read_text(encoding="utf-8")
    assert "Your history lets us check" in guess
    assert LINK.findall(guess) == []


def test_that_walk_would_catch_a_link():
    assert LINK.findall('<a class="link" href="/eligibility">') == ["/eligibility"]
    assert LINK.findall('<a href="/factors#book">') == ["/factors"]


@pytest.mark.parametrize("url", list(WHERE))
def test_each_is_one_tap_away_inside_the_pages_opener_in_its_own_words(client, url):
    route, words = WHERE[url]
    openers, rest = split(client.get(url).text)
    panel = next(o for o in openers if 'id="how-this-page-was-worked"' in o)
    assert f'<a class="link" href="{route}">{words}</a>' in panel
    assert route not in rest
    what = re.search(r'<p class="fx__what[^"]*">(.*?)</p>', panel, re.DOTALL).group(1)
    assert words.split(",")[0] in what, "the opener's first line says it is there"


def test_no_report_page_links_to_them_outside_its_opener(client):
    for url in ["/mirror", *REPORT]:
        _, rest = split(client.get(url).text)
        assert LINK.findall(rest) == [], url


@pytest.mark.parametrize("route", LEFT)
def test_an_old_link_or_bookmark_still_opens_the_page(client, route):
    assert client.get(route, follow_redirects=False).status_code == 200


def test_the_factor_map_stays_open_to_anyone(client):
    client.cookies.clear()  # no one is signed in
    assert client.get("/eligibility", follow_redirects=False).status_code != 200
    assert client.get("/factors", follow_redirects=False).status_code == 200


def test_the_handoffs_table_says_where_it_is_reached():
    text = Path("docs/product/scope_engineering_handoff_v1.md").read_text(encoding="utf-8")
    row = next(line for line in text.splitlines() if "| What we can check |" in line)
    assert "`/eligibility`" in row and "Notes on What we read" in row
    assert "guess" not in row.split("|")[5].lower()
