"""Home's dial by group, and the "Start here" card under it.

The four wedges are the groups of the signed home standard (docs/product/home_standard_v1.md,
B4), in its order: Behaviour, Decisions, Wins and losses, Clock. The centre is Basics: his
result for the period, as the chapter dial's centre has always said it.

**No new figure.** A group with a hero screen shows that screen's aha, the very object the
screen renders (``heroes.build(...).aha``, picked by ``heroes.pick_aha``): the wedge prints its
lower side, the side the mark is read from. Wins and losses has no block with two rupee sides,
so its wedge prints its aha's own figure, the book's win rate as the page's bar writes it ("16
of 100", wins_gap.view). Nothing here works a figure out.

**The mark** (B4): a hero group is marked when its aha's lower side is a loss; Wins and losses
by B2's strike-rate test, on that book's own rates (its win rate under its break-even). The
first marked group in B4 order keeps its mark and no other does (``scope_facts.mark_first``). A
group whose aha has no block with enough trades on both sides (for Wins and losses, no book at
the page's minimum) shows its name and "Not enough trades yet", and is never marked.

**Start here**: the marked group; with none, the first group in B4 order with enough trades.
Its sentence names both sides with their figures, as its own page prints them, and, where an
earlier reading exists, the same side's figure on that reading. For Wins and losses it is the
aha's own two lines, after its book's name: the bar's line ("16 of 100 · needs 53 of 100 · ...")
and its "more per winner" from the page's Numbers to carry card.

The centre opens "Where your money went" (``BASICS_HREF``).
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
NOT_IN_FILE = "not-in-file"


@dataclass(frozen=True)
class Group:
    name: str
    hero: str | None
    """The hero screen it opens (scope_map.HEROES)."""


GROUPS: tuple[Group, ...] = (
    Group("Behaviour", "behaviour"),
    Group("Decisions", "after-loss"),
    Group("Wins and losses", "wins-and-losses"),
    Group("Clock", "clock"),
)

WINS_AND_LOSSES = "wins-and-losses"
"""The hero screen whose aha is a win rate against break-even, not two rupee sides."""

BASICS_HREF = SM.hero_href("money")
"""Where the centre opens: "Where your money went", the screen the map names for Basics."""

BASICS_PAGE = SM.HERO["money"].screen_title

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


def missing_item(g: Group, fields: list[str]) -> dict:
    """A group whose screen reads a field this record lacks: in its usual place, in the
    existing not-in-file state, naming the field, with no figure. It is words, never a link:
    the page's banner or fix line is the one action."""
    hero = SM.HERO[cast(str, g.hero)]
    said = SM.missing_words(fields)
    return {
        "name": g.name,
        "key": hero.key,
        "href": None,  # a missing-state item is never a link: the page's fix line is the action
        "hint": f"{hero.title}: {said}",
        "label": "",
        "phone_label": "",
        "button": hero.title,
        "was": None,
        "figure": "—",
        "state": NOT_IN_FILE,
        "missing": said,
        "stateWords": SM.dial_words(fields),
        "worse": False,
        "sides": None,
    }


def hero_item(g: Group, screen: H.Screen, earlier=None, missing=frozenset()) -> dict:
    """A hero group's wedge from the screen its hero page renders: the aha's lower side, marked
    when it is a loss. `earlier` gives the earlier reading's blocks, read by the same builder (as
    the screen's numbers to remember are, heroes.with_was), only when asked for."""
    aha, hero = screen.aha, screen.hero
    if missing and SM.missing_for(f"block:{aha.key}", missing):  # the aha: a block with data
        have = [b for b in screen.blocks if not SM.missing_for(f"block:{b.key}", missing)]
        aha = H.pick_aha(have) if have else aha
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
    low = cast(H.Side, aha.worse)  # per trade where the block compares groups (Block.worse)
    was = _same_side(aha, low, earlier()) if earlier is not None else None
    return {
        **base,
        "figure": formatting.rupees(low.net),
        "state": "",
        "worse": low.net < 0,
        "sides": aha.sides,
        # What the two sides count, in the words of the block they come from ("Your days by how
        # many trades you took"): Start here says it above them (rikk's eleventh review).
        "frame": aha.title,
        "low": low,
        "was": was.net if was is not None else None,
    }


def wins_item(g: Group, screen: H.Screen, book_math: list) -> dict:
    """Wins and losses from the screen its hero page renders: its aha is a book's win rate
    against break-even (the page's bar), printed as the bar writes it ("16 of 100") and marked
    when that book's win rate is under its break-even, on the rates themselves (B2, as
    scope_facts.worse reads them). With no book at the page's minimum the aha is the screen's
    "not enough trades" block, and so is the wedge."""
    aha, hero = screen.aha, screen.hero
    base = {
        "name": g.name,
        "key": hero.key,
        "href": SM.hero_href(hero.key),
        "hint": f"{hero.title}: " + ", ".join(b.title for b in screen.blocks),
        "label": "",
        "phone_label": "",
        "button": hero.title,
        "sides": None,
        "was": None,
    }
    bar = aha.data.get("bar") if isinstance(aha.data, dict) else None
    if bar is None:
        return {**base, "figure": "—", "state": NOT_ENOUGH, "worse": False}
    whole = next(b.whole for b in book_math if b.whole.label == bar["book"])
    carried = aha.data.get("carried")
    return {
        **base,
        "figure": f"{bar['win']} of 100",
        "state": "",
        "worse": Decimal(str(whole.win_percent)) < Decimal(str(whole.break_even_percent)),
        "book": bar["book"],  # which book's rate, as the screen's block title names it
        "line": bar["line"],
        "sentence": carried["rupees"] if carried else bar["counts"],
    }


def _hero_group(g: Group, record: H.Record, earlier: H.Record | None) -> dict:
    key = cast(str, g.hero)
    missing = SM.fields_missing(record.trips)
    lacks = SM.missing_for(f"hero:{key}", missing)
    if lacks:
        return missing_item(g, lacks)
    if key == WINS_AND_LOSSES:
        return wins_item(g, H.build(key, record, earlier), record.context["book_math"])
    then = None
    if earlier is not None and earlier.trips:
        then = lambda: H.BUILDERS[key].blocks(earlier)  # noqa: E731
    return hero_item(g, H.build(key, record, earlier), then, missing)


def groups(record: H.Record, earlier: H.Record | None) -> list[dict]:
    """The four groups in B4 order, each with its figure and whether it is marked, each read from
    the screen it opens."""
    items = SF.mark_first([_hero_group(g, record, earlier) for g in GROUPS])
    # the list under the dial sorts by this: items missing a field of the file after the rest
    return [{**i, "rank": 1 if i.get("missing") else 0} for i in items]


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
                **{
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
                },
                "stateWords": i.get("stateWords"),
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
