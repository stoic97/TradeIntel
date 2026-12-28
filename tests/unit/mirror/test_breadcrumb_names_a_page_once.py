"""TICKET-1459: a fact page's breadcrumb never says the same step twice.

The first fact of chapter 4 has its chapter's name, so its breadcrumb read the name twice. A page
named as its chapter is shown once, as the page he is on; the lens beside it still goes up to the
chapter. Every other fact page keeps Scope, its chapter, then itself.
"""

from __future__ import annotations

import re
from html import unescape

import pytest

from services.production.api import scope_map as S

CRUMBS = re.compile(r'<span class="path__crumbs[^"]*">(.*?)</span>\s*</nav>', re.DOTALL)
STEP = re.compile(
    r'<a class="path__link"[^>]*>(.*?)</a>|<span class="path__current"[^>]*>(.*?)</span>',
    re.DOTALL,
)
CHAPTER_OF = {f.key: c for c in S.CHAPTERS for f in c.facts}


def breadcrumb(client, key: str) -> str:
    page = client.get(f"/mirror/fact/{key}")
    assert page.status_code == 200, (key, page.status_code)
    found = CRUMBS.findall(page.text)
    assert len(found) == 1, (key, "one breadcrumb on the page")
    return found[0]


def steps(crumbs: str) -> list[str]:
    return [unescape(link or here).strip() for link, here in STEP.findall(crumbs)]


def test_the_page_named_as_its_chapter_is_in_its_breadcrumb_once(client):
    crumbs = breadcrumb(client, "unread")
    assert steps(crumbs) == ["Scope", S.FACTS["unread"].title]
    assert crumbs.count("›") == 1, "one separator between two steps"
    assert crumbs.count('aria-current="page"') == 1


def test_the_lens_still_goes_up_to_the_chapter(client):
    page = client.get("/mirror/fact/unread").text
    lens = re.search(r'<a class="path__lens" href="([^"]+)" aria-label="([^"]+)"', page)
    assert lens
    chapter = CHAPTER_OF["unread"]
    assert unescape(lens[1]).startswith(f"/mirror/chapter/{chapter.number}")
    assert unescape(lens[2]) == f"Scope out to {chapter.name}"


@pytest.mark.parametrize("key", list(S.FACTS))
def test_no_fact_pages_breadcrumb_repeats_a_step(client, key):
    said = steps(breadcrumb(client, key))
    assert said[0] == "Scope" and said[-1] == S.FACTS[key].title
    assert len(said) == len(set(said)), said
    if S.FACTS[key].title != CHAPTER_OF[key].name:
        assert said == ["Scope", CHAPTER_OF[key].name, S.FACTS[key].title]
