"""Home's dial by group, and the "Start here" card under it.

The four wedges are the groups of the signed home standard (docs/product/home_standard_v1.md,
B4), in its order: Behaviour, Decisions, Wins and losses, Clock. The centre is Basics: his
result for the period, as the chapter dial's centre has always said it.

**No new figure.** A group with a hero screen shows that screen's aha, the very object the
screen renders (``heroes.build(...).aha``, picked by ``heroes.pick_aha``): the wedge prints its
lower side, the side the mark is read from. Wins and losses shows the patterns answer
(``scope_facts.hub_answers``, chapter 2) until its own hero screen is on main. Nothing here
works a figure out.

**The mark** (B4): a hero group is marked when its aha's lower side is a loss; Wins and losses
by B2's strike-rate test (``scope_facts.worse``). The first marked group in B4 order keeps its
mark and no other does (``scope_facts.mark_first``). A group whose aha has no block with
enough trades on both sides shows its name and "Not enough trades yet", and is never marked.

**Start here**: the marked group; with none, the first group in B4 order with enough trades.
Its sentence names both sides with their figures, as its own page prints them, and, where an
earlier reading exists, the same side's figure on that reading.

Switching a group to its own hero screen, or the centre to its own page, is one line each:
``Group.hero`` below, and ``BASICS_HREF``.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import cast

from services.production.api import formatting
from services.production.api import heroes as H
from services.production.api import scope_facts as SF
from services.production.api import scope_map as SM

NOT_ENOUGH = "not-enough"


@dataclass(frozen=True)
class Group:
    name: str
    hero: str | None
    """The hero screen it opens (scope_map.HEROES), or None for the patterns answer."""


GROUPS: tuple[Group, ...] = (
    Group("Behaviour", "behaviour"),
    Group("Decisions", "after-loss"),
    Group("Wins and losses", None),  # its hero screen's key here once that screen is on main
    Group("Clock", "clock"),
)

WINS_AND_LOSSES_FACT = "math"
"""The page the screen map names for Wins and losses until its hero screen is on main."""

BASICS_HREF = SM.chapter_href(1)
"""Where the centre opens: chapter 1, which holds the basics the map names for it, until the
"Where your money went" screen is on main; then that screen's hero_href."""

BASICS_PAGE = SM.CHAPTERS[0].name

DIAL_SAID = "The Scope: Behaviour, Decisions, Wins and losses and Clock, around your result"
"""The dial read aloud, in place of the chapter dial's "four chapters of your story"."""


def lower(sides) -> H.Side:
    """The side with the lower figure of the two a block's page prints (the first on a tie)."""
    return sides[1] if sides[1].net < sides[0].net else sides[0]


def _same_side(aha: H.Block, side: H.Side, blocks: list[H.Block]) -> H.Side | None:
    """The same side of the same block among another reading's blocks, by block and label."""
    for b in blocks:
        if b.key == aha.key and b.sides:
            for s in b.sides:
                if s.label == side.label:
                    return s
    return None


def hero_item(g: Group, screen: H.Screen, earlier=None) -> dict:
    """A hero group's wedge from the screen its hero page renders: the aha's lower side, marked
    when it is a loss. `earlier` gives the earlier reading's blocks, read by the same builder (as
    the screen's numbers to remember are, heroes.with_was), only when asked for."""
    aha, hero = screen.aha, screen.hero
    base = {
        "name": g.name,
        "key": hero.key,
        "href": SM.hero_href(hero.key),
        "hint": f"{hero.title}: " + ", ".join(b.title for b in screen.blocks),
        "label": "",
        "phone_label": "",
        "button": hero.title,
        "was": None,
    }
    if aha.gap is None or aha.sides is None:
        return {**base, "figure": "—", "state": NOT_ENOUGH, "worse": False, "sides": None}
    low = lower(aha.sides)
    was = _same_side(aha, low, earlier()) if earlier is not None else None
    return {
        **base,
        "figure": formatting.rupees(low.net),
        "state": "",
        "worse": low.net < 0,
        "sides": aha.sides,
        "low": low,
        "was": was.net if was is not None else None,
    }


def _hero_group(g: Group, record: H.Record, earlier: H.Record | None) -> dict:
    key = cast(str, g.hero)
    then = None
    if earlier is not None and earlier.trips:
        then = lambda: H.BUILDERS[key].blocks(earlier)  # noqa: E731
    return hero_item(g, H.build(key, record, earlier), then)


def _patterns_group(g: Group, answer: dict) -> dict:
    fact = SM.FACTS[WINS_AND_LOSSES_FACT]
    base = {
        "name": g.name,
        "key": WINS_AND_LOSSES_FACT,
        "href": SM.fact_href(WINS_AND_LOSSES_FACT, lens=False),
        "hint": f"{fact.title}: {SM.PAGE_LINES[WINS_AND_LOSSES_FACT]}",
        "label": "",
        "phone_label": "",
        "button": fact.title,
        "sides": None,
        "was": None,
    }
    if answer.get("state"):
        return {**base, "figure": "—", "state": answer["state"], "worse": False}
    return {
        **base,
        "figure": answer["wedge"]["figure"],
        "state": "",
        "worse": bool(answer["wedge"].get("worse")),
        "answer": {"number": 2, "answer": answer},
    }


def groups(record: H.Record, earlier: H.Record | None, patterns: dict) -> list[dict]:
    """The four groups in B4 order, each with its figure and whether it is marked. `patterns` is
    chapter 2's answer as home already holds it (scope_facts.hub_answers)."""
    items = [
        _hero_group(g, record, earlier) if g.hero else _patterns_group(g, patterns) for g in GROUPS
    ]
    return SF.mark_first(items)


def start_here(items: list[dict]) -> dict | None:
    """The group the card under the dial opens: the marked one; with none, the first in B4 order
    with enough trades; with none of those, no card."""
    for item in items:
        if item["marked"]:
            return item
    for item in items:
        if not item["state"]:
            return item
    return None


def view(items: list[dict], total: Decimal, gross: bool) -> dict:
    """The home dial's view: the groups as wedges, his result in the centre, opening Basics."""
    caption = (
        ["your result,", "before charges"] if gross else ["your result for", "the whole period"]
    )
    return {
        "kind": "home",
        "items": [
            {
                k: i[k]
                for k in (
                    "name",
                    "figure",
                    "label",
                    "phone_label",
                    "state",
                    "href",
                    "marked",
                    "hint",
                )
            }
            for i in items
        ],
        "centre": {
            "figure": formatting.rupees(total),
            "captionLines": caption,
            "href": BASICS_HREF,
            "hint": f"Basics: {BASICS_PAGE}",
        },
        "said": DIAL_SAID,
        "groups": items,
    }
