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

**Each wedge a figure a trade** (rikk's review of Scope's first page, 26 Dec 2026): only the
centre prints a whole result. A group with two sides prints its lower side's figure a trade
(``Side.per_trade``, the figure its screen prints beside the total) with "a trade" under it, so
no wedge reads like the centre; Wins and losses keeps its count ("29 of 100").

**The story under the dial** reads each group's two sides a trade, the lower first, with their
split bar (``per_trade``), and Wins and losses' win rate against its break-even as its page's
bar prints them. Still no new figure.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import cast

from services.production.api import charts, formatting
from services.production.api import heroes as H
from services.production.api import scope_facts as SF
from services.production.api import scope_map as SM
from services.production.mirror import metrics as mx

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

CLOCK = "clock"
"""The hero screen whose hours give the rest of the dial its busiest and most-a-trade hours."""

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


def _hint(screen: H.Screen, missing) -> str:
    """The wedge's hint: the screen's title and its blocks, leaving off any that reads a field
    this record lacks (the screen itself says the missing state in that block's place)."""
    shown = [
        b.title
        for b in screen.blocks
        if not (missing and SM.missing_for(f"block:{b.key}", missing))
    ]
    return f"{screen.hero.title}: " + ", ".join(shown)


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
        "hint": _hint(screen, missing),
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
        **per_trade(aha.sides),
    }


def per_trade(sides) -> dict:
    """The two sides a trade, the lower first (a tie keeps the page's order), their split bar,
    and how a sentence names them; nothing when a side has no trades. Two sides of one book
    ("NIFTY options · 10:00", "NIFTY options · 09:00") name the book once, before both."""
    if any(s.per_trade is None for s in sides):
        return {"pt_sides": None}
    pair = sorted(sides, key=lambda s: s.per_trade)
    first, second = pair[0].label, _mid_sentence(pair[1].label)
    book = None
    head_a, sep, tail_a = pair[0].label.partition(" · ")
    head_b, _, tail_b = pair[1].label.partition(" · ")
    if sep and head_a == head_b and tail_a and tail_b:
        book, first, second = head_a, tail_a, tail_b
    return {
        "pt_sides": pair,
        "pt_split": charts.split_bar([s.per_trade for s in pair]),
        "pt_book": book,
        "pt_first": first,
        "pt_second": second,
    }


def _mid_sentence(label: str) -> str:
    """A side's label as it reads after a semicolon: "After a loss" as "after a loss"; a label
    that opens on a name or a figure ("NIFTY options", "1–2 trades") as it is."""
    if len(label) > 1 and label[0].isupper() and label[1].islower():
        return label[0].lower() + label[1:]
    return label


def wins_item(g: Group, screen: H.Screen, book_math: list, missing=frozenset()) -> dict:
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
        "hint": _hint(screen, missing),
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
        # its win rate and break-even as the page's bar writes them, for one sentence
        "win": _of_100(whole.win_percent, whole.break_even_percent),
        "need": _of_100(whole.break_even_percent, whole.win_percent),
        "line": bar["line"],
        "sentence": carried["rupees"] if carried else bar["counts"],
    }


def _of_100(rate, other) -> str:
    """A rate as the bar writes it beside the other, the "of 100" left to the sentence."""
    return formatting.out_of_a_hundred_beside(rate, other).removesuffix(" of 100")


def holds(book_math: list, book: str, trips: list[mx.Trip]) -> dict | None:
    """The book's losers' and winners' typical (median) holds as the math page's table prints
    them (``MathRow``), each opening that side's trades in the book on the math page's list.
    None where a trade has no times (a hold needs both), where the row is under its minimum (no
    hold is set), or for the pooled "Other options", which no one book filter opens."""
    whole = next(b.whole for b in book_math if b.whole.label == book)
    losers, winners = whole.losers_median_seconds, whole.winners_median_seconds
    if mx.untimed(trips) or losers is None or winners is None or book == mx.OTHER_OPTIONS:
        return None
    return {
        "losers": losers,
        "winners": winners,
        "losers_href": SM.see_all_href("math", book=book, result="losers"),
        "winners_href": SM.see_all_href("math", book=book, result="winners"),
    }


def _hour_said(book: str, h: mx.ClockHour) -> dict:
    return {
        "label": f"{h.hour:02d}:00",
        # to the nearest rupee, as the clock screen's sides print it (Side.per_trade), so the
        # line and the clock wedge say one figure for one hour
        "per_trade": formatting.nearest_rupee(h.per_trade),
        "href": SM.see_all_href("clock", book=book, hour=h.hour),
    }


def busiest_hour(clocks: list[mx.BookClock]) -> dict | None:
    """In the book the clock page leads with (``mx.lead_clock``), the hour he opened the most
    trades in (the earlier on a tie) and the hour that came to the most a trade among those the
    clock does not hatch (the earlier on a tie), each at its figure a trade as the clock screen
    prints it, opening that hour's trades. Both read off the clock's own hours; nothing is
    counted here. None with no clock, or when the busiest hour is itself under the hatch."""
    lead = mx.lead_clock(clocks)
    if lead is None:
        return None
    busiest = min(lead.hours, key=lambda h: (-h.trips, h.hour))
    if busiest.small_sample:
        return None
    best = min((h for h in lead.hours if not h.small_sample), key=lambda h: (-h.per_trade, h.hour))
    return {
        "book": lead.book,
        "busiest": _hour_said(lead.book, busiest),
        "best": None if best is busiest else _hour_said(lead.book, best),
    }


def _hero_group(g: Group, record: H.Record, earlier: H.Record | None) -> dict:
    key = cast(str, g.hero)
    missing = SM.fields_missing(record.trips)
    lacks = SM.missing_for(f"hero:{key}", missing)
    if lacks:
        return missing_item(g, lacks)
    if key == WINS_AND_LOSSES:
        item = wins_item(g, H.build(key, record, earlier), record.context["book_math"], missing)
        if not item["state"]:
            item["holds"] = holds(record.context["book_math"], item["book"], record.trips)
        return item
    then = None
    if earlier is not None and earlier.trips:
        then = lambda: H.BUILDERS[key].blocks(earlier)  # noqa: E731
    item = hero_item(g, H.build(key, record, earlier), then, missing)
    if key == CLOCK and not item["state"]:
        item["slots"] = busiest_hour(record.context["clocks"])
    return item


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


def wedge(item: dict) -> dict:
    """A group as its wedge prints it: two sides, the lower side's figure a trade, "a trade"
    under it; any other group as it is."""
    low = item.get("low")
    if item.get("state") or low is None or low.per_trade is None:
        return item
    return {
        **item,
        "figure": formatting.rupees(low.per_trade),
        "label": "a trade",
        "phone_label": "a trade",
    }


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
            for i in map(wedge, items)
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
