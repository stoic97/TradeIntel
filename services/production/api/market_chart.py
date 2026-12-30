"""Your day on the market chart.

The day page draws the underlying's 5-minute candles for that trading day, folded at page time
from that one day's 1-minute file (997): this is the one place a page reads bars, and it reads one
day, never a loop over days. His trades sit on it, marked at the underlying's close of the entry
and exit minutes (not at his option's price), numbered in entry order across the trades opened that
day. A position opened on an earlier day and closed this one is marked and listed apart, unnumbered,
so the numbers run 1 to the page's "N trades opened this day". Under
each trade go the figures 999 stored, never worked out here: how far the market went his way, how
far against him, and what he took, in points and in rupees (the trade's own net).

* **One chart per underlying** he opened a trade on that day; with more than one, chips pick it
  (``?u=<underlying>#chart``), the underlying with the most trades first.
* **A day not held** says so ("isn't in yet" for a stock's day not fetched or a day after the
  series; "we don't hold" for a day before it) and the trades show as ever. The page never fetches.
* **Crude on another month's contract** (999's stored reason) gets no marks; the chart still shows,
  because it is the market he watched, and the line under it counts them.
* Drawn with the shared toolkit (``charts``): time labels and the text table. The price labels are
  points, not rupees, so they are written here as counts, not with ``charts.short``.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from typing import Any

from markupsafe import Markup

from services.production.api import charts, formatting
from services.production.api import scope_map as SM
from services.production.api.figures import Figure
from services.production.market import sync
from services.production.prices import layer

IST = timezone(timedelta(hours=5, minutes=30))
CRUDE_MONTH_REASON = "contract month differs from the near-month series"
"""999's own reason, word for word (a test holds the two together)."""
NOT_IN = "The market for this day isn't in yet"
NOT_HELD = "We don't hold the market for this day"
CRUDE_LINE = "Trades on the next month's contract are not marked: the chart is this month's future."

WIDTH, HEIGHT = 358, 200
TOP, BOTTOM, LEFT, RIGHT = 10, 22, 4, 50
MARK_TAP = 16  # a mark's tap target, in px
RELIVED_LABEL_GAP = 50
"""On a re-lived chart, the least distance between two time labels' x, in px: a five-character label
(about 28 px) anchored at its start, half of the next one centred, and 8 px between them."""
FIVE = 5

_BASE: dict[str, layer.Prices] = {}


def prices() -> layer.Prices:
    """The layer for one request: profiles loaded once per process, today's manifests read fresh."""
    key = str(layer.market_dir())
    if key not in _BASE:
        _BASE[key] = layer.Prices(data_dir=layer.market_dir())
    return _BASE[key].fresh()


@dataclass(frozen=True)
class Candle:
    start: datetime
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal


def fold(series, day: date) -> list[Candle]:
    """The day's 1-minute bars as 5-minute candles: open of the first minute of the five, close of
    the last, high and low over them. A five with no bars is a gap, never filled."""
    groups: dict[datetime, list] = {}
    for t in series.minutes(day):
        groups.setdefault(t.replace(minute=t.minute - t.minute % FIVE), []).append(series.bar(t))
    return [
        Candle(k, bars[0].open, max(b.high for b in bars), min(b.low for b in bars), bars[-1].close)
        for k, bars in sorted(groups.items())
    ]


@dataclass
class Mark:
    number: int | None  # None for a held position's mark: it is drawn, linked, and not numbered
    side: str  # "in" or "out"
    at: datetime
    close: Decimal
    tone: str
    x: float = 0.0
    y: float = 0.0
    anchor: str = ""


@dataclass
class Row:
    number: int | None  # None on a held row: the numbers count only the trades opened this day
    trip_id: str
    instrument: str
    entry: str
    exit: str
    note: str | None
    way: Decimal | None = None
    against: Decimal | None = None
    took: Decimal | None = None
    result: Decimal | None = None  # the trade's net, in rupees: what he made, beside the points
    reason: str | None = None
    entry_close: Decimal | None = None
    exit_close: Decimal | None = None
    underlying: str | None = None
    marks: list[Mark] = field(default_factory=list)
    held: bool = (
        False  # opened on an earlier day and closed this one: listed apart, both dates on it
    )
    anchor: str = ""  # the row's id: "trade-<number>", or "held-<k>" on a held row


def _minute(ts: datetime) -> datetime:
    return ts.astimezone(IST).replace(tzinfo=None, second=0, microsecond=0)


def _close_at(series, minutes: list[datetime], t: datetime) -> Decimal | None:
    """The close of that minute, or of the last minute before it that has a bar."""
    bar = series.bar(t)
    if bar is not None:
        return bar.close
    earlier = [m for m in minutes if m <= t]
    return series.bar(earlier[-1]).close if earlier else None


def _decimal(text: str | None) -> Decimal | None:
    return None if text is None else Decimal(text)


def _state(series, underlying: str, day: date) -> str | None:
    """The line the chart shows instead of candles, or None when the day is there to draw."""
    stock = underlying not in sync.KEPT_WHOLE
    if series is None:
        return NOT_IN if stock else NOT_HELD
    if isinstance(series, layer.DaySeries):
        if not series.held(day):
            return NOT_IN if stock or day > series.manifest.as_of else NOT_HELD
        return NOT_HELD if series.problem(day) else None
    return None if series.covers(day) else NOT_HELD


def _when(t: datetime, day: date) -> str:
    local = t.astimezone(IST)
    return (
        f"{local:%H:%M}"
        if local.date() == day
        else f"{formatting.day(local.date().isoformat())} {local:%H:%M}"
    )


def build(
    prices: layer.Prices,
    day: date,
    trips: list,
    legs: dict[str, tuple[str | None, str | None]],
    figures: dict,
    chosen: str | None,
    nets: dict[str, Decimal] | None = None,
) -> dict | None:
    """Everything the chart section draws. None when no trade that day has an underlying.

    ``nets`` is the record's trade figures as every page prints them (``scope_map.trade_nets``
    over the whole record): a row's Result is that figure, so it matches the day's trade list.
    Left out, it is worked from ``trips``, which is the whole record only when the caller has
    passed every trade of the day."""
    iso = day.isoformat()
    nets = SM.trade_nets(trips) if nets is None else nets
    opened = sorted(
        (t for t in trips if t.trading_day == iso), key=lambda t: (t.entry_ts, t.trip_id)
    )
    earlier = sorted(
        (t for t in trips if t.trading_day < iso and t.exit_ts.astimezone(IST).date() == day),
        key=lambda t: (t.entry_ts, t.trip_id),
    )

    def underlying(t: Any) -> str | None:
        exchange, symbol = legs.get(t.trip_id, (None, None))
        return prices.underlying_of(exchange, symbol) if exchange and symbol else None

    counts = Counter(u for u in (underlying(t) for t in opened) if u)
    if not counts:
        return None
    order = sorted(counts, key=lambda u: (-counts[u], u))
    shown = chosen if chosen in order else order[0]  # chosen is one of order there

    rows = []
    for k, t in enumerate(opened + earlier):
        fig = figures.get(t.trip_id)
        exit_day = t.exit_ts.astimezone(IST).date()
        held = t in earlier
        # The numbers count the trades opened this day and stop there: a held row
        # under its own label carries none, so the list never runs past the page's heading.
        n = None if held else k + 1
        anchor = f"held-{k - len(opened) + 1}" if held else f"trade-{n}"
        note = (
            None
            if held
            else f"closed on {formatting.day(exit_day.isoformat())}"
            if exit_day != day
            else None
        )
        instrument = t.lines[0].instrument if t.lines else t.symbol
        # A held position's closing time carries this day's date, so its row reads as months, not
        # an hour: "opened 31 Dec 2025 14:01 · closed 02 Mar 2026 15:08".
        closed = (
            f"{formatting.day(iso)} {t.exit_ts.astimezone(IST):%H:%M}"
            if held
            else _when(t.exit_ts, day)
        )
        rows.append(
            Row(
                number=n,
                trip_id=t.trip_id,
                instrument=instrument,
                entry=_when(t.entry_ts, day),
                exit=closed,
                note=note,
                underlying=underlying(t),
                held=held,
                anchor=anchor,
                way=_decimal(getattr(fig, "way", None)),
                against=_decimal(getattr(fig, "against", None)),
                took=_decimal(getattr(fig, "took", None)),
                result=nets[t.trip_id],
                reason=getattr(fig, "reason", None),
            )
        )

    series = prices.series(shown)
    message = _state(series, shown, day)
    view: dict[str, Any] = {
        "chips": [{"underlying": u, "href": f"?u={u}#chart", "current": u == shown} for u in order]
        if len(order) > 1
        else [],
        "underlying": shown,
        "message": message,
        "unmarked": 0,
        # The numbered list is the trades opened this day, the ones the page's heading counts;
        # positions opened earlier and closed this day follow in a list of their own.
        "rows": [r for r in rows if not r.held],
        "held_rows": [r for r in rows if r.held],
        "crude_line": CRUDE_LINE,
        "svg": None,
        "table": None,
        "day": None,
    }
    if message:
        return view
    assert series is not None  # _state gives a message for a missing series

    candles = fold(series, day)
    minutes = series.minutes(day)
    by_trip = {t.trip_id: t for t in opened + earlier}
    marks: list[Mark] = []
    for row in rows:
        if row.underlying != shown:
            continue
        if row.reason == CRUDE_MONTH_REASON:
            view["unmarked"] += 1
            continue
        t = by_trip[row.trip_id]
        tone = formatting.tone(t.net)
        if t in opened:
            at = _minute(t.entry_ts)
            row.entry_close = _close_at(series, minutes, at)
            if row.entry_close is not None:
                row.marks.append(
                    Mark(row.number, "in", at, row.entry_close, tone, anchor=row.anchor)
                )
        if t.exit_ts.astimezone(IST).date() == day:
            at = _minute(t.exit_ts)
            row.exit_close = _close_at(series, minutes, at)
            if row.exit_close is not None:
                row.marks.append(
                    Mark(row.number, "out", at, row.exit_close, tone, anchor=row.anchor)
                )
        marks.extend(row.marks)

    opens, ends = prices.session(shown)
    view["svg"] = draw(candles, rows, marks, day, opens, ends) if candles else None
    view["day"] = (
        None
        if not candles
        else {
            "open": candles[0].open,
            "high": max(c.high for c in candles),
            "low": min(c.low for c in candles),
            "close": candles[-1].close,
        }
    )
    view["table"] = charts.text_table(
        [
            (
                Figure(r.number, "trade") if r.number is not None else "Opened earlier",
                r.entry,
                _points(r.entry_close),
                r.exit,
                _points(r.exit_close),
                _points(r.way),
                _points(r.against),
                _points(r.took),
                Figure(r.result, "rupees"),
            )
            for r in rows
            if r.underlying == shown and r.reason != CRUDE_MONTH_REASON
        ],
        (
            "Trade",
            "Opened",
            "Market then",
            "Closed",
            "Market then",
            "Went your way",
            "Against you",
            "You took",
            "Result",
        ),
        caption=f"{shown}, your trades on the chart, in points",
    )
    return view


def _points(value: Decimal | None):
    return "—" if value is None else Figure(value, "points")


def draw(
    candles: list[Candle],
    rows: list[Row],
    marks: list[Mark],
    day: date,
    opens: time,
    ends: time,
    *,
    minutes: int = FIVE,
) -> Markup:
    """The chart: candles, a line from each trade's entry to its exit, and the marks over them.
    ``minutes`` is how long one candle is: five on the day page, one when a trade is re-lived bar
    by bar. It draws only what it is given: the price range is the candles' and the
    marks', and the time axis is the session's, so nothing outside them reaches the page.

    Re-lived (``minutes`` other than five), two things change so the chart reads at 390 px, and the
    day page's drawing stays as it is: the candles stop a mark's tap short of the price labels, so
    a mark on the latest bar never sits on one; and of two marks closer than a tap, the lower one's
    number goes under it, so the two numbers never collide."""
    relived = minutes != FIVE
    start = datetime.combine(day, opens)
    span = max(1, int((datetime.combine(day, ends) - start).total_seconds() // 60))
    plot_w, plot_h = WIDTH - LEFT - RIGHT, HEIGHT - TOP - BOTTOM
    inner = plot_w - MARK_TAP if relived else plot_w  # where candles and marks may go
    lo = min([c.low for c in candles] + [mk.close for mk in marks])
    hi = max([c.high for c in candles] + [mk.close for mk in marks])
    pad = (hi - lo) * Decimal("0.08") or Decimal(1)
    lo, hi = lo - pad, hi + pad

    def x(t: datetime) -> float:
        return LEFT + inner * min(span, max(0, (t - start).total_seconds() / 60)) / span

    def y(v: Decimal) -> float:
        return TOP + plot_h * float((hi - v) / (hi - lo))

    slot = inner * minutes / span
    body = max(1.0, slot * 0.7)
    out = [
        (
            f'<svg class="dc-chart" viewBox="0 0 {WIDTH} {HEIGHT}" width="100%" role="img" '
            f'aria-label="The market that day, in {"five" if minutes == FIVE else "one"}-minute '
            "candles, "
            f'with your trades on it">'
        )
    ]
    for v in (hi - pad, (hi + lo) / 2, lo + pad):
        out.append(
            f'<line x1="{LEFT}" x2="{LEFT + plot_w}" y1="{y(v):.1f}" y2="{y(v):.1f}" '
            'class="ch-grid"/>'
            f'<text x="{LEFT + plot_w + 4}" y="{y(v) + 4:.1f}" '
            f'class="ch-axis">{formatting.count(v)}</text>'
        )
    for c in candles:
        cx = x(c.start) + slot / 2
        kind = "up" if c.close >= c.open else "down"
        top, bottom = y(max(c.open, c.close)), y(min(c.open, c.close))
        out.append(
            f'<line x1="{cx:.1f}" x2="{cx:.1f}" y1="{y(c.high):.1f}" y2="{y(c.low):.1f}" '
            f'class="dc-wick dc-wick--{kind}"/>'
            f'<rect x="{cx - body / 2:.1f}" y="{top:.1f}" width="{body:.1f}" '
            f'height="{max(1.0, bottom - top):.1f}" class="dc-body dc-body--{kind}"/>'
        )
    for mk in marks:
        mk.x, mk.y = x(mk.at) + slot / 2, y(mk.close)
    _nudge(marks)
    for row in rows:
        if len(row.marks) == 2:
            a, b = row.marks
            out.append(
                f'<line x1="{a.x:.1f}" y1="{a.y:.1f}" x2="{b.x:.1f}" y2="{b.y:.1f}" '
                f'class="dc-line dc-line--{a.tone}"/>'
            )
    under = _under(marks) if relived else set()
    for mk in marks:
        # A held position's mark links to its row and, like the row, carries no number.
        key = mk.anchor if mk.number is None else mk.number
        label_y = mk.y + 13 if id(mk) in under else mk.y - 7
        label = (
            ""
            if mk.number is None
            else (
                f'<text x="{mk.x:.1f}" y="{label_y:.1f}" class="dc-number" '
                f'text-anchor="middle">{mk.number}</text>'
            )
        )
        out.append(
            f'<a href="#{mk.anchor}" data-mark="{key}-{mk.side}" '
            f'data-close="{mk.close.normalize():f}">'
            f'<circle cx="{mk.x:.1f}" cy="{mk.y:.1f}" r="{MARK_TAP / 2}" class="dc-tap"/>'
            f'<circle cx="{mk.x:.1f}" cy="{mk.y:.1f}" r="4" class="dc-mark dc-mark--{mk.side} '
            f'dc-mark--{mk.tone}"/>{label}</a>'
        )
    hours = [
        (x(start + timedelta(minutes=m)), opens.hour * 60 + opens.minute + m)
        for m in range(0, span + 1, 60 if span <= 7 * 60 else 120)
    ]
    # Re-lived, a whole day is about a pixel a minute: an hour's labels would run together (the
    # open's runs right from its x, the next is centred on its own), so they keep a wider gap.
    gap: dict[str, Any] = {"gap": RELIVED_LABEL_GAP} if relived else {}
    out.extend(
        str(label.svg)
        for label in charts.time_labels(hours, kind="minute", y=HEIGHT - 6, left=LEFT, **gap)
    )
    out.append("</svg>")
    return Markup("".join(out))


def _under(marks: list[Mark]) -> set[int]:
    """The marks whose number goes under them: of two closer than a tap, the lower one (the later
    one when level). The higher keeps its number above, so neither number sits on the other or on
    the other's mark."""
    out: set[int] = set()
    for i, a in enumerate(marks):
        for b in marks[i + 1 :]:
            if abs(a.x - b.x) < MARK_TAP and abs(a.y - b.y) < MARK_TAP:
                lower = a if a.y > b.y else b if b.y > a.y else max(a, b, key=lambda k: k.x)
                out.add(id(lower))
    return out


def _nudge(marks: list[Mark]) -> None:
    """Marks that would sit on one another move apart, never hidden: each is kept a tap apart."""
    placed: list[Mark] = []
    for mk in sorted(marks, key=lambda k: (k.x, k.y)):
        while any(
            abs(mk.x - p.x) < MARK_TAP / 2 and abs(mk.y - p.y) < MARK_TAP / 2 for p in placed
        ):
            mk.y = max(TOP, mk.y - MARK_TAP / 2)
            if mk.y == TOP:
                mk.x += MARK_TAP / 2
        placed.append(mk)
