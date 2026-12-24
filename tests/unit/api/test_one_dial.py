"""Only the page with the dial draws it: /mirror signed in, /sample on the sample.

1242's gate line 1: "No other page draws the dial, apart from the small mark in the header",
and ruling 2 of 15 Dec: no second dial between home and a hero screen. The chapter pages and
the reveal drew one; they no longer do. A chapter still lists its facts, each opening its page,
and the reveal still shows his guess against the figure.

Walks every page a trader can reach from home on the demo upload (made-up trades), and every
page of the sample (an invented trader), and asserts where the dial is drawn. The dial is the
kit's drawing (`scope__svg`, dial.scope_dial) or the reveal's own (`reveal__svg`); the header's
lockup mark and the fact path's small lens are not the dial.
"""

from __future__ import annotations

import re
from urllib.parse import urlsplit

from fastapi.testclient import TestClient

from services.production.api import scope_map as SM
from tests.helpers import worlds
from tests.unit.api import figure_pages as P

DIAL = re.compile(r'<svg class="(?:scope__svg|reveal__svg)\b')
WALKED = ("/mirror", "/scope", "/sample", "/guess")  # the report, its hero screens, the sample


def walk(client: TestClient, start: tuple[str, ...]) -> dict[str, str]:
    """Every report page reachable from these by a link (the report's own pages only)."""
    seen: dict[str, str] = {}
    queue = list(start)
    while queue:
        path = queue.pop(0)
        if path in seen or not (path == "/" or urlsplit(path).path.startswith(WALKED)):
            continue
        response = client.get(path, follow_redirects=False)
        seen[path] = response.text if response.status_code == 200 else ""
        if response.status_code in (301, 302, 303, 307):
            queue.append(response.headers["location"])
        elif response.status_code == 200:
            queue.extend(P._links(response.text))
    return seen


def signed_in(engine) -> dict[str, str]:
    client = worlds.client_from(worlds.demo(), engine)
    assert client is not None
    starts = ("/", "/mirror", "/mirror/reveal")
    starts += tuple(f"/mirror/chapter/{c.number}" for c in SM.CHAPTERS)
    starts += tuple(SM.hero_href(h.key) for h in SM.HEROES)
    return walk(client, starts)


def sample() -> dict[str, str]:
    starts = ("/sample", *(f"/sample/chapter/{c.number}" for c in SM.CHAPTERS))
    starts += tuple(f"/sample/hero/{h.key}" for h in SM.HEROES)
    return walk(worlds.signed_out(), starts)


def drawn_on(pages: dict[str, str]) -> set[str]:
    return {path for path, html in pages.items() if DIAL.search(html)}


def chapters_list_their_facts(pages: dict[str, str], prefix: str) -> None:
    """Gate line 2: a chapter page still lists its facts, each opening its page, with no dial."""
    for c in SM.CHAPTERS:
        html = pages[f"{prefix}/chapter/{c.number}"]
        assert html, f"chapter {c.number} opens"
        assert not DIAL.search(html)
        for fact in c.facts:
            assert re.search(
                rf'<a class="story-card[^"]*" href="{prefix}/fact/{fact.key}[?"]', html
            ), (
                c.number,
                fact.key,
            )


def test_signed_in_only_scope_home_draws_the_dial(engine):
    pages = signed_in(engine)
    assert len(pages) > 20, "the walk reached the report's pages"
    for h in SM.HEROES:
        assert pages[SM.hero_href(h.key)], h.key
    assert drawn_on(pages) == {"/mirror"}
    assert (
        len(DIAL.findall(pages["/mirror"])) == 2
    )  # phone and desktop; CSS shows the one that fits
    chapters_list_their_facts(pages, "/mirror")
    # The reveal shows his guess against the figure, with no dial drawn.
    reveal = pages["/mirror/reveal"]
    assert reveal and not DIAL.search(reveal)
    figure = re.search(r'<p class="reveal__share num">(.*?)</p>', reveal, re.DOTALL)
    assert figure and re.search(r"\d", figure.group(1)), "the figure his guess is read against"


def test_on_the_sample_only_its_home_draws_the_dial():
    pages = sample()
    assert len(pages) > 20, "the walk reached the sample's pages"
    for h in SM.HEROES:
        assert pages[f"/sample/hero/{h.key}"], h.key
    assert drawn_on(pages) == {"/sample"}
    assert len(DIAL.findall(pages["/sample"])) == 2
    chapters_list_their_facts(pages, "/sample")
