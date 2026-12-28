"""Hero screens: the frame every screen fills, and one builder per screen.

The frame (``templates/scope/hero/frame.html``) draws four parts, in this order: the aha, the
blocks, the numbers to remember (two or three), and the place for "Set this as my rule". A
screen is declared in ``scope_map.HEROES``; this module builds it with the ``Builder``
registered under its key. Ruled by the founder on 17 Dec 2026, in place of the frame and the
map that are not built yet.

**No new calculation.** A builder reads figures that a page already works out (the clock page's
``scope_facts.facts``, Your numbers' ``numbers.*``) and hands them to the block's partial as they
are. Where a block's page prints two sides, the block names those two printed figures as its
``sides``; that is all the aha rule reads. The rule picks a block. It works out no figure.

**Adding a screen** (the next three stack on this):

1. declare ``Hero(key, title, chapter)`` in ``scope_map.HEROES``;
2. here, write ``_<key>_blocks(record) -> list[Block]`` and ``_<key>_remember(record) ->
   list[Remember]``, and ``register("<key>", blocks=..., remember=...)``;
3. one small partial per block under ``templates/scope/hero/<key>/``; each draws its headline,
   its form (``scope/hero/_forms.html``: split bar, count meter; ``charts.diverging_bars``),
   the line that opens its trades, saying which they are (``Block.which``: "40 trades you
   opened and closed the same day"), and its figures as a folded table. Its partial draws that
   line with ``behind(b.trades, b.href, b.which)``;
4. the screen's question ("Does this match your trading?"), the info button and the Period and
   Book line come with the frame: nothing to add. Add a row for it to the handoff's table of
   hero screens (``docs/product/scope_engineering_handoff_v1.md``, "Hero screens").

``remember`` is also run on the earlier reading's trades, when there is one, so each number can
say what it was (``Remember.was``): keep it to figures that need nothing but the trades.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from datetime import time
from decimal import Decimal
from typing import cast

from markupsafe import Markup

from services.production.api import before_clicked, charts, formatting, wins_gap
from services.production.api import books_chart as BK
from services.production.api import numbers as N
from services.production.api import scope_facts as SF
from services.production.api import scope_map as SM
from services.production.api import trade_list as TL
from services.production.api.figures import Figure
from services.production.ctr.adapters import units
from services.production.ctr.profiles import registry as profiles
from services.production.market import stored_reasons
from services.production.mirror import loader
from services.production.mirror import metrics as mx
from services.production.mirror import prior_minute as pm
from services.shared.conditions import b2_shuffle
from services.shared.market.series import EVENING_OPENS

# ---------- the frame ----------


@dataclass(frozen=True)
class Side:
    """One of the two sides a block's own page prints: a figure, its trades, where they open."""

    label: str
    net: Decimal
    trades: int
    href: str | None
    enough: bool
    """Past its page's own too-few mark (the clock's hatch, Your numbers' "Too few")."""
    few: str = "trades"
    """What there are too few of when it isn't (a day group counts days)."""
    each: bool = False
    """One of two groups of trades its screen compares like for like: it says "₹X a trade"
    beside its total, and per trade decides which of the two is worse (``Block.worse``)."""

    @property
    def per_trade(self) -> Decimal | None:
        """Its total over its trades, to the nearest rupee (half up); None with no trades."""
        return formatting.nearest_rupee(self.net / self.trades) if self.trades else None


@dataclass(frozen=True)
class PerTrade:
    """One side as Home and the hero screens both print it: per trade, its trades, its total."""

    label: str
    per_trade: Decimal | None
    trades: int
    total: Decimal
    href: str | None
    enough: bool


def _worse_first(sides: tuple[Side, Side]) -> tuple[Side, Side]:
    """The two sides with the worse first: per trade when both are groups compared like for
    like and both have trades (exact, before rounding), else by total. A tie keeps their order."""
    a, b = sides
    if a.each and b.each and a.trades and b.trades:
        flip = b.net / b.trades < a.net / a.trades
    else:
        flip = b.net < a.net
    return (b, a) if flip else (a, b)


def per_trade_sides(sides: tuple[Side, Side]) -> tuple[PerTrade, PerTrade]:
    """Each side's per trade, trade count and total, the worse per trade first: the one place
    the hero screens and Home's Your process read these figures from, so they print the same."""
    low, high = _worse_first(sides)
    first, second = (
        PerTrade(s.label, s.per_trade, s.trades, s.net, s.href, s.enough) for s in (low, high)
    )
    return first, second


@dataclass(frozen=True)
class Block:
    key: str  # its anchor on the screen: #hero-<key>
    title: str  # as its own page heads it
    partial: str  # the template that draws it
    data: dict = field(default_factory=dict)
    sides: tuple[Side, Side] | None = None
    trades: int = 0  # how many trades the line under it opens
    href: str | None = None  # where they open; None when no one list holds them
    in_aha: bool = True
    """False for a block that tells rather than compares (a story): never the aha, even first."""
    aha_partial: str | None = None
    """For a block with no two sides: what the aha draws when it picks it, a figure and a
    sentence from the block's own data."""
    which: str = ""
    """Which trades those are, after the count: "40 trades <which>" (the founder's note 46 on
    "The trades behind this": "Behind what?? unclear."). Words, never a figure."""

    @property
    def gap(self) -> Decimal | None:
        """The rupee gap between its two sides, when both have enough trades; else None."""
        if self.sides is None or not all(s.enough for s in self.sides):
            return None
        return abs(self.sides[0].net - self.sides[1].net)

    @property
    def per_trade(self) -> bool:
        """Its two sides are groups of trades compared like for like (each says per trade)."""
        return self.sides is not None and all(s.each and s.trades for s in self.sides)

    @property
    def worse(self) -> Side | None:
        """The side it calls worse: the lower per trade when it compares per trade, else the
        lower figure (the first on a tie). Never the lower total against per trade."""
        return _worse_first(self.sides)[0] if self.sides else None

    @property
    def shown(self) -> tuple[Side, Side] | None:
        """Its two sides as the aha says them: the worse per trade first when it compares per
        trade; else in its page's order."""
        if not self.sides or not self.per_trade:
            return self.sides
        return _worse_first(self.sides)

    def _bar(self, sides) -> list[dict]:
        if not sides:
            return []
        return charts.split_bar([s.net / s.trades if self.per_trade else s.net for s in sides])

    @property
    def split(self) -> list[dict]:
        """Its two sides as the split bar draws them: per trade when it compares per trade."""
        return self._bar(self.sides)

    @property
    def shown_split(self) -> list[dict]:
        """The split bar of its sides in the aha's order."""
        return self._bar(self.shown)


@dataclass(frozen=True)
class Count:
    """k of n, as its page counts them: ink, never coloured (``charts.count_meter``). ``said``
    finishes "k of n ..."; each count opens its trades where one list holds exactly them."""

    k: int
    n: int
    said: str
    k_href: str | None = None
    n_href: str | None = None
    enough: bool = True
    """Past its page's own minimum."""

    @property
    def meter(self) -> dict:
        return charts.count_meter(self.k, self.n)


@dataclass(frozen=True)
class Remember:
    """A number to remember: a rupee figure (``figure``, beside its ``reference``) or a count
    (``count``). ``was`` and ``was_count`` are the same number on the earlier reading."""

    key: str  # matched across readings, so "was" is the same number's earlier value
    label: str
    figure: Side | None
    reference: Side | None = None
    was: Decimal | None = None
    count: Count | None = None
    was_count: Count | None = None
    line: str = ""  # what a count is of, under it; else "k of n" and the count's own words
    subject: str | None = None
    """What the number is of, when that can change between readings (which hour, which run,
    which day): "was" names the earlier one when it differs. None for a fixed subject."""
    was_subject: str | None = None


@dataclass(frozen=True)
class Record:
    """What a builder reads: the trades under the report filter, their import, the record's
    context (``scope_facts.record_context``), their expiries and the page's query."""

    trips: list[mx.Trip]
    imp: object
    context: dict
    expiries: dict
    query: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class Builder:
    blocks: Callable[[Record], list[Block]]
    remember: Callable[[Record], list[Remember]]
    once: bool = False


@dataclass(frozen=True)
class Screen:
    hero: SM.Hero
    blocks: list[Block]
    remember: list[Remember]
    aha: Block
    once: bool = False
    """The foot says each number once: a number to remember is its card alone (its figure, what
    it is of and its trades, with no second side), and the rule place does not repeat the aha's
    sentence, which the aha already says. Off for every screen that has not asked for it."""


BUILDERS: dict[str, Builder] = {}
REMEMBER_MOST = 3


def register(key: str, *, blocks, remember, once: bool = False) -> None:
    BUILDERS[key] = Builder(blocks, remember, once)


def pick_aha(blocks: list[Block]) -> Block:
    """The block with the largest gap in rupees between the two sides its page prints, among
    those with enough trades on both; with none, the first block that compares (a story block
    tells, so it is never the aha). A tie goes to the earlier. Which of its sides is worse is the
    block's own reading (``Block.worse``): per trade where it compares groups of unequal size, so
    the aha never calls a side worse by total when per trade says otherwise."""
    eligible = [b for b in blocks if b.in_aha] or blocks
    best = None
    for b in eligible:
        # best is only ever set to a block whose gap is not None (the line below)
        if b.gap is not None and (best is None or b.gap > cast(Decimal, best.gap)):
            best = b
    return best if best is not None else eligible[0]


def with_was(now: list[Remember], before: list[Remember] | None) -> list[Remember]:
    """Each number beside the same number on the earlier reading, where it has one; and, when
    its subject changed (another hour, run or day), the earlier subject, so "was" compares like
    with like in words ."""
    if not before:
        return now
    earlier = {r.key: r for r in before}
    out = []
    for r in now:
        e = earlier.get(r.key)
        out.append(
            replace(
                r,
                was=e.figure.net if e and e.figure and r.figure else None,
                was_count=e.count if e and e.count and r.count else None,
                was_subject=(
                    e.subject
                    if e and r.subject is not None and e.subject and e.subject != r.subject
                    else None
                ),
            )
        )
    return out


def build(key: str, record: Record, earlier: Record | None = None) -> Screen:
    builder = BUILDERS[key]
    blocks = builder.blocks(record)
    SM.fields_of(f"hero:{key}")  # TICKET-1464: a screen and each of its blocks are tagged
    for b in blocks:  # with the fields they read before they can be shown
        SM.fields_of(f"block:{b.key}")
    remember = builder.remember(record)[:REMEMBER_MOST]
    before = builder.remember(earlier) if earlier is not None and earlier.trips else None
    return Screen(SM.HERO[key], blocks, with_was(remember, before), pick_aha(blocks), builder.once)


# ---------- reading two sides off a page's rows ----------


def _row_side(row: dict, each: bool = False) -> Side:
    """A Your numbers row as a side: its figure, its trades, its link, and whether it reached
    the "made money" minimum (below it the page says "Too few")."""
    return Side(
        row["name"], row["net"], row["trades"], row["href"], row["rate"] is not None, each=each
    )


def _ends(sides: list[Side]) -> tuple[Side, Side] | None:
    """The lowest and the highest of the figures a page prints, lowest first: its two ends."""
    if len(sides) < 2:
        return None
    low = min(sides, key=lambda s: s.net)
    high = max(sides, key=lambda s: s.net)
    return (low, high) if low is not high else None


def _all_trades_href(left_out: int) -> str | None:
    """Every trade the report reads, when none of them is left out of the block."""
    return None if left_out else SM.see_all_href(N.EVERY_TRADE)


# ---------- Where your money went ----------
# The ticket's gate, accepted by the founder: three blocks in this order, each drawn from a page
# that already prints it. The books as one chart (home's own, books_chart.build with home's
# arguments); the five best days beside the five worst (the two pages' sums, and the best-days
# page's picture of the ten); then each book as the wins-and-losses page prints it (its rate
# against break-even, its winners' and losers' holds, its years). Nothing is counted here.


_WHICH_MONEY = {
    "books": "in every book on the chart",
    "days": "on your five best days and your five worst",
    "each-book": "in your {book} book",
}
"""Which trades each money block's line opens, named (the founder's note 46): every book's on
the chart, the ten days', and one book's, under that book's own name."""


def _book_sides(ctx: dict) -> tuple[Side, Side] | None:
    """The books as home prints them (formatting.printed_books on the verdict): the lowest and
    the highest, each opening its trades. A book has enough when the books chart draws it with a
    win rate (wins_gap's rule); a hatched book is too few."""
    verdict = mx.verdict(ctx["trips"], ctx.get("chosen_book"))
    nets = formatting.printed_books(verdict, ctx["share"].total, ctx.get("record_books"))["books"]
    rated = {bar["book"] for bar in wins_gap.view(ctx["book_math"])["bars"]}
    return _ends(
        [
            Side(b.label, net, b.trades, BK._trades_href(b.label), b.label in rated)
            for b, net in zip(verdict.books, nets, strict=True)
        ]
    )


def _money_books(r: Record) -> Block:
    ctx = r.context
    verdict = mx.verdict(ctx["trips"], ctx.get("chosen_book"))
    chart = BK.build(  # exactly as home builds it (scope_facts.home_context)
        verdict,
        ctx["share"].total,
        ctx.get("record_books"),
        ctx["book_math"],
        ctx["trips"],
        ctx.get("printed_history"),
        ctx.get("chosen_period", "all"),
    )
    return Block(
        "books",
        "Your books",
        "scope/hero/money/_books.html",
        {"books_chart": chart},
        _book_sides(ctx),
        sum(b.trades for b in verdict.books),
        SM.see_all_href(N.EVERY_TRADE),
        which=_WHICH_MONEY["books"],
    )


def _five_days(ctx: dict) -> tuple[Side, Side] | None:
    """The worst-days page's sum and the best-days page's, each under the page's own name and
    opening that page's trades. Under five counted days the two are the same days: no sides. The
    two fives are apart only with ten days (the best-days page's picture needs as many), so with
    fewer each is too few days."""
    worst, best = ctx["worst_days"], ctx["best_days"]
    counted = len(worst.days)
    if counted < 5:
        return None
    apart = len({d.trading_day for d in (*worst.days, *best.days)}) >= 10

    def side(key: str, five: mx.FiveWorstDays) -> Side:
        trades = len(SM.trades_behind(key, ctx))
        return Side(
            SM.title_of(key, counted),
            five.sum,
            trades,
            SM.see_all_href(key) if trades else None,
            apart,
            "days",
        )

    return side("worst-days", worst), side("best-days", best)


def _money_days(r: Record) -> Block:
    ctx = r.context
    sides = _five_days(ctx)
    picture = SF._ten_days(ctx, SM.fact_href("best-days", lens=False)) if sides else None
    return Block(
        "days",
        "Your best and worst days",
        "scope/hero/money/_days.html",
        {
            "picture": picture,
            # The ten days are drawn on the clock each trade closed at: with no times, no picture.
            "no_times": bool(sides) and SF.ten_days_untimed(ctx),
            "f": SM.NO_TIMES_STATE,
            "days_have": ctx["same_day_days"],
            "held": ctx["held_past_day"],
            "held_href": ctx["held_href"],
        },
        sides,
        sum(s.trades for s in sides) if sides and picture else 0,
        None,  # no one list holds both fives: each side opens its own
        which=_WHICH_MONEY["days"],
    )


def _minutes(seconds: int) -> Markup:
    return formatting._FIGURE_FILTERS["minutes"](Figure(seconds, "seconds"))


def _holds(w: mx.MathRow) -> list[dict]:
    """The book's winners' and losers' median holds as the math page writes them, as ink bars
    (a time is not rupees)."""
    if w.winners_median_seconds is None or w.losers_median_seconds is None:
        return []
    rows = [("Winners", w.winners_median_seconds), ("Losers", w.losers_median_seconds)]
    widths = charts.ink_widths([Decimal(v) for _, v in rows])
    return [
        {"label": label, "said": _minutes(v), "unit": "min", "width": width}
        for (label, v), width in zip(rows, widths, strict=True)
    ]


def _money_each_book(r: Record) -> Block:
    """Each book the wins-and-losses page counts (``book_math``), in its order: its
    rate against break-even (wins_gap's bar and years, drawn only past the page's minimum), its
    break-even and its holds in the page's own sentences, and its years in the page's own
    table. A book under the minimum shows its row, which says there are not enough trades."""
    ctx = r.context
    book_math = ctx["book_math"]
    wg = wins_gap.view(book_math)
    bars = {b["book"]: b for b in wg["bars"]}
    years = {y["book"]: y for y in wg["years"]}
    every = {b.label: b.trades for b in mx.verdict(ctx["trips"], None).books}
    books = []
    for book in book_math:
        w = book.whole
        trades = every.get(w.label) or sum(1 for t in ctx["trips"] if mx.trade_book(t) == w.label)
        books.append(
            {
                "book": book,
                "whole": w,
                "bar": bars.get(w.label),
                # A line through one year is a single point: the table says it, the chart waits
                # for a second year.
                "years": years.get(w.label) if len(book.years) >= 2 else None,
                "one_year": len(book.years) == 1,
                "holds": _holds(w),
                "no_times": bool(w.decided) and not w.timed,  # no trade with times: no hold
                "trades": trades,
                "href": BK._trades_href(w.label),
                "which": _WHICH_MONEY["each-book"].format(book=w.label),
            }
        )
    return Block(
        "each-book",
        "Each book, from your wins and losses",
        "scope/hero/money/_each_book.html",
        {"books": books, "f": SM.NO_TIMES_STATE},
        None,  # a rate and a time are not two rupee sides: never the aha by its gap
        len(ctx["trips"]),
        SM.see_all_href(N.EVERY_TRADE),
    )


def _money_blocks(r: Record) -> list[Block]:
    return [_money_books(r), _money_days(r), _money_each_book(r)]


def _money_remember(r: Record) -> list[Remember]:
    """Each number once, as its own card: the five worst days' sum, the five best days' sum, and
    the book home prints lowest; each a figure a block prints, opening its trades. With fewer
    than two of those, the worst day, as the worst-days page prints it."""
    ctx = r.context
    out = []
    days = _five_days(ctx)
    if days:
        worst, best = days
        out.append(Remember("worst-five", worst.label, worst))
        out.append(Remember("best-five", best.label, best))
    books = _book_sides(ctx)
    if books:
        low = books[0]
        out.append(Remember("books", low.label, low, subject=low.label))
    if len(out) < 2 and ctx["worst_days"].days:
        d = ctx["worst_days"].days[0]
        day = formatting.day(d.trading_day)
        out.append(
            Remember(
                "worst-day",
                "Your worst day",
                Side(
                    day,
                    d.net,
                    d.trips,
                    f"{SM.fact_href('worst-days', lens=False)}#day-{d.trading_day}",
                    True,
                ),
                subject=day,
            )
        )
    return out


register("money", blocks=_money_blocks, remember=_money_remember, once=True)


# ---------- Scope into your clock ----------

FEW = mx.SMALL_SAMPLE_TRIPS
"""Under this an hour, or a weekday-and-hour cell, is hatched on its own page."""


def _hour(h: int) -> str:
    return f"{h:02d}:00"


def _sessions(symbols: set[str]) -> list[tuple[str, time, time]] | None:
    """The exchange sessions a book's instruments trade in, as their profiles give them: MCX's
    day and evening (its evening opens at 17:00), or one session elsewhere. None when the book's
    instruments do not share one exchange and one session, so nothing is shaded."""
    found = {
        (p.exchange, p.session_start, p.session_end)
        for (_exchange, symbol), p in profiles.load_all(loader.PROFILE_DIR).items()
        if symbol in symbols
    }
    if len(found) != 1:
        return None
    exchange, start, end = found.pop()
    if exchange == "MCX" and start < EVENING_OPENS < end:
        return [("MCX day", start, EVENING_OPENS), ("MCX evening", EVENING_OPENS, end)]
    return [(f"{exchange} session", start, end)]


def _bands(sessions, first: int, last: int) -> list[charts.Band]:
    out = []
    for label, start, end in sessions or []:
        slots = [h - first for h in range(first, last + 1) if start.hour <= h and time(h) < end]
        if slots:
            out.append(charts.Band(slots[0], slots[-1], label))
    return out


def _book_view(c: mx.BookClock, view: dict, symbols: set[str]) -> dict:
    """One book on the clock block: the clock page's own view of it, its bars, and its costliest
    hour (the lowest of the hours it prints, when that lost)."""
    by_hour = {h.hour: h for h in c.hours}
    first, last = min(by_hour), max(by_hour)
    slots = list(range(first, last + 1))
    lowest = min(c.hours, key=lambda h: (h.net, h.hour))
    costliest = lowest if lowest.net < 0 else None
    sessions = _sessions(symbols)
    bars = charts.diverging_bars(
        [
            charts.Bar(
                f"{h:02d}",
                by_hour[h].net if h in by_hour else None,
                few=h in by_hour and by_hour[h].small_sample,
            )
            for h in slots
        ],
        label=f"{c.book}: result by the hour you opened",
        bands=_bands(sessions, first, last),
        marked=slots.index(costliest.hour) if costliest else None,
    )
    return {
        "view": view,
        "bars": bars,
        "costliest": {
            "label": _hour(costliest.hour),
            "net": costliest.net,
            "href": SM.see_all_href("clock", book=c.book, hour=costliest.hour),
        }
        if costliest
        else None,
        "shaded": sessions is not None,
        "few": any(h.small_sample for h in c.hours),
        "href": SM.see_all_href("clock", book=c.book),
    }


def _hour_sides(ctx: dict) -> tuple[Side, Side] | None:
    """The clock block's two sides: in the book where they lie furthest apart, its lowest and
    highest hour among those its page does not hatch. With no book having two such hours, the
    lowest and highest of the book the clock page leads with, marked as too few."""

    def sides(c: mx.BookClock, only_enough: bool) -> list[Side]:
        return [
            Side(
                f"{c.book} · {_hour(h.hour)}",
                h.net,
                h.trips,
                SM.see_all_href("clock", book=c.book, hour=h.hour),
                not h.small_sample,
                each=True,
            )
            for h in c.hours
            if not (only_enough and h.small_sample)
        ]

    found = [e for c in ctx["clocks"] if (e := _ends(sides(c, True)))]
    if found:
        return max(found, key=lambda e: e[1].net - e[0].net)
    lead = mx.lead_clock(ctx["clocks"])
    return _ends(sides(lead, False)) if lead else None


def _clock_by_hour(r: Record, fig: dict) -> Block:
    ctx = r.context
    symbols: dict[str, set[str]] = {}
    for t in mx.same_day_trips(ctx["trips"]):
        symbols.setdefault(mx.trade_book(t), set()).add(t.symbol)
    clocks = {c.book: c for c in ctx["clocks"]}
    books = [
        _book_view(clocks[v["book"]], v, symbols.get(v["book"], set()))
        for v in fig.get("clocks", [])
    ]
    return Block(
        "by-hour",
        "Result by the hour you opened",
        "scope/hero/clock/_by_hour.html",
        {"fact": fig, "books": books, "few_minimum": FEW},
        _hour_sides(ctx),
        sum(c.trips for c in ctx["clocks"]),
        SM.see_all_href("clock"),
        which="you opened and closed the same day",
    )


def _grid_cells(w: dict) -> list[dict]:
    return [
        {**cell, "weekday": row["weekday"]}
        for block in w["blocks"]
        for row in block["rows"]
        for cell in row["cells"]
        if cell["trades"]
    ]


def _no_times(key: str, title: str, partial: str) -> Block:
    """A clock block on a record whose file gave no times: the state in place of its figures."""
    return Block(key, title, partial, {"no_times": True, "f": SM.NO_TIMES_STATE}, in_aha=False)


def _clock_grid(r: Record) -> Block:
    if r.trips and not mx.timed_trips(r.trips):
        return _no_times("grid", "When you trade", "scope/hero/clock/_grid.html")
    days = r.query.get("days", "all")
    # Weekday by hour needs the hour: a trade the file gave no time is in no cell.
    w = N.when(
        mx.timed_trips(r.trips),
        r.expiries,
        days=days,
        has_expiry=N.has_expiry(r.trips, r.expiries),
        nets=SM.printed(r.context),
    )
    cells = _grid_cells(w)
    costliest = min(cells, key=lambda c: (c["net"], c["hour"]), default=None)
    if costliest is not None and costliest["net"] < 0:
        costliest = {**costliest, "label": f"{costliest['weekday']} {_hour(costliest['hour'])}"}
    else:
        costliest = None
    w["marked"] = (costliest["weekday"], costliest["hour"]) if costliest else None
    chip = {"days": w["days"]} if w["days"] != "all" else {}
    return Block(
        "grid",
        "When you trade",
        "scope/hero/clock/_grid.html",
        {"when": w, "costliest": costliest},
        _ends(
            [
                Side(
                    f"{c['weekday']} {_hour(c['hour'])}",
                    c["net"],
                    c["trades"],
                    c["href"],
                    True,
                    each=True,
                )
                for c in cells
                if not c["hatched"]
            ]
        ),
        sum(c["trades"] for c in cells),
        SM.see_all_href(N.EVERY_TRADE, **chip),
        which="in the grid, by the weekday and hour you opened them",
    )


_COUNTED_AS = {"first-30": "opening", "overnight": "overnight"}
"""The list's ``counted`` value for each block that can set trades apart."""


_WHICH_ROWS = {
    "first-30": "in your first 30 minutes and the rest",
    "overnight": "held past the day or closed the same day",
}
"""Which trades each two-row block's line opens: its two rows' trades, named."""


def _two_rows(key: str, title: str, partial: str, data: dict, left_out: int) -> Block:
    """Two rows of Your numbers as a split. When some trades are set apart, its trades open
    as exactly the ones the block counted (the list's quiet ``counted`` filter)."""
    rows = data["rows"]
    return Block(
        key,
        title,
        partial,
        data,
        (_row_side(rows[0], each=True), _row_side(rows[1], each=True)),
        sum(row["trades"] for row in rows),
        SM.see_all_href(N.EVERY_TRADE, counted=_COUNTED_AS[key])
        if left_out
        else _all_trades_href(0),
        which=_WHICH_ROWS[key],
    )


_FACTS = "_hero_facts"
"""Where a record's context keeps its facts once a hero screen has worked them out."""


def _facts(r: Record) -> dict[str, dict]:
    """``scope_facts.facts`` for this record, worked out once per context: Home builds every
    hero screen's group on one context, and each used to work all the facts out again. Hero
    screens only read them."""
    memo = r.context.get(_FACTS)
    if memo is None or memo[0] is not r.imp:
        memo = (r.imp, SF.facts(r.context, r.imp))
        r.context[_FACTS] = memo
    return memo[1]


HELD_TITLE = "Held past the day"
"""The held block's words, as Home and every page name the one held set (``mx.held_past_day``)."""

HELD_WHOLE = "held_whole"
"""Where a record's context keeps how many positions his whole record held past the day, when
the screen reads a part of it (routes_hero), so the held block says the part against the whole."""


def _clock_blocks(r: Record) -> list[Block]:
    fig = _facts(r)["clock"]
    printed = SM.printed(r.context)
    timed = mx.timed_trips(r.trips)  # the minutes after the open need a time
    first = N.first_half_hour(timed, printed)
    held = N.overnight(r.trips, printed, r.context.get(HELD_WHOLE))
    first_30 = (
        _no_times("first-30", "Your first 30 minutes", "scope/hero/clock/_first_30.html")
        if r.trips and not timed
        else _two_rows(
            "first-30",
            "Your first 30 minutes",
            "scope/hero/clock/_first_30.html",
            first,
            first["left_out"],
        )
    )
    return [
        _clock_by_hour(r, fig),
        _clock_grid(r),
        first_30,
        _two_rows("overnight", HELD_TITLE, "scope/hero/clock/_overnight.html", held, 0),
    ]


def _clock_remember(r: Record) -> list[Remember]:
    """The costliest hour, the first 30 minutes against the rest, held past the day against the
    same day; the costliest weekday-and-hour when one of those has no trades. Each read off the
    clock page's or Your numbers' own figures."""
    out = []
    printed = SM.printed(r.context)
    hours = [(c, h) for c in r.context["clocks"] for h in c.hours]
    if hours:
        c, h = min(hours, key=lambda ch: (ch[1].net, ch[1].hour))
        if h.net < 0:
            out.append(
                Remember(
                    "costliest-hour",
                    "Your costliest hour",
                    Side(
                        f"{_hour(h.hour)} in {c.book}",
                        h.net,
                        h.trips,
                        SM.see_all_href("clock", book=c.book, hour=h.hour),
                        not h.small_sample,
                    ),
                    subject=f"{_hour(h.hour)} in {c.book}",
                )
            )
    for key, label, rows in (
        (
            "first-30",
            "Your first 30 minutes",
            N.first_half_hour(mx.timed_trips(r.trips), printed)["rows"],
        ),
        ("overnight", HELD_TITLE, N.overnight(r.trips, printed)["rows"]),
    ):
        if rows[0]["trades"]:
            out.append(
                Remember(key, label, _row_side(rows[0], each=True), _row_side(rows[1], each=True))
            )
    timed = mx.timed_trips(r.trips)  # a slot is a weekday and an hour: the hour needs a time
    if len(out) < 2 and timed:
        w = N.when(timed, r.expiries, has_expiry=N.has_expiry(r.trips, r.expiries), nets=printed)
        cells = [c for c in _grid_cells(w) if c["net"] < 0]
        if cells:
            c = min(cells, key=lambda c: (c["net"], c["hour"]))
            out.append(
                Remember(
                    "costliest-slot",
                    "Your costliest slot",
                    Side(
                        f"{c['weekday']} {_hour(c['hour'])}",
                        c["net"],
                        c["trades"],
                        c["href"],
                        not c["hatched"],
                    ),
                    subject=f"{c['weekday']} {_hour(c['hour'])}",
                )
            )
    return out


register("clock", blocks=_clock_blocks, remember=_clock_remember)


# ---------- What you did after a loss ----------
# The founder's ruling 4 of 17 Dec 2026 (in place of the catalogue and the ledger, not built
# yet): each decision block reads the computation its live fact page already runs (back-in,
# size, same-way, down), at the level that page's own gate returns. Nothing here is a new
# figure: the counts are the pages' own, and each side is the list its page opens for that
# group, its trades added up as every list prints them. "Back in within two minutes" across his
# history is not counted anywhere (metrics.RE_ENTRY_SECONDS: a count on one day in one book;
# across days it is pre-registered research), so only the story's own day may say it.

FINDING_CHIP, WATCHING_CHIP, NOT_ENOUGH_CHIP = (
    "A finding",
    "Worth watching",
    "Not enough trades yet",
)
STRIP_MOST = 12
"""The story strip shows this many of the day's trades; the rest of the day folds under them."""


def _group(key: str, ctx: dict, side: str) -> list[mx.Trip]:
    """The trades a fact's list opens for one of its groups (``?after=<side>``), in its order."""
    groups = TL.after_groups(key, ctx)
    return [t for t in SM.trades_behind(key, ctx) if groups.get(t.trip_id) == side]


def _list_side(key: str, ctx: dict, side: str, label: str, enough: bool) -> Side:
    """A group as its list adds up: each trade as every list prints it, opening that list."""
    trades = _group(key, ctx, side)
    nets = SM.printed(ctx)
    return Side(
        label,
        sum((nets[t.trip_id] for t in trades), Decimal(0)),
        len(trades),
        SM.see_all_href(key, after=side) if trades else None,
        enough,
        each=True,
    )


def _sides_table(title: str, sides: tuple[Side, Side]) -> Markup:
    return charts.text_table(
        [
            [s.label, Figure(s.trades, units.noun()), Figure(s.net, "rupees", opens=s.href)]
            for s in sides
        ],
        ["", units.noun().capitalize(), "Result"],
        caption=f"{title}, as numbers",
    )


WHICH_FACT = {
    "back-in": "you opened once an earlier trade that day had closed",
    "size": "you opened once an earlier trade that day had closed, on options and futures",
    "same-way": "paired with the last trade that closed before each on the same day",
    "down": "you opened after two losses in a row",
    "before": "measured in the minute before you bought",
    "after": "measured for 30 minutes after you clicked",
    "after-close": "the market came back past your entry on, after you closed at a loss",
    "next-day": "on the days after your best days, your worst days and your other days",
    "busiest": "you opened and closed on your busiest day",
    "run": "in your longest losing run",
}
"""Which trades a fact's block opens: its page's own list (scope_map.trades_behind), named."""


def _decision(key: str, f: dict, partial: str, data: dict, sides, count: Count, chip) -> Block:
    title = SM.FACTS[key].title
    return Block(
        key,
        title,
        f"scope/hero/after-loss/{partial}",
        {
            "f": f,
            "count": count,
            "chip": chip,
            "table": _sides_table(title, sides) if sides else None,
            **data,
        },
        sides,
        f["trade_count"],
        SM.see_all_href(key) if f["trade_count"] else None,
        which=WHICH_FACT[key],
    )


def _in_state(key: str, f: dict, partial: str) -> Block:
    """A fact in a state (not enough trades, say): its page's own box, no meter, no sides."""
    return Block(key, SM.FACTS[key].title, f"scope/hero/after-loss/{partial}", {"f": f})


def _back_in(ctx: dict, f: dict) -> Block:
    """How fast you went back in (B1): after a loss against after a win or a level trade. Its page
    sets nothing side by side under B1's 30 in each group, and runs no test, so its chip is only
    ever "not enough trades yet"."""
    if f["state"]:
        return _in_state("back-in", f, "_back_in.html")
    nt = ctx["next_trades"]
    least = mx.B1_MINIMUM
    sides = (
        _list_side("back-in", ctx, "loss", "After a loss", len(nt.after_loss) >= least),
        _list_side(
            "back-in",
            ctx,
            "win-or-level",
            "After a win or a flat trade",
            len(nt.comparison) >= least,
        ),
    )
    count = Count(
        sides[0].trades,
        sides[0].trades + sides[1].trades,
        "next trades came right after a loss",
        sides[0].href,
        SM.see_all_href("back-in"),
        nt.back_in_enough,
    )
    return _decision(
        "back-in", f, "_back_in.html", {}, sides, count, None if count.enough else NOT_ENOUGH_CHIP
    )


def _size_chip(f: dict) -> str | None:
    """R12's level as its page says it: a finding only where the page states one (R12 signed and
    sizing up); worth watching; not enough trades yet. Anything else, no chip."""
    if f["size_sentence"]:
        return FINDING_CHIP
    if f["size_level"] == b2_shuffle.WORTH_WATCHING:
        return WATCHING_CHIP
    return NOT_ENOUGH_CHIP if f["size_needs"] else None


def _size(ctx: dict, f: dict) -> Block:
    """Your size after a loss (R12): the next trade's lots after a loss and after a win. Its page
    has no count of size raised; it states the two averages side by side."""
    if f["state"]:
        return _in_state("size", f, "_size.html")
    loss, win = f["groups"]
    sides = (
        _list_side("size", ctx, "loss", loss["label"], loss["enough"]),
        _list_side("size", ctx, "win", win["label"], win["enough"]),
    )
    count = Count(
        sides[0].trades,
        sides[0].trades + sides[1].trades,
        "next trades came right after a loss",
        sides[0].href,
        SM.see_all_href("size"),
        loss["enough"] and win["enough"],
    )
    return _decision("size", f, "_size.html", {}, sides, count, _size_chip(f))


def _same_way(ctx: dict, f: dict) -> Block:
    """Same way again: after a loss, how many next trades went the other way. Its page runs no
    test; under 30 in a group it gives no rate."""
    if f["state"]:
        return _in_state("same-way", f, "_same_way.html")
    nt = ctx["next_trades"]
    least = mx.CLOCK_MINIMUM_TRADES
    loss_n = nt.same_after_loss + nt.other_after_loss
    win_n = nt.same_after_win + nt.other_after_win
    sides = (
        _list_side("same-way", ctx, "loss", "After a loss", loss_n >= least),
        _list_side("same-way", ctx, "win", "After a win", win_n >= least),
    )
    enough = loss_n >= least and win_n >= least
    count = Count(
        nt.other_after_loss,
        loss_n,
        "times after a loss, your next trade went the other way",
        None,  # no list holds only the other way: the n opens every pair after a loss
        sides[0].href,
        enough,
    )
    return _decision(
        "same-way", f, "_same_way.html", {}, sides, count, None if enough else NOT_ENOUGH_CHIP
    )


def _down_chip(f: dict) -> str | None:
    """B2's level as its page says it: a finding only where the page states its sentence."""
    level = f["post_loss_level"]
    if level == b2_shuffle.FINDING:
        return FINDING_CHIP if f["post_loss_sentence"] else None
    if level == b2_shuffle.WORTH_WATCHING:
        return WATCHING_CHIP
    return NOT_ENOUGH_CHIP if level == b2_shuffle.NOT_ENOUGH else None


def _down(ctx: dict, f: dict) -> Block:
    """After two straight losses (B2): of the trades he opened once two had closed, how many came
    right after two losses in a row; each group's result as the chapter's card prints it."""
    if f["state"]:
        return _in_state("down", f, "_down.html")
    tl = ctx["two_losses"]
    needs = f["post_loss_needs"] or {}
    tested = f["post_loss_level"] not in (None, b2_shuffle.NOT_ENOUGH)
    down_href = SM.see_all_href("down") if tl.condition else None
    sides = (
        Side(
            "After two straight losses",
            tl.condition_net,
            tl.condition,
            down_href,
            tested or needs.get("condition") == 0,
            each=True,
        ),
        Side(
            "Your other trades after two had closed",
            tl.comparison_net,
            tl.comparison,
            None,  # no list opens them on their own: the page's list is the first group's
            tested or needs.get("comparison") == 0,
            each=True,
        ),
    )
    count = Count(
        tl.condition,
        tl.population,
        "times, you traded again right after two losses in a row",  # rikk's D9 words
        down_href,
        None,
        tested,
    )
    return _decision("down", f, "_down.html", {"two_losses": tl}, sides, count, _down_chip(f))


def _story_day(ctx: dict) -> str | None:
    """The day with the most trades right after a loss, as How fast you went back in counts
    them; a tie goes to the earlier day."""
    per_day = Counter(t.trading_day for t in ctx["next_trades"].after_loss)
    if not per_day:
        return None
    return max(sorted(per_day), key=lambda d: per_day[d])


def _story(ctx: dict) -> Block:
    """One of his days, told: the day with the most trades right after a loss, each trade in the
    order he opened it, as the run page's rows say them (its time, size and result, and how long
    after the last one closed), with the run page's story lines under it (scope_facts' story
    words on ``metrics.day_story``). The after-a-loss picture, its own ticket, joins above it
    when it lands."""
    title = "One of your days, told"
    day = _story_day(ctx)
    if day is None:
        return Block(
            "story", title, "scope/hero/after-loss/_story.html", {"day": None}, in_aha=False
        )
    trips = ctx["trips"]
    on_day = sorted(
        (t for t in trips if t.trading_day == day), key=lambda t: (t.entry_ts, t.trip_id)
    )
    gaps = mx._gaps(on_day)
    switched = {p.trip.trip_id for p in mx.day_path(on_day).points if p.switched}
    after_loss = {t.trip_id for t in ctx["next_trades"].after_loss}
    numbers = {t.trip_id: i for i, t in enumerate(trips, start=1)}
    nets = SM.printed(ctx)
    steps = [
        {
            **SM.trade(t, numbers[t.trip_id], nets, gaps.get(t.trip_id)),
            "after_loss": t.trip_id in after_loss,
            "switched": t.trip_id in switched,
            "lost": t.is_loss,
        }
        for t in on_day
    ]
    href = f"/mirror/day/{day}"
    return Block(
        "story",
        title,
        "scope/hero/after-loss/_story.html",
        {
            "day": day,
            "href": href,
            "count": Count(
                len(after_loss & {t.trip_id for t in on_day}), len(on_day), "", None, href
            ),
            "steps": steps[:STRIP_MOST],
            "more": steps[STRIP_MOST:],
            "story": SF._story_words(mx.day_story(on_day)),
        },
        trades=len(on_day),
        href=href,
        in_aha=False,
    )


# ---------- the decisions read against the market (the second tier) ----------
# The minute before he bought, after he clicked and after he closed, each as its fact page
# defines it, read from the figures stored off the web app (``ctx["bars"]``,
# ``ctx["bars_after_close"]``): no bar is read here. Each tells: no two sides, never the aha.

BAR_KEYS = ("before", "after", "after-close")

NO_PRICES = stored_reasons.NO_PRICES | frozenset(
    # as the minute-before page words them (before_clicked.WORDS)
    before_clicked.WORDS[r]
    for r in (
        pm.Reason.NO_SERIES,
        pm.Reason.NOT_COVERED,
        pm.Reason.NO_PRIOR_BAR,
        pm.Reason.NO_BAR_TWO_BEFORE,
        pm.Reason.NO_ENTRY_BAR,
        pm.Reason.NO_HORIZON_BAR,
    )
)
"""The stored reasons that mean there were no minute prices for the trade. Any other reason
(waiting for a day, no single direction, the contract month, not worked out yet) is named as
its page names it, never folded into "no minute prices"."""


def _rest(reasons: list[tuple[str, int]]) -> dict | None:
    """The trades its page did not measure, and why, read off the page's own reasons
    : "no minute prices" only when that is every one's reason. None when every
    trade was measured."""
    other = sum(n for _, n in reasons)
    if not other:
        return None
    return {
        "other": other,
        "no_prices": all(reason in NO_PRICES for reason, _ in reasons),
        "reasons": reasons,
    }


def _bar_decision(key: str, f: dict, partial: str, count: Count, rest: dict | None = None) -> Block:
    if f["state"]:
        return replace(_in_state(key, f, partial), in_aha=False)
    return replace(_decision(key, f, partial, {"rest": rest}, None, count, None), in_aha=False)


def _before(ctx: dict, f: dict) -> Block:
    """The minute before you bought: of the trades measured, how many the market had already
    moved his way, the counts and the band its page prints under its rate."""
    v = f["view"]
    b = v["before"]
    return _bar_decision(
        "before",
        f,
        "_before.html",
        Count(b["agreed"], b["measured"], "trades measured"),
        _rest(v["reasons_before"]),
    )


def _after(ctx: dict, f: dict) -> Block:
    """After you clicked: how many trades were measured, of every trade the page reads; its line
    is where his median and the random moments' end at minute 30."""
    v = f["view"]
    return _bar_decision(
        "after",
        f,
        "_after.html",
        Count(
            v["measured"],
            v["measured"] + v["not_measured"],
            "trades measured",
            SM.see_all_href("after") if v["measured"] else None,
        ),
        _rest(v["reasons"]),
    )


def _after_close(ctx: dict, f: dict) -> Block:
    """After you closed: of his measured losing trades, how many the market came back past the
    entry on, as its page and its wedge count them."""
    v = f["view"]
    return _bar_decision(
        "after-close",
        f,
        "_after_close.html",
        Count(
            v["came_back"],
            v["losers"],
            "losing trades came back past your entry",
            SM.see_all_href("after-close") if v["came_back"] else None,
        ),
        _rest(v["reasons"]),
    )


def _no_bars(figs: dict) -> str | None:
    """ "unworked" when none of the three has a figure worked out yet, "no-prices" when they are
    worked out and not one trade was measured by any of them (no minute bars for his trades);
    else None. Read off the views their pages print, nothing counted anew."""
    b, a, c = (figs[k]["view"] for k in BAR_KEYS)
    if b["unworked"] and a["unworked"] and c["unworked"]:
        return "unworked"
    measured = b["before"]["measured"] + b["after"]["measured"] + a["measured"] + c["measured"]
    return "no-prices" if not measured else None


def _bar_blocks(ctx: dict, figs: dict) -> list[Block]:
    """The three, in the tier's order; with no minute bars, one line in their place."""
    none = _no_bars(figs)
    if none:
        return [
            Block(
                "bars",
                "Against the market",
                "scope/hero/after-loss/_no_bars.html",
                {"state": none},
                in_aha=False,
            )
        ]
    return [
        _before(ctx, figs["before"]),
        _after(ctx, figs["after"]),
        _after_close(ctx, figs["after-close"]),
    ]


def _after_loss_blocks(r: Record) -> list[Block]:
    ctx = r.context
    figs = _facts(r)
    return [
        _story(ctx),
        _back_in(ctx, figs["back-in"]),
        _size(ctx, figs["size"]),
        _same_way(ctx, figs["same-way"]),
        _down(ctx, figs["down"]),
        *_bar_blocks(ctx, figs),
    ]


REMEMBER_COUNTS = (
    ("down", ""),  # "k of n times, you traded again ...": the count's own words (D9)
    ("same-way", "After a loss, your next trade went the other way"),
)


def _after_loss_remember(r: Record) -> list[Remember]:
    """The aha's two sides; how many of his trades came right after two losses in a row; how
    many times after a loss his next trade went the other way. Each the page's own figure, so
    the earlier reading's is the same number then."""
    blocks = _after_loss_blocks(r)
    by_key = {b.key: b for b in blocks}
    out = []
    aha = pick_aha(blocks)
    if aha.sides:
        out.append(Remember(aha.key, aha.title, aha.sides[0], aha.sides[1]))
    for key, line in REMEMBER_COUNTS:
        c = by_key[key].data.get("count")
        if c is not None and c.n:
            out.append(Remember(f"{key}-count", by_key[key].title, None, count=c, line=line))
    return out


register("after-loss", blocks=_after_loss_blocks, remember=_after_loss_remember)


# ---------- Scope into your behaviour ----------


def _third_side(t: dict) -> Side:
    """A group of days as Your numbers prints it: its result, its trades, its link, and whether
    it has the days its "made money" column needs (below that the page says "Too few")."""
    return Side(t["label"], t["net"], t["trades"], t["href"], t["rate"] is not None, "days")


def _day_groups(r: Record) -> tuple[dict, tuple[Side, Side] | None]:
    """Your numbers' groups of days by how many trades he took, and its two ends: the days with
    the most trades and the quietest, as the page orders its rows."""
    dt = N.day_trades(r.trips, SM.printed(r.context))
    thirds = dt["thirds"]
    ends = (_third_side(thirds[-1]), _third_side(thirds[0])) if len(thirds) > 1 else None
    return dt, ends


def _behaviour_days(r: Record) -> Block:
    dt, ends = _day_groups(r)
    bars = charts.diverging_bars(
        [charts.Bar(t["label"], t["net"], few=t["rate"] is None) for t in dt["thirds"]],
        label="Your days by how many trades you took: the result of each group",
    )
    return Block(
        "day-trades",
        "Your days by how many trades you took",
        "scope/hero/behaviour/_day_trades.html",
        {
            "day_trades": dt,
            "bars": bars,
            "most": dt["thirds"][-1] if ends else None,
            "quietest": dt["thirds"][0] if ends else None,
            "few": any(t["rate"] is None for t in dt["thirds"]),
        },
        ends,
        sum(t["trades"] for t in dt["thirds"]),
        SM.see_all_href(N.EVERY_TRADE),
        which="on your days in these groups",
    )


def _written(value: Decimal) -> str:
    """A count as its page writes it: whole, or to one decimal (scope_facts._amount's rule)."""
    v = Decimal(value)
    return formatting.count(v) if v == v.to_integral_value() else formatting.lots(v)


def _ink_rows(rows: list[tuple[str, Decimal, str]]) -> list[dict]:
    widths = charts.ink_widths([v for _, v, _ in rows])
    return [
        {"label": label, "said": Figure(_written(v), unit), "unit": unit, "width": width}
        for (label, v, unit), width in zip(rows, widths, strict=True)
    ]


def _behaviour_busiest(r: Record, f: dict) -> Block:
    days = r.context["days"]
    pair = (
        _ink_rows(
            [
                ("Your busiest day", Decimal(days.busiest_trips), "trades"),
                ("Your usual day", Decimal(days.normal_day), "trades"),
            ]
        )
        if not f["state"] and f["story"]
        else []
    )
    return Block(
        "busiest",
        "Your busiest day",
        "scope/hero/behaviour/_busiest.html",
        {
            "fact": f,
            "pair": pair,
            "busiest": days.busiest_trips,
            "usual": days.normal_day,
            "table": charts.text_table(
                [
                    # Written as the bars write it (_written): whole, or to one decimal.
                    [label, Figure(v, units.noun() if v == v.to_integral_value() else "lots")]
                    for label, v in (
                        ("Your busiest day", Decimal(days.busiest_trips)),
                        ("Your usual day", Decimal(days.normal_day)),
                    )
                ],
                ["", units.noun().capitalize()],
                caption="Your busiest day, as numbers",
            )
            if pair
            else None,
        },
        None,
        f["trade_count"],
        SM.see_all_href("busiest"),
        which=WHICH_FACT["busiest"],
    )


def _behaviour_next_day(r: Record, f: dict) -> Block:
    """The day after a big day, as its page counts it: trades a day after his best days, after
    his worst days and on his other days. The page prints counts, not rupees, so it has no two
    rupee sides for the aha to read, and its bars are ink."""
    rows = (
        _ink_rows([(row["label"], row["per_day"], "trades a day") for row in f["rows"]])
        if not f["state"] and all(row["per_day"] is not None for row in f["rows"])
        else []
    )
    return Block(
        "next-day",
        "The day after a big day",
        "scope/hero/behaviour/_next_day.html",
        {"fact": f, "bars": rows},
        None,
        f["trade_count"],
        SM.see_all_href("next-day"),
        which=WHICH_FACT["next-day"],
    )


def _steps(r: Record, trip_ids) -> list[dict]:
    """A run's trades as the run page counts them (metrics.run_story): each trade's figure as
    its day page prints it, and the running result once it closed. The trade after the run is
    not a step of it."""
    story = mx.run_story(r.context["trips"], trip_ids)
    if story is None:
        return []
    printed = r.context["printed"]
    ids = set(trip_ids)
    return [
        {"n": i, "net": printed[t.trip_id], "running": running}
        for i, (t, running) in enumerate(
            ((t, v) for t, v in story.running if t.trip_id in ids), start=1
        )
    ]


def _behaviour_run(r: Record, f: dict) -> Block:
    ctx = r.context
    steps = _steps(r, ctx["run"].trip_ids) if not f["state"] and f["story"] else []
    costliest = (
        _steps(r, ctx["costliest_run"].trip_ids)
        if steps and f["story"]["costliest"] and ctx["costliest_run"].trip_ids
        else []
    )

    def drawn(st: list[dict], label: str):
        return charts.staircase([(s["net"], s["running"]) for s in st], label=label)

    return Block(
        "run",
        "Your longest losing run",
        "scope/hero/behaviour/_run.html",
        {
            "fact": f,
            "steps": steps,
            "stairs": drawn(steps, "Your longest run, trade by trade") if steps else None,
            "costliest_steps": costliest,
            "costliest_stairs": drawn(costliest, "Your costliest run, trade by trade")
            if costliest
            else None,
        },
        None,
        f["trade_count"],
        SM.see_all_href("run"),
        which=WHICH_FACT["run"],
    )


def _behaviour_blocks(r: Record) -> list[Block]:
    fig = _facts(r)
    return [
        _behaviour_days(r),
        _behaviour_busiest(r, fig["busiest"]),
        _behaviour_next_day(r, fig["next-day"]),
        _behaviour_run(r, fig["run"]),
    ]


def _run_days(days: list[str]) -> str:
    """Which run: its day, or its first and last day."""
    if len(days) == 1:
        return formatting.day(days[0])
    return f"{formatting.day(days[0])} to {formatting.day(days[-1])}"


def _behaviour_remember(r: Record) -> list[Remember]:
    """The days with the most trades (against the quietest), the longest losing run, and the
    busiest day's result: each read off Your numbers', the run page's or the busiest page's own
    figures, all from the trades alone."""
    out = []
    _dt, ends = _day_groups(r)
    if ends:
        out.append(
            Remember(
                "most-trades-days",
                "Your days with the most trades",
                *ends,
                subject=ends[0].label,
            )
        )
    ctx = r.context
    run = ctx["run"]
    story = mx.run_story(ctx["trips"], run.trip_ids) if run.trip_ids else None
    if story is not None:
        out.append(
            Remember(
                "longest-run",
                "Your longest losing run",
                Side(
                    f"{SF._days_words(story.days)}, {SF._books_words(story.books)}",
                    story.net,
                    story.length,
                    SM.see_all_href("run"),
                    True,
                ),
                subject=_run_days(story.days),
            )
        )
    days = ctx["days"]
    if days.busiest_day:
        st = mx.busiest_day_story(mx.same_day_trips(ctx["trips"]), days.busiest_day)
        out.append(
            Remember(
                "busiest-day",
                "Your busiest day",
                Side(formatting.day(st.day), st.net, st.trades, SM.see_all_href("busiest"), True),
                subject=formatting.day(st.day),
            )
        )
    return out


register("behaviour", blocks=_behaviour_blocks, remember=_behaviour_remember)


# ---------- Scope into your wins and losses ----------
# Each book the wins-and-losses page counts (30 or more same-day trades), in the page's own order
# (metrics.math_by_book), never by its figures: its win rate against break-even, as the page's
# bar prints it (wins_gap.view) with its "more per winner" from the page's Numbers to carry card;
# its biggest losers; its quick closes (the page's two lines, scope/_math_lines.html). Then the
# card itself. Nothing is worked out here, and break-even has one definition (metrics.break_even).
# No block prints two rupee sides, so the aha is the first block that compares (home standard B3).


def _book_blocks(i: int, book: mx.BookMath, bar: dict | None, carried: dict | None) -> list[Block]:
    w = book.whole
    href = SM.see_all_href("math", book=w.label)
    # Each block opens its own trades, and its count is the page's own count of them: the bar
    # reads every same-day trade of the book; the losers line its losers past the line
    # (mx.is_big_loss); the quick-closes line its winners and losers closed within five minutes
    # (mx.is_quick_close). The trade list's filters of the same names hold exactly those.
    losers = book.biggest_losers.count if book.biggest_losers else 0
    quick = book.quick_closes.closed if book.quick_closes else 0
    out = []
    if bar is not None:
        out.append(
            Block(
                f"even-{i}",
                f"{w.label}: your win rate against break-even",
                "scope/hero/wins-and-losses/_even.html",
                {
                    "bar": bar,
                    "carried": carried,
                    "table": charts.text_table(
                        [
                            ("You won", f"{bar['win']} of 100"),
                            ("Break-even needs", f"{bar['need']} of 100"),
                        ],
                        ("", "Winners in every 100"),
                        caption=f"{w.label}: your win rate against break-even",
                    ),
                },
                None,
                w.trades,
                href,
                aha_partial="scope/hero/wins-and-losses/_even_aha.html",
                which=f"in {w.label} you opened and closed the same day",
            )
        )
    out.append(
        Block(
            f"losers-{i}",
            f"{w.label}: your biggest losers",
            "scope/hero/wins-and-losses/_losers.html",
            {"losers": book.biggest_losers, "above": mx.BIG_LOSS_RUPEES},
            None,
            losers,
            SM.see_all_href("math", book=w.label, big_loss="yes") if losers else None,
            which=f"in {w.label} that lost more than ₹{mx.BIG_LOSS_RUPEES:,.0f}",
        )
    )
    out.append(
        Block(
            f"quick-{i}",
            f"{w.label}: closed within 5 minutes",
            "scope/hero/wins-and-losses/_quick.html",
            {"quick": book.quick_closes, "f": SM.NO_TIMES_STATE},
            None,
            quick,
            SM.see_all_href("math", book=w.label, quick="yes") if quick else None,
            which=f"in {w.label} won or lost and closed within 5 minutes",
        )
    )
    return out


def _wins_blocks(r: Record) -> list[Block]:
    book_math = r.context["book_math"]
    bars = {b["book"]: b for b in wins_gap.view(book_math)["bars"]}
    card = SF.carry_card(book_math)
    carried = {b["book"]: b for b in card["books"]} if card else {}
    counted = [b for b in book_math if b.years]  # the books the page writes up, as it picks them
    out = [
        block
        for i, book in enumerate(counted, start=1)
        for block in _book_blocks(
            i, book, bars.get(book.whole.label), carried.get(book.whole.label)
        )
    ]
    if not out:
        # No book reaches the page's minimum: one block says so, in the words the home standard
        # gives a group with too few trades, and the page's own count of its smaller books.
        out.append(
            Block(
                "too-few",
                NOT_ENOUGH_CHIP,
                "scope/hero/wins-and-losses/_too_few.html",
                {"books": len(book_math), "minimum": mx.BOOK_ROW_MINIMUM},
                None,
                sum(b.whole.trades for b in book_math),
                SM.see_all_href("math"),
                aha_partial="scope/hero/wins-and-losses/_too_few_aha.html",
                which="you opened and closed the same day, in all your books",
            )
        )
    if card:
        out.append(
            Block(
                "carry",
                card["title"],
                "scope/hero/wins-and-losses/_carry.html",
                {"card": card},
                in_aha=False,
            )
        )
    return out


def _wins_remember(r: Record) -> list[Remember]:
    """None: this screen's numbers to carry are the page's own card, its last block."""
    return []


register("wins-and-losses", blocks=_wins_blocks, remember=_wins_remember)
