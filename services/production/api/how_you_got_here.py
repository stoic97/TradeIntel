"""His running result as candles, the way he reads a price chart: the builder Home's Account
progress draws from (``home_progress.candles``), with its book and Day / Week / Month chips.
The chips are links the server answers, so the chart works with no script and a tap keeps him
on it (#how).

It reads ``metrics.running_results`` and decides nothing a second way. The chart is drawn
here as SVG, like the dial, and handed to the page as safe markup. ``build`` still decides the
figures the old Home card printed beside the chart (the drop, the held line, the readout and
the rows); the card itself is retired, and those figures are pinned on the view it returns.

Decided here:

* **What opens first:** the first of Day, Week, Month with no more than WINDOW candles, so
  the chart is readable at phone width (63 days opens on weeks; 29 months on months).
* **A view over WINDOW shows the latest WINDOW candles and scales to them,** as a trading
  chart does; ₹0 is kept in range only on a full view. "Lowest" is marked on a full view
  only: on a cut one the lowest candle shown need not be his lowest.
* **A candle opens the day page** (``/mirror/day/<day>``, TICKET-905) of the first trade that
  closed in it: a day candle opens its day; a week or month candle opens its first day,
  because no page lists a week's or a month's days yet.
* **A book gets a chip when "Your books" gives it a row** (``mx.book_groups``, the split
  ``mx.verdict`` prints): an option book at NAMED_BOOK_MINIMUM trades, and every other book.
  A smaller option book stays pooled, here and there; "Other options", the pool, has a chip
  from NAMED_BOOK_MINIMUM trades.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date, timedelta
from decimal import Decimal
from typing import cast

from markupsafe import Markup, escape

from services.production.api import charts, formatting
from services.production.ctr.adapters import units
from services.production.mirror import metrics as mx

WINDOW = 60
"""Candles a phone reads. Over this, the chart shows the latest WINDOW."""

FRAMES = {"d": "day", "w": "week", "m": "month"}
FRAME_NAME = {"day": "Day", "week": "Week", "month": "Month"}
ANCHOR = "how"

# The chart's own drawing box; the SVG stretches to the card.
W, H, LEFT, RIGHT, TOP = 358, 300, 6, 58, 12
PRICE_BOTTOM, VOL_TOP, VOL_BOTTOM = 212, 226, 278


short = charts.short
"""The axis label, from the chart toolkit (992), so every chart writes a rupee the same way."""


def slug(book: str) -> str:
    return book.lower().replace(" ", "-")


def href(book: str, frame: str) -> str:
    letter = next(k for k, v in FRAMES.items() if v == frame)
    return f"/?book={slug(book)}&tf={letter}#{ANCHOR}"


def default_frame(run: mx.RunningResult) -> str:
    return next((f for f in mx.TIMEFRAMES if len(run.candles[f]) <= WINDOW), "month")


def label(period: str, frame: str) -> str:
    if frame == "day":
        return formatting.day(period)
    if frame == "week":
        return f"Week of {formatting.day(period)}"
    year, month = period.split("-")
    return date(int(year), int(month), 1).strftime("%b %Y")


ALMOST_NOTHING = 4  # a period with under a quarter of his median period's trades (ruled 24 Nov)


def latest_usual(candles) -> tuple[mx.Candle, bool]:
    """The candle the card describes: the latest one that is not itself almost nothing (fewer
    than a quarter of his own median candle's trades). True when that is the latest. One
    threshold, used both to pass a period over and to choose where to land: a month a little
    under his usual is still described, and a month with one trade at the end of a long record
    is named, not described. His median always qualifies, so a candle is always found."""
    trades = sorted(c.trades for c in candles)
    median = trades[(len(trades) - 1) // 2]  # the lower middle: a count some candle really holds
    found = next(c for c in reversed(candles) if c.trades * ALMOST_NOTHING >= median)
    return found, found is candles[-1]


def period_end(period: str, frame: str) -> date:
    if frame == "day":
        return date.fromisoformat(period)
    if frame == "week":
        return date.fromisoformat(period) + timedelta(days=6)
    year, month = (int(p) for p in period.split("-"))
    return date(year + month // 12, month % 12 + 1, 1) - timedelta(days=1)


def _day_of(trips: Iterable[mx.Trip], frame: str) -> dict[str, str]:
    """Each candle's way in: the trading day of the first trade that closed in it. The series'
    own period rule, so a candle and its trades can't disagree."""
    out: dict[str, str] = {}
    for trip in sorted(trips, key=lambda t: (t.exit_ts, t.trip_id)):
        out.setdefault(mx._period(trip.exit_ts.date(), frame), trip.trading_day)
    return out


def _day_closed(trips: Iterable[mx.Trip], exit_day: str | None) -> str | None:
    """The trading day of a trade that closed on this exit date (a mark's day opens there)."""
    if exit_day is None:
        return None
    return next(
        (
            t.trading_day
            for t in sorted(trips, key=lambda t: (t.exit_ts, t.trip_id))
            if t.exit_ts.date().isoformat() == exit_day
        ),
        None,
    )


def chart(run: mx.RunningResult, frame: str, opens: dict[str, str]) -> Markup:
    """The candles, the trades under them, and the marks, as SVG."""
    every = run.candles[frame]
    cut = len(every) > WINDOW
    cs = every[-WINDOW:]
    lo = min(c.low for c in cs) if cut else min(min(c.low for c in cs), Decimal(0))
    hi = max(c.high for c in cs) if cut else max(max(c.high for c in cs), Decimal(0))
    lo, hi, tick = charts.ticks(lo, hi)
    span = (hi - lo) or tick
    step = (W - LEFT - RIGHT) / len(cs)
    body = max(1.6, min(14.0, step * 0.64))
    most = max(c.trades for c in cs)

    def y(v: Decimal) -> float:
        return TOP + float((hi - v) / span) * (PRICE_BOTTOM - TOP)

    def vy(n: int) -> float:
        return VOL_BOTTOM - (VOL_BOTTOM - VOL_TOP) * n / most

    noun = frame
    out = [
        (
            f'<svg class="hy-chart" viewBox="0 0 {W} {H}" role="img" aria-label="'
            f'{escape(run.book)}: your running result, one candle per {noun}">'
        )
    ]
    high = run.high.value
    behind, in_front = charts.axis(
        lo,
        hi,
        tick,
        y,
        left=LEFT,
        right=RIGHT,
        width=W,
        p="hy",
        ref_cls="hy-high",
        ref=(high, f"Your high {formatting.rupees(high)}") if high > 0 else None,
        last=cs[-1].close,
        hide_under_last=True,
    )
    out.append(behind)
    low_at = None if cut else min(range(len(cs)), key=lambda i: cs[i].low)
    xs = [LEFT + step * (i + 0.5) for i in range(len(cs))]
    months = {
        lab.index: lab.svg
        for lab in charts.time_labels(
            [(x, c.period) for x, c in zip(xs, cs, strict=True)],
            kind="month",
            y=H - 6,
            left=LEFT,
            p="hy",
        )
    }  # month names, each January as its year
    for i, c in enumerate(cs):
        cx = xs[i]
        kind = "up" if c.close >= c.open else "down"
        top_y, bottom_y = sorted((y(c.open), y(c.close)))
        title = (
            f"{label(c.period, frame)}: opened {formatting.rupees(c.open)}, high "
            f"{formatting.rupees(c.high)}, "
            f"low {formatting.rupees(c.low)}, closed {formatting.rupees(c.close)}; "
            f"{formatting.count(c.trades)} {units.noun(c.trades)}"
        )
        target = f"/mirror/day/{opens[c.period]}"
        out.append(
            f'<a href="{escape(target)}" class="hy-candle hy-candle--{kind}"><title>{escape(title)}'
            "</title>"
            f'<rect x="{cx - step / 2:.1f}" y="{TOP}" width="{step:.1f}" height="{VOL_BOTTOM - TOP}'
            '" class="hy-hit"/>'
            f'<line x1="{cx:.1f}" x2="{cx:.1f}" y1="{y(c.high):.1f}" y2="{y(c.low):.1f}" '
            'class="hy-wick"/>'
            f'<rect x="{cx - body / 2:.1f}" y="{top_y:.1f}" width="{body:.1f}" '
            f'height="{max(1.2, bottom_y - top_y):.1f}" class="hy-body"/>'
            f'<rect x="{cx - body / 2:.1f}" y="{vy(c.trades):.1f}" width="{body:.1f}" '
            f'height="{VOL_BOTTOM - vy(c.trades):.1f}" class="hy-vol"/></a>'
        )
        if i == low_at and c.low < 0:
            ly = y(c.low)
            right = cx > (W - RIGHT) * 0.6
            out.append(
                f'<circle cx="{cx:.1f}" cy="{ly:.1f}" r="2.6" class="hy-lowdot"/>'
                f'<text x="{cx + (-6 if right else 6):.1f}" y="{min(ly + 12, PRICE_BOTTOM - 2):.1f}'
                '" '
                f'class="hy-tag hy-tag--low" text-anchor="{"end" if right else "start"}">'
                f"Lowest {escape(formatting.rupees(c.low))}</text>"
            )
        if i in months:
            out.append(months[i])
    out.append(
        f'<line x1="{LEFT}" x2="{W - RIGHT}" y1="{VOL_BOTTOM}" y2="{VOL_BOTTOM}" class="hy-grid"/>'
        f'<text x="{W - 1}" y="{VOL_TOP + 8}" class="hy-axis" text-anchor="end">'
        f"{formatting.count(most)} {units.noun(most)}</text>"
        f'<text x="{W - RIGHT + 6}" y="{VOL_BOTTOM}" class="hy-axis">0</text>'
    )
    out.append(in_front + Markup("</svg>"))
    return Markup("".join(out))


def build(
    trips: list[mx.Trip],
    imp,
    book: str | None = None,
    tf: str | None = None,
    calculated: bool = False,
) -> dict:
    """Everything the card draws, decided here; the template computes nothing."""
    gross = not (getattr(imp, "fees_available", False) or calculated)
    runs = mx.running_results(trips)
    by_name = {"All": trips} | dict(mx.book_groups(trips))
    # Every book ``book_groups`` gives its own group is a chip, and what it pools stays in "Other
    # options" (a chip from NAMED_BOOK_MINIMUM trades, 987's line): the rows "Your books" prints
    # are the same groups (``verdict``), so no book has a row there and is pooled here.
    named = sorted(
        (r for r in runs[1:] if r.book != mx.OTHER_OPTIONS), key=lambda r: (-r.trades, r.book)
    )
    other = [
        r for r in runs[1:] if r.book == mx.OTHER_OPTIONS and r.trades >= mx.NAMED_BOOK_MINIMUM
    ]
    shown = [runs[0], *named, *other]
    run = next((r for r in shown if slug(r.book) == book), shown[0])
    frame = FRAMES.get(tf or "") or default_frame(run)
    view = {
        "anchor": ANCHOR,
        "gross": gross,
        "books": [{"name": r.book, "href": href(r.book, frame), "on": r is run} for r in shown],
        "frames": [
            {"name": FRAME_NAME[f], "href": href(run.book, f), "on": f == frame}
            for f in mx.TIMEFRAMES
        ],
        "frame": frame,
        "enough": bool(run.candles[frame]),
        "run": run,
    }
    mine = by_name[run.book]
    if mine:
        # The span and its count need trades, not candles, so they are here even when the chart
        # has none to draw.
        view.update(
            {
                "first_day": min(t.trading_day for t in mine),
                "last_day": max(t.exit_ts.date() for t in mine).isoformat(),
                # The trading days between them, counted as Home's Trading days tile counts them,
                # so a page that prints this span takes all three parts from here.
                "days": len({t.trading_day for t in mine}),
                "trades": run.trades,
            }
        )
    if not view["enough"]:
        return view

    # Made money and needed are trading figures: same-day trades only. The result is every closed
    # trade, and the card says what of it was held past the day (the ruling of 23 Nov 2026).
    same = mx.same_day_trips(mine) or mine
    held = mx.held_past_day(mine)
    # "same-day trades" is said only when it sets something apart: some trades were held and
    # some closed the day they opened.
    same_day_basis = bool(held.count) and same is not mine and len(same) < len(mine)
    every = run.candles[frame]
    shown_candles = every[-WINDOW:]
    opens = _day_of(mine, frame)
    # Each period's result is the one part between its open and its close, both as printed.
    nets = [formatting.printed_parts([c.net], start=c.open)[0] for c in shown_candles]
    last, usual = latest_usual(shown_candles)
    export = getattr(imp, "export_date", None)
    so_far = (
        usual
        and bool(export)
        and frame != "day"
        and period_end(last.period, frame) > date.fromisoformat(cast(str, export))
    )
    view.update(
        {
            # What the result tile covers: the whole record under All, else the book's own name.
            "total_label": run.book if run is not shown[0] else None,
            # A book's chip prints the book as the record's part (formatting.printed_record), the
            # figure Home's group lines add up from, so a group line is its books to the rupee.
            "total": run.total
            if run is shown[0]
            else formatting.printed_record(trips)["books"][run.book],
            # A rate needs 30 decided trades: the same rule every page uses (mx.rate_has_enough).
            "strike": mx.strike_rate(same).rate_percent if mx.rate_has_enough(same) else None,
            "rate_few": not mx.rate_has_enough(same),
            "even": mx.break_even(same).percent,
            "held": {"count": held.count, "net": held.net},
            "same_day_basis": same_day_basis,
            # The drop is printed as the step from the high it fell from (not his all-time high), so
            # "from" and the lowest it reached, each printed as on the chart, are a printed drop
            # apart.
            "drop": -formatting.printed_parts([-run.drop.value], start=run.drop.from_value)[0],
            "drop_from": run.drop.from_value,  # the high it fell from, not his all-time high
            "high": run.high.value,
            "drop_day": _day_closed(mine, run.drop.to_day),
            "last": last,
            "last_label": label(last.period, frame),
            "last_words": (f"this {frame} so far" if so_far else f"the last {frame}")
            if usual
            else None,
            # The newest period, named when the card passes it over as almost nothing.
            "passed": None
            if usual
            else {
                "label": label(shown_candles[-1].period, frame),
                "trades": shown_candles[-1].trades,
            },
            "cut": (len(shown_candles), len(every)) if len(every) > WINDOW else None,
            "chart": chart(run, frame, opens),
            # Each row's figure is its period's part of the running result as printed
            # (formatting.printed_parts), so the column adds up to its own "Ended at": rounding each
            # period on its own left a few rupees unaccounted.
            "rows": [
                {
                    "label": label(c.period, frame),
                    "candle": c,
                    "net_shown": net,
                    "opens": f"/mirror/day/{opens[c.period]}",
                }
                for c, net in reversed(list(zip(shown_candles, nets, strict=True)))
            ],
        }
    )
    # The readout says its period's result as that period's row does, so the two never stand a
    # rupee apart. Its period is `last`, which is not always the newest row (latest_usual).
    view["last_net"] = nets[shown_candles.index(last)]
    return view
