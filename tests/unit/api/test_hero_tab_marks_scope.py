"""TICKET-1483: a hero screen marks Scope as the current tab, not Rules.

The gate is comment 19471; the ruling is comment 19490 ("1483 Q1: a"): every hero opens from the
Scope dial and its "‹ Home" goes back to /mirror, so a hero screen marks Scope. Set a rule, the
challenge and Today's rules keep marking Rules, as 1350 ruled. The expected tab of every page below
comes from those two comments and from 1350's gate, not from the templates under test.

The phone bottom bar and the laptop top bar are one element (``nav.bottom-nav``, moved to the top by
the desktop media query), so one marked item on the page is the mark in both bars.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from services.production.api import scope_map as SM
from tests.helpers.read_again import send

TEMPLATES = Path("services/production/api/templates")
APP_CSS = Path("services/production/api/static/css/app.css")
DESKTOP = "@media (min-width: 1024px)"
CURRENT = r'href="([^"]+)" aria-current="page"'


def desktop_nav_rule() -> str:
    """The body of the desktop media query's ``.bottom-nav`` rule in app.css."""
    text = APP_CSS.read_text(encoding="utf-8")
    assert DESKTOP in text, "the desktop layout is one media query in app.css"
    start = text.index("{", text.index(DESKTOP)) + 1
    depth, i = 1, start
    while depth:
        depth += {"{": 1, "}": -1}.get(text[i], 0)
        i += 1
    found = re.search(r"(?:^|\n)\s*\.bottom-nav\s*\{([^}]*)\}", text[start : i - 1])
    assert found, "no desktop rule for .bottom-nav"
    return found.group(1)


# Gate line 1, the five dial targets as the ticket names them (comment 19471), each with the title
# its page shows, so a case can't pass on a page that isn't the hero.
HEROES = [
    ("/scope/hero/wins-and-losses", "Your wins and losses, book by book"),
    ("/scope/hero/clock", "Scope into your clock"),
    ("/scope/hero/behaviour", "Scope into your behaviour"),
    ("/scope/hero/after-loss", "What you did after a loss"),  # Decisions
    ("/scope/hero/money", "Where your money went"),  # Basics, from the centre
]


def marked(page: str) -> list[str]:
    return re.findall(CURRENT, page)


@pytest.mark.parametrize(("url", "title"), HEROES)
def test_each_hero_screen_marks_scope(client, engine, url, title):
    send(client)
    resp = client.get(url)
    assert resp.status_code == 200, url
    page = resp.text
    assert f'<h1 class="title">{title}</h1>' in page, url
    # One bar on the page: the phone's bottom bar is the laptop's top bar (gate line 1).
    assert page.count('<nav class="bottom-nav"') == 1, url
    # Scope, and nothing else: never Rules (the negative space of the old mark).
    assert marked(page) == ["/mirror"], url


def test_the_laptop_top_bar_is_the_same_bar():
    """On a laptop the one bar is drawn at the top (desktop media query), so the mark the hero's
    page carries is the laptop's mark too: no second bar exists to mark anything else."""
    assert "order: -1" in desktop_nav_rule()


# Gate line 2: every other page keeps its own tab (1350's gate line 6 for the Rules pages; the
# tab each page belongs to for the rest).
OTHERS = [
    ("/", "/"),
    ("/numbers", "/"),
    ("/mirror", "/mirror"),
    ("/mirror/chapter/1", "/mirror"),
    ("/journals", "/journals"),
    ("/account", "/account"),
    ("/rules", "/rules"),
    ("/rules/set", "/rules"),
    ("/rules/today", "/rules"),
    ("/rules/kept", "/rules"),
    ("/challenge", "/rules"),
]


@pytest.mark.parametrize(("url", "tab"), OTHERS)
def test_every_other_page_keeps_its_own_tab(client, engine, url, tab):
    send(client)
    resp = client.get(url)
    assert resp.status_code == 200, url
    assert marked(resp.text) == [tab], url


# Gate line 3: one place decides a hero's tab. Every hero declared in scope_map is drawn by the one
# route through the one frame, so a hero added there is checked here without a new case.
@pytest.mark.parametrize("key", [h.key for h in SM.HEROES])
def test_every_declared_hero_marks_scope(client, engine, key):
    send(client)
    assert marked(client.get(SM.hero_href(key)).text) == ["/mirror"], key


def test_the_frame_is_the_one_place_a_hero_names_its_tab():
    hero = TEMPLATES / "scope" / "hero"
    setting = [
        p.relative_to(hero).as_posix()
        for p in sorted(hero.rglob("*.html"))
        if re.search(r"{%-?\s*set nav\b", p.read_text(encoding="utf-8"))
    ]
    assert setting == ["frame.html"]
    frame = (hero / "frame.html").read_text(encoding="utf-8")
    assert re.findall(r'{%-?\s*set nav = "(\w+)"', frame) == ["scope"]
    # The route doesn't pass a tab of its own that could disagree with the frame.
    route = Path("services/production/api/routes_hero.py").read_text(encoding="utf-8")
    assert "nav=" not in route
