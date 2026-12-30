"""Home's Account progress: the top of the signed-in Home.

Home reads as one story; this module builds its first card: the trader ID strip, the three
KPIs, "Your edge" and the P&L candles.

Every figure is read from a function another page already prints it from (``metrics``,
``how_you_got_here``, ``scope_map``, the Start here group); a figure that opens a list is the
list's own total (``scope_map.printed_sum``), so the two agree to the rupee.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import replace as dc_replace
from decimal import ROUND_HALF_UP, Decimal
from typing import cast

from markupsafe import Markup, escape

from services.production.api import charts, formatting
from services.production.api import how_you_got_here as how
from services.production.api import scope_map as SM
from services.production.ctr.adapters import units
from services.production.mirror import metrics as mx

TENTH = Decimal("0.1")
SCALP_SECONDS = 15 * 60
"""A median hold under this is "Scalper"."""

TIMED_ONLY = "The hold and the hour read the trades with times:"
"""Before the count of contract-days with no times the ID strip leaves out. New words, pending
D9."""


def trades_href(**filters) -> str:
    """Every trade, on the trades page, with any filter already chosen."""
    return SM.see_all_href("risk", **filters)


def _median(values: list[int]) -> int:
    ordered = sorted(values)
    return ordered[(len(ordered) - 1) // 2]


# ---------- Who you are: the trader ID strip ----------


def style(trips) -> tuple[str | None, str]:
    """How he trades, as one word and the reason under it (the D9 rule, as signed): more than
    half his trades held past the day is "Positional"; else a median hold under 15 minutes is
    "Scalper"; else "Intraday". A description, never a grade. The hold is read from the trades
    whose times the file gave (``mx.timed_trips``): with none, no word is read from it."""
    if mx.held_past_day(trips).count * 2 > len(trips):
        return "Positional", "From your trades: most were held past the day"
    timed = mx.timed_trips(trips)
    if not timed:
        return None, mx.NO_TIMES
    med = _median([t.holding_seconds for t in timed])
    if med < SCALP_SECONDS:
        return "Scalper", "From your median hold: under 15 minutes"
    return "Intraday", "From your median hold: 15 minutes or more, closed the same day"


def trader_id(trips) -> dict[str, object] | None:
    """The ID strip: the style word and five traits, each from his own trades, each opening the
    most specific page that counts it (where one exists). ``value`` is the trait as said;
    ``fig`` is its number as the template prints it through ``Figure`` (value, noun, how)."""
    if not trips:
        return None
    word, why = style(trips)
    timed = mx.timed_trips(trips)  # the hold and the hour need times: only these have them
    out: list[dict[str, object]] = []
    books = mx.book_groups(trips)
    if books:
        name = max(books, key=lambda b: len(b[1]))[0]
        out.append(
            {
                "icon": "book",
                "value": name,
                "label": "main book",
                "href": None if name == mx.OTHER_OPTIONS else trades_href(book=name),
            }
        )
    usual = mx.usual_lots(mx.same_day_trips(trips))  # the usual Your process and the Journal print
    if usual is not None:
        out.append(
            {
                "icon": "lots",
                "value": f"{formatting.usual_size(usual)} {'lot' if usual == 1 else 'lots'}",
                "fig": (formatting.usual_size(usual), "lots", "text"),
                "after": " lot" if usual == 1 else " lots",
                "label": "usual size",
                "href": None,
            }
        )
    out.append(_hold_chip(timed))
    out.append(
        {
            "icon": "count",
            "value": formatting.count(median_per_day(trips)),
            "fig": (median_per_day(trips), "trades", "count"),
            "label": f"{units.noun()} a day",
            "href": None,
        }
    )
    out.append(_hour_chip(timed))
    # Some trades with times and some without: the hold and the hour say what they leave out.
    left_out = mx.untimed(trips) if timed else 0
    return _with_missing(
        {
            "style": word,
            "why": why,
            "chips": out,
            "untimed": left_out,
            "untimed_lead": TIMED_ONLY,
            "untimed_words": mx.untimed_words(left_out),
        },
        SM.fields_missing(trips),
    )


CHIP_VIEWS = {"hold": "home:hold", "clock": "home:hour"}
"""The ID strip's chips that read a field, by icon, as scope_map.VIEW_FIELDS tags them; the
style word is "home:style"."""


def _with_missing(tid: dict, missing: frozenset[str]) -> dict:
    """Where the record lacks a field a chip reads, the chip stays in its place
    with no figure and no link, its value the short words ("No trade times") over its own
    label; the style word the hold would give becomes such a chip too."""
    chips = []
    for c in tid["chips"]:
        view = CHIP_VIEWS.get(cast(str, c["icon"]))
        lacks = SM.missing_for(view, missing) if view else []
        if lacks:
            c = {**c, "value": SM.short_words(lacks), "fig": None, "missing": True, "href": None}
        chips.append(c)
    style = SM.missing_for("home:style", missing)
    return {
        **tid,
        "chips": chips,
        "style_missing": SM.short_words(style) if style and tid["style"] is None else None,
    }


def _hold_chip(timed) -> dict[str, object]:
    """The median hold, over the trades whose times the file gave; with none, the words."""
    hold = _median([t.holding_seconds for t in timed]) if timed else None
    return {
        "icon": "hold",
        "value": mx.NO_TIMES if hold is None else formatting.hold(hold),
        "fig": None if hold is None else (hold, "seconds", "hold"),
        "label": "median hold",
        "href": SM.fact_href("held", lens=False),
    }


def _hour_chip(timed) -> dict[str, object]:
    """The hour he opened most trades in (a tie goes to the earlier), over the trades with
    times; with none, the words."""
    hours: dict[int, int] = defaultdict(int)
    for t in timed:
        hours[t.entry_ts.hour] += 1
    h = max(hours, key=lambda k: (hours[k], -k)) if hours else None
    said = None if h is None else f"{h:02d}:00–{h + 1:02d}:00"
    return {
        "icon": "clock",
        "value": mx.NO_TIMES if said is None else said,
        "fig": None if said is None else (said, "hours", "text"),
        "label": "busiest hour",
        "href": SM.hero_href("clock"),
    }


def median_per_day(trips) -> int:
    """His trades a day: the middle of his trading days' counts."""
    per: dict[str, int] = defaultdict(int)
    for t in trips:
        per[t.trading_day] += 1
    return int(_median(list(per.values()))) if per else 0


# ---------- The three KPIs ----------


def ratio(winner: Decimal | None, loser: Decimal | None) -> Decimal | None:
    """Win/loss ratio: the average win over the average loss, to one decimal."""
    if not winner or not loser:
        return None
    return (winner / loser).quantize(TENTH, ROUND_HALF_UP)


def kpis(trips) -> dict:
    """Net P&L, his whole-period result (``mx.period_result``, the figure Scope's dial and After
    charges print), and the two rates on same-day trades, as every page counts them. The whole
    record, whichever book the chart shows."""
    same = mx.same_day_trips(trips) or trips
    only = {"same_day": "yes"} if len(same) < len(trips) else {}
    be = mx.break_even(same)
    enough = mx.rate_has_enough(same)
    return {
        "net": mx.period_result(t.net for t in trips),
        "net_href": trades_href(),
        "strike": mx.strike_rate(same).rate_percent if enough else None,
        "even": be.percent if enough else None,
        "rate_href": trades_href(result="winners", **only),
        "ratio": ratio(be.average_winner, be.average_loser),
        "winner": be.average_winner,
        "loser": be.average_loser,
        "ratio_href": SM.fact_href("math", lens=False),
        "same_day_basis": bool(only),
    }


def finding(card: dict | None) -> dict | None:
    """Your edge: the Start here finding's two sides, the side that made more first, and its
    hero screen behind "Why? ›". Only when that better side made money, in whole rupees as
    printed (a founder ruling): an "edge" that lost money is no edge, so with both
    sides at ₹0 or below there is no chip; the finding stays in Your process and its hero."""
    if not card or not card.get("sides"):
        return None
    sides = sorted(card["sides"], key=lambda s: s.net, reverse=True)
    if formatting.to_the_rupee(sides[0].net) <= 0:  # whole rupees, as the chip prints them
        return None
    return {
        "sides": [
            {
                "label": s.label + (" a day" if i == 0 and s.label.endswith("trades") else ""),
                "net": s.net,
            }
            for i, s in enumerate(sides)
        ],
        "href": card["href"],
    }


# ---------- The P&L candles ----------

LEFT, RIGHT, TOP = 6, 58, 14
PHONE = (358, 260)
"""The chart's drawing box on a phone, in SVG units; it stretches to the card."""
DESK = (1080, 360)  # the desktop drawing box in SVG units (noqa: figure)


def clean_chart(
    run: mx.RunningResult,
    frame: str,
    opens: dict[str, str],
    w: int = PHONE[0],
    h: int = PHONE[1],
    cls: str = "",
) -> Markup:
    """``how_you_got_here.chart`` without the volume bars: the candles, the ₹0 line, the dashed
    "Your high", Lowest and the last value's tag. The y-axis fits the candles shown. Each candle
    carries its O/H/L/C for the readout (data-ohlc) and as its <title>, so the readout is there
    without a script too; a tap opens the day its first trade closed."""
    bottom = h - 24
    every = run.candles[frame]
    cut = len(every) > how.WINDOW
    cs = every[-how.WINDOW :]
    # Fit the data: the candles' own high and low with 8% padding, ₹0 and "Your high" kept in
    # range on a full view; gridlines at the toolkit's round steps inside that range only.
    dlo = min(c.low for c in cs) if cut else min(min(c.low for c in cs), Decimal(0))
    dhi = (
        max(c.high for c in cs) if cut else max(max(c.high for c in cs), Decimal(0), run.high.value)
    )
    pad = ((dhi - dlo) or Decimal(1)) * Decimal("0.08")
    plo, phi = dlo - pad, dhi + pad
    _tlo, _thi, tick = charts.ticks(dlo, dhi)
    lo = (plo / tick).to_integral_value(rounding="ROUND_CEILING") * tick
    hi = (phi / tick).to_integral_value(rounding="ROUND_FLOOR") * tick
    if run.high.value > hi:
        hi = run.high.value  # the dashed line's own level, so "Your high" is drawn
    span = (phi - plo) or tick
    step = (w - LEFT - RIGHT) / len(cs)
    body = max(1.6, min(14.0, step * 0.64))

    def y(v: Decimal) -> float:
        return TOP + float((phi - v) / span) * (bottom - TOP)

    out = [
        f'<svg class="hy-chart hs-candles {cls}" viewBox="0 0 {w} {h}" role="img" aria-label="'
        f'{escape(run.book)}: your running result, one candle per {frame}">'
    ]
    high = run.high.value
    behind, in_front = charts.axis(
        lo,
        hi,
        tick,
        y,
        left=LEFT,
        right=RIGHT,
        width=w,
        p="hy",
        ref_cls="hy-high",
        ref=(high, f"Your high {formatting.rupees(high)}") if high > 0 else None,
        last=cs[-1].close,
        hide_under_last=True,
    )
    out.append(behind)
    low_at = None if cut else min(range(len(cs)), key=lambda i: cs[i].low)
    if low_at == len(cs) - 1 and cs[-1].low == cs[-1].close:
        low_at = None  # the lowest point is the last close: its tag already says it
    xs = [LEFT + step * (i + 0.5) for i in range(len(cs))]
    months = {
        lab.index: lab.svg
        for lab in charts.time_labels(
            [(x, c.period) for x, c in zip(xs, cs, strict=True)],
            kind="month",
            y=h - 6,
            left=LEFT,
            p="hy",
        )
    }
    for i, c in enumerate(cs):
        cx = xs[i]
        kind = "up" if c.close >= c.open else "down"
        top_y, bottom_y = sorted((y(c.open), y(c.close)))
        name = how.label(c.period, frame)
        net = c.close - c.open
        readout = "|".join(
            [
                name,
                f"O {formatting.rupees(c.open)}",
                f"H {formatting.rupees(c.high)}",
                f"L {formatting.rupees(c.low)}",
                f"C {formatting.rupees(c.close)}",
                f"{formatting.count(c.trades)} {units.noun(c.trades)} · "
                f"{formatting.rupees(net)} in the {frame}",
            ]
        )
        title = (
            f"{name}: opened {formatting.rupees(c.open)}, high {formatting.rupees(c.high)}, "
            f"low {formatting.rupees(c.low)}, closed {formatting.rupees(c.close)}; "
            f"{formatting.count(c.trades)} {units.noun(c.trades)}"
        )
        out.append(
            f'<a href="{escape("/mirror/day/" + opens[c.period])}" '
            f'class="hy-candle hy-candle--{kind}" data-ohlc="{escape(readout)}" '
            f'data-tone="{formatting.tone(net)}"><title>{escape(title)}</title>'
            f'<rect x="{cx - step / 2:.1f}" y="{TOP}" width="{step:.1f}" '
            f'height="{bottom - TOP}" class="hy-hit"/>'
            f'<line x1="{cx:.1f}" x2="{cx:.1f}" y1="{y(c.high):.1f}" y2="{y(c.low):.1f}" '
            f'class="hy-wick"/>'
            f'<rect x="{cx - body / 2:.1f}" y="{top_y:.1f}" width="{body:.1f}" '
            f'height="{max(1.2, bottom_y - top_y):.1f}" class="hy-body"/></a>'
        )
        if i == low_at and c.low < 0:
            ly = y(c.low)
            right = cx > (w - RIGHT) * 0.6
            out.append(
                f'<circle cx="{cx:.1f}" cy="{ly:.1f}" r="2.6" class="hy-lowdot"/>'
                f'<text x="{cx + (-6 if right else 6):.1f}" y="{min(ly + 12, bottom - 2):.1f}" '
                f'class="hy-tag hy-tag--low" text-anchor="{"end" if right else "start"}">'
                f"Lowest {escape(formatting.rupees(c.low))}</text>"
            )
        if i in months:
            out.append(months[i])
    out.append(in_front + Markup("</svg>"))
    return Markup("".join(out))


def scoped(trips: list[mx.Trip]) -> list[mx.Trip]:
    """Each trade as its whole-rupee part of its book's figure as Scope prints it
    (``formatting.printed_record``, where the books add up to the record cut once). A book's
    trades split its figure with ``formatting.printed_parts``, so each is at most a rupee from its
    own cut, and the trades of the whole record add up to his whole-period result as printed."""
    figures = formatting.printed_record(trips)["books"]
    by_book: dict[str, list[int]] = {}
    for i, t in enumerate(trips):
        by_book.setdefault(mx.trade_book(t), []).append(i)
    nets: list[Decimal] = [Decimal(0)] * len(trips)
    for book, at in by_book.items():
        parts = formatting.printed_parts([trips[i].net for i in at], total=figures[book])
        for i, part in zip(at, parts, strict=True):
            nets[i] = part
    return [dc_replace(t, net=n) for t, n in zip(trips, nets, strict=True)]


def candles(trips, imp, book: str | None, tf: str | None, calculated: bool) -> dict:
    """The chart card as How you got here builds it, its book and Day / Week / Month chips
    included. On All it is drawn from each trade's own net, so every close is his running result
    cut once and the last is the Net P&L KPI (``mx.period_result``). Under a book's chip each
    trade is its part of that book's figure on Scope's Your books (``scoped``), so the chart ends
    on that figure, to the rupee. The chart is drawn twice, a phone's and a desktop's shape."""
    view = how.build(trips, imp, book, tf, calculated=calculated)
    printed = trips
    if view["run"].book != view["books"][0]["name"]:  # a book's chip, not All
        printed = scoped(trips)
        view = how.build(printed, imp, book, tf, calculated=calculated)
    if view["enough"]:
        mine = view["run"]
        by_name = {"All": printed} | dict(mx.book_groups(printed))
        opens = how._day_of(by_name[mine.book], view["frame"])
        view["chart"] = clean_chart(mine, view["frame"], opens, cls="hs-candles--phone")
        view["chart_wide"] = clean_chart(
            mine, view["frame"], opens, w=DESK[0], h=DESK[1], cls="hs-candles--wide"
        )
    return view
