"""TICKET-1238: the handoff's table of hero screens is the app's own list of them.

The handoff is the build spec and says it wins where others disagree, so a hero screen the app
declares in scope_map.HEROES and the handoff does not list would be built blind, and one it still
lists after the app dropped it would be built again. Its table under "### Hero screens" is read
here and held to scope_map.HEROES: the key, the route, the sample's route, the chapter that links
to it and the screen's title, in order. A screen added to the app turns this red until its row
says so. Same guard as test_handoff_facts.py, for the screens.
"""

from __future__ import annotations

from pathlib import Path

from services.production.api import scope_map

HANDOFF = (
    Path(__file__).resolve().parents[3] / "docs" / "product" / "scope_engineering_handoff_v1.md"
)

HEADING = "### Hero screens"


def rows() -> list[list[str]]:
    lines = HANDOFF.read_text(encoding="utf-8").replace("\r\n", "\n").split("\n")
    starts = [i for i, line in enumerate(lines) if line.startswith(HEADING)]
    assert len(starts) == 1, f"{len(starts)} headings start with {HEADING!r}"
    found: list[list[str]] = []
    for line in lines[starts[0] + 1 :]:
        if line.startswith("|"):
            found.append([c.strip() for c in line.strip().strip("|").split("|")])
        elif found or line.startswith("#"):
            break
    assert len(found) > 2, "no table under the heading"
    return found[2:]


def in_the_app() -> list[list[str]]:
    return [
        [
            f"`{h.key}`",
            f"`{scope_map.hero_href(h.key)}`",
            f"`{scope_map.hero_href(h.key, sample=True)}`",
            str(h.chapter),
            h.screen_title,
        ]
        for h in scope_map.HEROES
    ]


def test_the_table_lists_every_declared_hero_screen_in_order():
    assert rows() == in_the_app()
