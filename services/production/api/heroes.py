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
   "N trades behind this" and its figures as a folded table.

``remember`` is also run on the earlier reading's trades, when there is one, so each number can
say what it was (``Remember.was``): keep it to figures that need nothing but the trades.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from datetime import time
from decimal import Decimal

from services.production.api import charts, formatting
from services.production.api import numbers as N
from services.production.api import scope_facts as SF
from services.production.api import scope_map as SM
from services.production.api.figures import Figure
from services.production.ctr.profiles import registry as profiles
from services.production.mirror import loader
from services.production.mirror import metrics as mx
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


@dataclass(frozen=True)
class Block:
    key: str  # its anchor on the screen: #hero-<key>
    title: str  # as its own page heads it
    partial: str  # the template that draws it
    data: dict = field(default_factory=dict)
    sides: tuple[Side, Side] | None = None
    trades: int = 0  # "N trades behind this"
    href: str | None = None  # where they open; None when no one list holds them

    @property
    def gap(self) -> Decimal | None:
        """The rupee gap between its two sides, when both have enough trades; else None."""
        if self.sides is None or not all(s.enough for s in self.sides):
            return None
        return abs(self.sides[0].net - self.sides[1].net)

    @property
    def split(self) -> list[dict]:
        """Its two sides as the split bar draws them."""
        return charts.split_bar([s.net for s in self.sides]) if self.sides else []


@dataclass(frozen=True)
class Remember:
    key: str  # matched across readings, so "was" is the same number's earlier value
    label: str
    figure: Side
    reference: Side | None = None
    was: Decimal | None = None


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


@dataclass(frozen=True)
class Screen:
    hero: SM.Hero
    blocks: list[Block]
    remember: list[Remember]
    aha: Block


BUILDERS: dict[str, Builder] = {}
REMEMBER_MOST = 3


def register(key: str, *, blocks, remember) -> None:
    BUILDERS[key] = Builder(blocks, remember)


def pick_aha(blocks: list[Block]) -> Block:
    """The block with the largest gap in rupees between the two sides its page prints, among
    those with enough trades on both; with none, the first block. A tie goes to the earlier."""
    best = None
    for b in blocks:
        if b.gap is not None and (best is None or b.gap > best.gap):
            best = b
    return best if best is not None else blocks[0]


def with_was(now: list[Remember], before: list[Remember] | None) -> list[Remember]:
    """Each number beside the same number on the earlier reading, where it has one."""
    if not before:
        return now
    earlier = {r.key: r.figure.net for r in before}
    return [replace(r, was=earlier.get(r.key)) for r in now]


def build(key: str, record: Record, earlier: Record | None = None) -> Screen:
    builder = BUILDERS[key]
    blocks = builder.blocks(record)
    remember = builder.remember(record)[:REMEMBER_MOST]
    before = builder.remember(earlier) if earlier is not None and earlier.trips else None
    return Screen(SM.HERO[key], blocks, with_was(remember, before), pick_aha(blocks))


# ---------- reading two sides off a page's rows ----------


def _row_side(row: dict) -> Side:
    """A Your numbers row as a side: its figure, its trades, its link, and whether it reached
    the "made money" minimum (below it the page says "Too few")."""
    return Side(row["name"], row["net"], row["trades"], row["href"], row["rate"] is not None)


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
    costliest = min(c.hours, key=lambda h: (h.net, h.hour))
    costliest = costliest if costliest.net < 0 else None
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
    )


def _grid_cells(w: dict) -> list[dict]:
    return [
        {**cell, "weekday": row["weekday"]}
        for block in w["blocks"]
        for row in block["rows"]
        for cell in row["cells"]
        if cell["trades"]
    ]


def _clock_grid(r: Record) -> Block:
    days = r.query.get("days", "all")
    w = N.when(r.trips, r.expiries, days=days, has_expiry=N.has_expiry(r.trips, r.expiries))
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
                Side(f"{c['weekday']} {_hour(c['hour'])}", c["net"], c["trades"], c["href"], True)
                for c in cells
                if not c["hatched"]
            ]
        ),
        sum(c["trades"] for c in cells),
        SM.see_all_href(N.EVERY_TRADE, **chip),
    )


def _two_rows(key: str, title: str, partial: str, data: dict, left_out: int) -> Block:
    rows = data["rows"]
    return Block(
        key,
        title,
        partial,
        data,
        (_row_side(rows[0]), _row_side(rows[1])),
        sum(row["trades"] for row in rows),
        _all_trades_href(left_out),
    )


def _clock_blocks(r: Record) -> list[Block]:
    fig = SF.facts(r.context, r.imp)["clock"]
    first = N.first_half_hour(r.trips)
    held = N.overnight(r.trips)
    return [
        _clock_by_hour(r, fig),
        _clock_grid(r),
        _two_rows(
            "first-30",
            "Your first 30 minutes",
            "scope/hero/clock/_first_30.html",
            first,
            first["left_out"],
        ),
        _two_rows(
            "overnight", "Held overnight", "scope/hero/clock/_overnight.html", held, held["shares"]
        ),
    ]


def _clock_remember(r: Record) -> list[Remember]:
    """The costliest hour, the first 30 minutes against the rest, held overnight against the
    same day; the costliest weekday-and-hour when one of those has no trades. Each read off the
    clock page's or Your numbers' own figures."""
    out = []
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
                )
            )
    for key, label, rows in (
        ("first-30", "Your first 30 minutes", N.first_half_hour(r.trips)["rows"]),
        ("overnight", "Held overnight", N.overnight(r.trips)["rows"]),
    ):
        if rows[0]["trades"]:
            out.append(Remember(key, label, _row_side(rows[0]), _row_side(rows[1])))
    if len(out) < 2:
        w = N.when(r.trips, r.expiries, has_expiry=N.has_expiry(r.trips, r.expiries))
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
                )
            )
    return out


register("clock", blocks=_clock_blocks, remember=_clock_remember)


# ---------- Scope into your behaviour ----------


def _third_side(t: dict) -> Side:
    """A group of days as Your numbers prints it: its result, its trades, its link, and whether
    it has the days its "made money" column needs (below that the page says "Too few")."""
    return Side(t["label"], t["net"], t["trades"], t["href"], t["rate"] is not None, "days")


def _day_groups(r: Record) -> tuple[dict, tuple[Side, Side] | None]:
    """Your numbers' groups of days by how many trades he took, and its two ends: the days with
    the most trades and the quietest, as the page orders its rows."""
    dt = N.day_trades(r.trips)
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
        {"fact": f, "pair": pair, "busiest": days.busiest_trips, "usual": days.normal_day},
        None,
        f["trade_count"],
        SM.see_all_href("busiest"),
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
    )


def _behaviour_blocks(r: Record) -> list[Block]:
    fig = SF.facts(r.context, r.imp)
    return [
        _behaviour_days(r),
        _behaviour_busiest(r, fig["busiest"]),
        _behaviour_next_day(r, fig["next-day"]),
        _behaviour_run(r, fig["run"]),
    ]


def _behaviour_remember(r: Record) -> list[Remember]:
    """The days with the most trades (against the quietest), the longest losing run, and the
    busiest day's result: each read off Your numbers', the run page's or the busiest page's own
    figures, all from the trades alone."""
    out = []
    _dt, ends = _day_groups(r)
    if ends:
        out.append(Remember("most-trades-days", "Your days with the most trades", *ends))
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
            )
        )
    return out


register("behaviour", blocks=_behaviour_blocks, remember=_behaviour_remember)
