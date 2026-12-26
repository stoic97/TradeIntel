"""One chart toolkit for every Scope chart (TICKET-992).

Pure functions: numbers in, numbers or SVG markup out. No request, no database, no template.
Every chart a trader reads draws its axis labels, ticks, axis, time labels, cell colours,
hatching and text table here, so two charts can't round the same rupee two ways.

Decided here:

* **An axis label** is written as a trader's chart writes it: ₹20k, −₹47.5k, ₹1.2L. A tick that
  isn't a whole thousand keeps its half, never rounded to the next thousand.
* **Ticks** step by 1, 2, 2.5 or 5 times a power of ten, about five of them, never below a
  rupee, and the range widens to whole steps.
* **Colour belongs to rupees alone.** A rupee value is green or red by its sign, in four steps
  by its size; a count or a rate is ink, whatever it is; a zero or an empty cell is the surface.
* **A rate axis** (a win rate, "N of 100") is labelled by its whole number, with no rupee and no
  percent sign; ``rate_scale`` places a rate, so a bar and a line chart of rates share one scale.
* **Hatching** is the kit's own pattern (``chart__hatch``), the one the clock uses for an hour
  with too few trades.
* **Every chart has its figures as text**, in a plain table, each through ``Figure``.

Classes are ``<prefix>-<role>``. The prefix is ``ch`` (styled in ``app.css`` under
``/* charts toolkit */``); the home card (987) passes its own ``hy`` so its markup stays as it was.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_CEILING, ROUND_FLOOR, Decimal
from typing import cast

from markupsafe import Markup, escape

from services.production.api import formatting
from services.production.api.figures import Figure, opened, through_figure
from services.production.ctr.adapters import units

LAKH = Decimal(10) ** 5
"""The Indian hundred thousand an axis label counts in."""

THOUSAND = Decimal(10) ** 3
STEPS = (Decimal(1), Decimal(2), Decimal("2.5"), Decimal(5), Decimal(10))
TICKS = 5
"""About this many steps on an axis."""

MIN_GAP = 28
"""Pixels between two time labels at the 358-px drawing width; a closer one is skipped."""

TONE_STEPS = 4
RUPEE_NOUNS = frozenset({"rupees", "rupee"})


# ---------- labels and ticks ----------


def short(value: Decimal) -> str:
    """An axis label, as a trader's chart writes it: ₹20k, −₹47.5k, ₹1.5L."""
    if not value:
        return "₹0"
    sign = formatting.MINUS if value < 0 else ""
    a = abs(value)
    if a >= LAKH:
        lakh = a / LAKH
        return (
            f"{sign}₹{lakh.normalize():f}L"
            if lakh == lakh.to_integral_value()
            else f"{sign}₹{lakh:.1f}L"
        )
    if a >= THOUSAND:
        k = a / THOUSAND
        return f"{sign}₹{int(k)}k" if k == k.to_integral_value() else f"{sign}₹{k:.1f}k"
    return f"{sign}₹{int(a)}"


def ticks(lo: Decimal, hi: Decimal) -> tuple[Decimal, Decimal, Decimal]:
    """Round steps covering lo..hi: (new lo, new hi, step). The step is 1, 2, 2.5 or 5 times a
    power of ten, never under a rupee, chosen so about TICKS of them span the range."""
    raw = (Decimal(hi) - Decimal(lo)) / TICKS or Decimal(1)
    mag = Decimal(10) ** max(0, raw.adjusted())
    tick = next(m * mag for m in STEPS if m * mag >= raw)
    lo = (Decimal(lo) / tick).to_integral_value(rounding=ROUND_FLOOR) * tick
    hi = (Decimal(hi) / tick).to_integral_value(rounding=ROUND_CEILING) * tick
    return lo, hi, tick


# ---------- the price axis ----------


def axis(
    lo: Decimal,
    hi: Decimal,
    tick: Decimal,
    y: Callable[[Decimal], float],
    *,
    left: float,
    right: float,
    width: float,
    ref: tuple[Decimal, str] | None = None,
    last: Decimal | None = None,
    p: str = "ch",
    ref_cls: str | None = None,
    hide_under_last: bool = False,
) -> tuple[Markup, Markup]:
    """The right-hand price axis, as two layers: what sits behind the marks (gridlines with their
    labels, the ₹0 line when ₹0 is in range, a dashed reference line with its label) and what
    sits in front (the last value's tag, coloured by its sign).

    ``hide_under_last`` drops a gridline's label that the last value's 16 px tag would sit on
    (the gridline itself stays), so the two never print over each other."""
    x0, x1 = left, width - right
    back = []
    v = lo
    under = y(last) if (hide_under_last and last is not None) else None
    while v <= hi:
        label = (
            f'<text x="{x1 + 6}" y="{y(v) + 4:.1f}" class="{p}-axis">{short(v)}</text>'
            if under is None or abs(y(v) - under) >= 16
            else ""
        )
        back.append(
            f'<line x1="{x0}" x2="{x1}" y1="{y(v):.1f}" y2="{y(v):.1f}" class="{p}-grid"/>' + label
        )
        v += tick
    if lo <= 0 <= hi:
        zero = y(Decimal(0))
        back.append(f'<line x1="{x0}" x2="{x1}" y1="{zero:.1f}" y2="{zero:.1f}" class="{p}-zero"/>')
    if ref is not None and lo <= ref[0] <= hi:
        ry = y(ref[0])
        back.append(
            f'<line x1="{x0}" x2="{x1}" y1="{ry:.1f}" y2="{ry:.1f}" class="{ref_cls or p + "-ref"}'
            '"/>'
            f'<text x="{x1 - 2}" y="{ry - 4:.1f}" class="{p}-tag" '
            f'text-anchor="end">{escape(ref[1])}</text>'
        )
    front = ""
    if last is not None:
        ly = y(last)
        front = (
            f'<rect x="{x1 + 1}" y="{ly - 8:.1f}" width="{right - 1}" height="16" rx="3" '
            f'class="{p}-last {p}-last--{formatting.tone(last)}"/>'
            f'<text x="{x1 + 5}" y="{ly + 4:.1f}" class="{p}-last-text">{short(last)}</text>'
        )
    return Markup("".join(back)), Markup(front)


# ---------- the rate axis ----------


def rate_scale(lo, hi, start: float, end: float) -> Callable[[object], float]:
    """Where a rate ("N of 100") sits between two edges of a drawing: ``lo`` at ``start``, ``hi``
    at ``end``. Across a bar the edges are 0 and its width; up a chart, the foot then the top.
    A range of one value puts it at ``start``."""
    span = (hi - lo) or 1
    return lambda v: start + (v - lo) * (end - start) / span


def rate_axis(
    lo,
    hi,
    tick,
    y: Callable[[object], float],
    *,
    left: float,
    right: float,
    width: float,
    p: str = "ch",
) -> Markup:
    """The right-hand axis of a chart of rates: a gridline at each tick with its label, written as
    the whole number of 100 it is, with no rupee and no percent sign."""
    x0, x1 = left, width - right
    out = []
    v = lo
    while v <= hi:
        out.append(
            f'<line x1="{x0}" x2="{x1}" y1="{y(v):.1f}" y2="{y(v):.1f}" class="{p}-grid"/>'
            f'<text x="{x1 + 6}" y="{y(v) + 4:.1f}" class="{p}-axis">{v}</text>'
        )
        v += tick
    return Markup("".join(out))


def rate_axis_across(
    lo, hi, tick, x: Callable[[object], float], *, top: float, bottom: float, p: str = "ch"
) -> Markup:
    """The axis along a bar of rates: a gridline at each tick from ``top`` to ``bottom``, and its
    label under the bar as the whole number of 100 it is. The two edge labels hang inward, so
    neither runs past the drawing."""
    out = []
    v = lo
    while v <= hi:
        anchor = ' text-anchor="start"' if v == lo else ' text-anchor="end"' if v == hi else ""
        out.append(
            f'<line x1="{x(v):.1f}" x2="{x(v):.1f}" y1="{top}" y2="{bottom}" class="{p}-grid"/>'
            f'<text x="{x(v):.1f}" y="{bottom + 12}"{anchor} class="{p}-axis {p}-axis--x">{v}'
            "</text>"
        )
        v += tick
    return Markup("".join(out))


def rate_chart(cls: str, width: float, height: float, label: str, parts: Iterable) -> Markup:
    """A chart of rates as one drawing: its class, its size, the name a screen reader reads, then
    its parts in order. The drawing scales to its card, so a phone never scrolls it."""
    return Markup(
        f'<svg class="{cls}" viewBox="0 0 {width} {height}" width="100%" role="img" '
        f'aria-label="{escape(label)}">' + "".join(str(part) for part in parts) + "</svg>"
    )


# ---------- two groups, side by side ----------
# One row sets a group beside another, each group on its own line with its figure printed by the
# page. The drawing is the thing itself where it can be: a wait is a line from one trade to the
# next, lots are boxes to count, a rate is ten cells of a hundred. Ink and faint tell the two
# groups apart; these are counts, so never a rupee colour. The figure is always in words beside
# the drawing, so each drawing is hidden from a screen reader.

PAIR_W, PAIR_H = 300, 24
PAIR_END = 6
"""Room at each end of a wait line for its marks."""

SHORTEST_SCALE = 10
"""Minutes a wait line's scale never goes under, so one minute against two isn't drawn as a gulf.
A drawing choice, not a finding: the minutes are printed beside it."""

LOT, LOT_GAP, MOST_BOXES = 22, 6, 10
"""A lot's box, the room between two, and how many a phone's row can hold."""

CELL_GAP = 4


def _pair(parts: str, p: str) -> Markup:
    return Markup(
        f'<svg class="{p}-pair" viewBox="0 0 {PAIR_W} {PAIR_H}" aria-hidden="true" '
        f'focusable="false">{parts}</svg>'
    )


def not_drawn(p: str = "ch") -> Markup:
    """A group its page gives no value: hatched, with no shape that could be read as a zero."""
    return _pair(hatch(0, 4, PAIR_W, PAIR_H - 8), p)


def wait_line(minutes, longest, tone: str, p: str = "ch") -> Markup:
    """How long until the next trade: a ring where the last one closed, a line as long as the
    wait, and a stroke where the next one opened."""
    span, mid = PAIR_W - 2 * PAIR_END, PAIR_H / 2
    wide = float(minutes) / max(float(longest), SHORTEST_SCALE) * span
    end = PAIR_END + wide
    return _pair(
        f'<line x1="{PAIR_END}" x2="{PAIR_W - PAIR_END}" y1="{mid}" y2="{mid}" class="{p}-grid"/>'
        f'<rect class="{p}-wait {p}-tone--{tone}" x="{PAIR_END}" y="{mid - 2}" width="{wide:.1f}" '
        f'height="4"/><circle class="{p}-ring {p}-edge--{tone}" cx="{PAIR_END}" cy="{mid}" r="5"/>'
        f'<rect class="{p}-open {p}-tone--{tone}" x="{end - 2:.1f}" y="2" width="4" '
        f'height="{PAIR_H - 4}"/>',
        p,
    )


def lot_boxes(lots, most, tone: str, p: str = "ch") -> Markup:
    """An average size as boxes, one a lot, the last one filled by its part. When either group is
    over what a phone's row holds, both are drawn as bars on one scale instead."""
    lots, most = float(lots), float(most)
    if most > MOST_BOXES:
        wide = lots / most * PAIR_W
        return _pair(
            f'<rect class="{p}-bar {p}-tone--{tone}" x="0" y="5" width="{wide:.1f}" '
            f'height="{PAIR_H - 10}"/>',
            p,
        )
    parts, left, x = "", lots, 1.0
    while left > 0.001:
        fill = min(1.0, left)
        parts += (
            f'<rect class="{p}-lot {p}-tone--{tone}" x="{x:.1f}" y="1" width="{fill * LOT:.1f}" '
            f'height="{LOT}"/><rect class="{p}-box {p}-edge--{tone}" x="{x:.1f}" y="1" '
            f'width="{LOT}" height="{LOT}"/>'
        )
        left -= fill
        x += LOT + LOT_GAP
    return _pair(parts, p)


def tenths(rate, tone: str, p: str = "ch") -> Markup:
    """A rate as ten cells of a hundred, the last one filled by its part, so it can be counted
    and two close rates still look close."""
    step = PAIR_W / 10
    cell, parts, left = step - CELL_GAP, "", float(rate) / 10
    for k in range(10):
        fill = max(0.0, min(1.0, left - k))
        x = k * step + CELL_GAP / 2
        if fill > 0.001:
            parts += (
                f'<rect class="{p}-tenth {p}-tone--{tone}" x="{x:.1f}" y="4" '
                f'width="{fill * cell:.1f}" height="{PAIR_H - 8}"/>'
            )
        parts += (
            f'<rect class="{p}-cell-edge" x="{x:.1f}" y="4" width="{cell:.1f}" '
            f'height="{PAIR_H - 8}"/>'
        )
    return _pair(parts, p)


# ---------- time labels ----------


@dataclass(frozen=True)
class Label:
    index: int
    """Which point it belongs to, so a chart can draw it beside that point."""
    x: float
    text: str
    svg: Markup


def _month_text(key: str, kind: str, first: bool) -> str | None:
    year, month = key[:4], key[5:7]
    if kind == "year":
        return year if (month == "01" or first) else None
    return year if month == "01" else date(int(year), int(month), 1).strftime("%b")


def time_labels(
    points: Sequence[tuple[float, object]],
    *,
    kind: str,
    y: float,
    left: float = 6,
    gap: float = MIN_GAP,
    p: str = "ch",
) -> list[Label]:
    """Labels under a time axis, skipping any closer than ``gap`` to the one before.

    ``points`` are (x, key) in order. ``kind``:
    * ``month``: key an ISO date or period; the first point of each month, its short name,
      January as its year;
    * ``year``: the first point, and each January, as the year;
    * ``minute``: key minutes since midnight, every point, as 09:15;
    * ``offset``: key minutes after an event, every point, as 0, 5 … 30.
    """
    out: list[Label] = []
    last_month, last_x = None, -99.0
    for i, (x, key) in enumerate(points):
        if kind in ("month", "year"):
            month = str(key)[:7]
            if month == last_month:
                continue
            last_month = month
            text = _month_text(month, kind, i == 0)
        elif kind == "minute":
            minutes = cast(float, key)  # a minute key is minutes since midnight (docstring)
            text = f"{int(minutes) // 60:02d}:{int(minutes) % 60:02d}"
        elif kind == "offset":
            text = str(int(cast(float, key)))  # an offset key is minutes after the event
        else:
            raise ValueError(f"unknown time label kind {kind!r}")
        if text and x - last_x >= gap:
            anchor = ' text-anchor="start"' if x < 18 else ""
            svg = Markup(
                f'<text x="{max(x, left):.1f}" y="{y}" class="{p}-axis {p}-axis--x"{anchor}>{text}'
                "</text>"
            )
            out.append(Label(i, x, text, svg))
            last_x = x
    return out


# ---------- cells ----------


def _rupees(value) -> Decimal | None:
    """The value as rupees, or None when it isn't rupees (a count, a rate) and must stay ink."""
    if isinstance(value, Figure):
        return Decimal(value.value) if value.noun in RUPEE_NOUNS else None
    if isinstance(value, Decimal):
        return value
    return None


def cell_tone(value, scale: Decimal, p: str = "ch") -> str:
    """A heatmap or calendar cell's classes. Rupees are green or red by sign, in up to four steps
    of strength by size against ``scale``; zero or empty is the surface; anything that isn't
    rupees, a count or a rate, is ink."""
    if value is None or (isinstance(value, Figure) and value.value is None):
        return f"{p}-cell {p}-cell--surface"
    rupees = _rupees(value)
    if rupees is None:
        return f"{p}-cell {p}-cell--ink"
    if rupees == 0:
        return f"{p}-cell {p}-cell--surface"
    scale = abs(Decimal(scale))
    share = abs(rupees) / scale if scale else Decimal(TONE_STEPS)
    step = min(
        TONE_STEPS, max(1, int((share * TONE_STEPS).to_integral_value(rounding=ROUND_CEILING)))
    )
    return f"{p}-cell {p}-cell--{'gain' if rupees > 0 else 'loss'}-{step}"


def hatch(x: float, y: float, w: float, h: float) -> Markup:
    """A group under the minimum, hatched with the kit's pattern, as the clock hatches an hour."""
    return Markup(
        f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" class="chart__hatch"/>'
    )


# ---------- the chart as text ----------

_WRITE = {
    "rupees": through_figure(formatting.rupees),
    "rupee": through_figure(formatting.rupees),
    "percent": through_figure(formatting.out_of_a_hundred),
    "lots": through_figure(formatting.lots),
}
_COUNT = through_figure(formatting.count)


def _cell(value) -> str:
    if isinstance(value, Figure):
        write = _WRITE.get(value.noun, _COUNT)
        return f'<td class="table__num num">{escape(write(value))}</td>'
    if isinstance(value, (int, float, Decimal)) and not isinstance(value, bool):
        raise TypeError(f"a number in a chart's table must be a Figure: {value!r}")
    return f"<td>{escape(value)}</td>"


def text_table(
    rows: Iterable[Sequence],
    headings: Sequence[str],
    *,
    caption: str | None = None,
    p: str = "ch",
    labelled_by: str | None = None,
) -> Markup:
    """A chart's figures as a plain table, for a screen reader and for anyone who reads numbers
    rather than shapes. Text cells are labels; every number is a Figure. ``labelled_by`` is the
    id of a heading the page draws outside the table, in place of a caption: the table is named
    by it, and each header says it heads a column."""
    named = f' aria-labelledby="{escape(labelled_by)}"' if labelled_by else ""
    th = '<th scope="col">' if labelled_by else "<th>"
    out = [f'<table class="table {p}-table"{named}>']
    if caption:
        out.append(f"<caption>{escape(caption)}</caption>")
    out.append(
        "<thead><tr>" + "".join(f"{th}{escape(h)}</th>" for h in headings) + "</tr></thead><tbody>"
    )
    for row in rows:
        out.append("<tr>" + "".join(_cell(v) for v in row) + "</tr>")
    out.append("</tbody></table>")
    return Markup("".join(out))


# ---------- dots by row (kit format) ----------


def _dot(cx: float, cy: float, r: float) -> str:
    return f"M{cx - r:.1f} {cy:.1f}a{r:g} {r:g} 0 1 0 {2 * r:g} 0a{r:g} {r:g} 0 1 0 {-2 * r:g} 0"


def dot_rows(
    rows: Sequence[tuple[Sequence[float], Decimal | None, bool]],
    w: float,
    h: float,
    mini: bool = False,
) -> dict:
    """Two rows of dots, one per trade at its size, each row's average as a tick: the shape of
    the kit's "how long you hold" chart, in the kit's format (``{"w", "h", "parts"}``) so a card,
    a fact page and the dial's mini draw it the same way. A row flagged thin (under the
    minimum) is hatched with the kit's pattern and its average isn't drawn.

    ``rows`` is ``[(values, average, thin), ...]``: the first row's dots are ink, the second's
    faint. The scale is the largest value on either row, from zero."""
    ys = [h * 0.3, h * 0.72]
    r, t = (1.3 if mini else 3.2), (3 if mini else 8)
    top = max([float(v) for vals, _, _ in rows for v in vals] or [1.0]) or 1.0

    def x(v: float | Decimal) -> float:
        return r + float(v) / top * (w - 2 * r)

    parts: list[dict] = []
    for y, (_vals, _avg, thin) in zip(ys, rows, strict=False):
        if thin:
            parts.append({"role": "hatch", "d": f"M0 {y - t:.1f}H{w:g}V{y + t:.1f}H0Z"})
    parts.append({"role": "axis", "d": "".join(f"M0 {y:.1f}H{w:g}" for y in ys[: len(rows)])})
    for role, y, (vals, _avg, _thin) in zip(("ink", "faint"), ys, rows, strict=False):
        if vals:
            parts.append({"role": role, "d": "".join(_dot(x(v), y, r) for v in vals)})
    ticks_d = "".join(
        f"M{x(avg):.1f} {y - t:.1f}V{y + t:.1f}"
        for y, (_vals, avg, thin) in zip(ys, rows, strict=False)
        if avg is not None and not thin
    )
    if ticks_d:
        parts.append({"role": "stroke", "d": ticks_d})
    return {"w": w, "h": h, "parts": parts}


# ---------- the hero screens' three forms ----------
# Drawn from figures their pages already decided: each places a value, none works one out. A
# rupee bar takes its sign's colour; a count is ink. The figures sit beside each form as text.

HALF = Decimal(50)


def split_bar(values: Sequence[Decimal]) -> list[dict]:
    """A signed pair (or more), from one zero line: each value's side and its width as a share of
    its half of the track, scaled to the largest, as Your numbers draws a row's bar."""
    scale = max((abs(Decimal(v)) for v in values), default=Decimal(0))
    return [
        {
            "tone": formatting.tone(Decimal(v)),
            "width": (abs(Decimal(v)) / scale * HALF).quantize(Decimal("0.1"))
            if scale
            else Decimal(0),
            "from": "left" if v > 0 else "right",
        }
        for v in values
    ]


def count_meter(k: int, n: int) -> dict:
    """k of n, in ink: the share of the track the k fill. A count is never coloured."""
    width = (Decimal(k) / Decimal(n) * 100).quantize(Decimal("0.1")) if n else Decimal(0)
    return {"k": k, "n": n, "width": width}


@dataclass(frozen=True)
class Bar:
    label: str
    value: Decimal | None
    """None draws no bar: a slot with nothing in it, kept so the slots stay in order."""
    few: bool = False
    """Under its page's minimum: hatched, never coloured."""


@dataclass(frozen=True)
class Band:
    first: int
    last: int
    label: str
    """Shaded behind the bars from slot ``first`` to slot ``last``, its label above them."""


def diverging_bars(
    bars: Sequence[Bar],
    *,
    label: str,
    bands: Sequence[Band] = (),
    marked: int | None = None,
    w: float = 358,
    h: float = 150,
    p: str = "ch",
) -> Markup:
    """Bars up and down from one zero line, a slot each, the slot's label under it. A band shades
    the slots it spans; ``marked`` outlines one bar and writes its figure beside it. The drawing
    scales to its card: a phone never scrolls it."""
    top, foot = 16.0, 16.0
    plot = h - top - foot
    up = max((b.value for b in bars if b.value is not None and b.value > 0), default=Decimal(0))
    down = max((-b.value for b in bars if b.value is not None and b.value < 0), default=Decimal(0))
    span = (up + down) or Decimal(1)
    zero = top + float(up / span) * plot
    slot = w / max(len(bars), 1)
    out = []
    for band in bands:
        x = band.first * slot
        out.append(
            f'<rect x="{x:.1f}" y="{top}" width="{(band.last - band.first + 1) * slot:.1f}" '
            f'height="{plot}" class="{p}-band"/>'
            f'<text x="{x + 2:.1f}" y="{top - 4}" class="{p}-axis {p}-band-label">'
            f"{escape(band.label)}</text>"
        )
    out.append(f'<line x1="0" x2="{w}" y1="{zero:.1f}" y2="{zero:.1f}" class="{p}-zero"/>')
    for i, b in enumerate(bars):
        cx = i * slot + slot / 2
        if b.value is not None and b.value != 0:
            size = float(abs(b.value) / span) * plot
            y = zero - size if b.value > 0 else zero
            cls = "chart__hatch" if b.few else f"{p}-bar {p}-bar--{formatting.tone(b.value)}"
            out.append(
                f'<rect x="{i * slot + slot * 0.15:.1f}" y="{y:.1f}" width="{slot * 0.7:.1f}" '
                f'height="{max(size, 0.6):.1f}" class="{cls}"/>'
            )
            if i == marked:
                out.append(
                    f'<rect x="{i * slot + slot * 0.08:.1f}" y="{y - 2:.1f}" '
                    f'width="{slot * 0.84:.1f}" height="{max(size, 0.6) + 4:.1f}" '
                    f'class="{p}-mark"/>'
                )
        out.append(
            f'<text x="{cx:.1f}" y="{h - 4}" class="{p}-axis {p}-axis--x">{escape(b.label)}</text>'
        )
    return Markup(
        f'<svg class="{p}-diverging" viewBox="0 0 {w} {h}" width="100%" role="img" '
        f'aria-label="{escape(label)}">' + "".join(out) + "</svg>"
    )


def ink_widths(values: Sequence[Decimal]) -> list[Decimal]:
    """Counts side by side, in ink: each one's width as a share of the track, the largest full.
    Placed, never worked out: the counts are the ones their page prints."""
    scale = max((Decimal(v) for v in values), default=Decimal(0))
    return [
        (Decimal(v) / scale * 100).quantize(Decimal("0.1")) if scale > 0 else Decimal(0)
        for v in values
    ]


def staircase(
    steps: Sequence[tuple[Decimal, Decimal]],
    *,
    label: str,
    w: float = 358,
    h: float = 140,
    p: str = "ch",
) -> Markup:
    """A run stepping trade by trade: each step is one trade, drawn from where the running result
    stood before it to where it stood after (``steps`` is each trade's result and the running
    result after it, both as its page counts them). A step takes its trade's sign colour; a
    thin line carries the level across to the next step. The figures sit beside it as a table."""
    top, foot = 8.0, 16.0
    plot = h - top - foot
    levels = [Decimal(0), *(running for _, running in steps)]
    high, low = max(levels), min(levels)
    span = (high - low) or Decimal(1)

    def y(v: Decimal) -> float:
        return top + float((high - v) / span) * plot

    slot = w / max(len(steps), 1)
    every = 1 if len(steps) <= 15 else 5
    zero = y(Decimal(0))
    out = [f'<line x1="0" x2="{w}" y1="{zero:.1f}" y2="{zero:.1f}" class="{p}-zero"/>']
    before = Decimal(0)
    for i, (net, running) in enumerate(steps):
        y0, y1 = sorted((y(before), y(running)))
        out.append(
            f'<rect x="{i * slot + slot * 0.15:.1f}" y="{y0:.1f}" width="{slot * 0.7:.1f}" '
            f'height="{max(y1 - y0, 0.6):.1f}" class="{p}-step {p}-step--{formatting.tone(net)}"/>'
        )
        if i + 1 < len(steps):
            out.append(
                f'<line x1="{i * slot + slot * 0.85:.1f}" x2="{(i + 1) * slot + slot * 0.15:.1f}" '
                f'y1="{y(running):.1f}" y2="{y(running):.1f}" class="{p}-step-link"/>'
            )
        if (i + 1) % every == 0 or i == 0:
            out.append(
                f'<text x="{i * slot + slot / 2:.1f}" y="{h - 4}" class="{p}-axis {p}-axis--x">'
                f"{i + 1}</text>"
            )
        before = running
    return Markup(
        f'<svg class="{p}-staircase" viewBox="0 0 {w} {h}" width="100%" role="img" '
        f'aria-label="{escape(label)}">' + "".join(out) + "</svg>"
    )


# ---------- a book's two halves ----------

HALVES_W = 358  # the kit's chart width; the drawing scales to its card, so a phone never scrolls
HALVES_ROW = 40  # one half's row of the rate chart: its name, then the track with its marks
HALVES_BAR = 90  # a net bar's width
HALVES_REACH = 46  # the tallest net bar, up or down from the zero line
HALVES_ZERO = 62  # where the zero line sits down the net drawing
HALVES_NET_H = 148


def _halves_rates(rows: Sequence[tuple[str, Decimal | None, Decimal | None]], label: str) -> Markup:
    """Each half's rate beside its break-even on one rate scale, 0 to 100 of 100: the solid mark is
    the rate won at, the dashed mark the break-even. Both are ink. A half with no rate has no
    mark."""
    x = rate_scale(0, 100, 0, HALVES_W)
    top, h = 6, 6 + HALVES_ROW * len(rows) + 18
    parts: list[str] = [rate_axis_across(0, 100, 25, x, top=0, bottom=h - 18, p="hh")]
    for i, (name, win, need) in enumerate(rows):
        y = top + i * HALVES_ROW
        parts.append(f'<text x="0" y="{y + 9}" class="hh-name">{escape(name)}</text>')
        # The track is a thick line and the hatch a path, so no element carries a fixed width
        # attribute: the drawing scales to its column.
        parts.append(f'<line x1="0" x2="{HALVES_W}" y1="{y + 19}" y2="{y + 19}" class="hh-track"/>')
        if win is None:  # too few trades for a rate: hatched, never marked
            parts.append(f'<path d="M0 {y + 14}H{HALVES_W}V{y + 24}H0Z" class="chart__hatch"/>')
        for rate, role in ((need, "need"), (win, "win")):
            if rate is not None:
                parts.append(
                    f'<line x1="{x(rate):.1f}" x2="{x(rate):.1f}" y1="{y + 10}" y2="{y + 28}" '
                    f'class="hh-{role}"/>'
                )
    return rate_chart("hh-rates", HALVES_W, h, label, parts)


def _halves_nets(rows: Sequence[tuple[str, Decimal]], label: str) -> Markup:
    """Net per trade, a bar per half from one zero line: a gain stands on it, a loss hangs from it,
    each toned by its sign and written with its sign beside it."""
    most = max((abs(v) for _, v in rows), default=Decimal(0)) or Decimal(1)
    z = HALVES_ZERO
    parts = [f'<line x1="0" x2="{HALVES_W}" y1="{z}" y2="{z}" class="hh-zero"/>']
    for i, (name, value) in enumerate(rows):
        cx = HALVES_W * (0.28 + 0.44 * i)
        height = float(abs(value) / most) * HALVES_REACH
        tone = formatting.tone(value)
        if value:
            height = max(height, 1.0)
            y = z - height if value > 0 else z
            parts.append(
                f'<rect x="{cx - HALVES_BAR / 2:.1f}" y="{y:.1f}" width="{HALVES_BAR}" '
                f'height="{height:.1f}" class="hh-bar hh-bar--{tone}"/>'
            )
        ty = z - height - 4 if value >= 0 else z + height + 12
        parts.append(
            f'<text x="{cx:.1f}" y="{ty:.1f}" text-anchor="middle" class="hh-value '
            f'hh-value--{tone}">{escape(_WRITE["rupees"](Figure(value, "rupees")))}</text>'
        )
        parts.append(
            f'<text x="{cx:.1f}" y="{HALVES_NET_H - 4}" text-anchor="middle" '
            f'class="hh-name">{escape(name)}</text>'
        )
    return rate_chart("hh-nets", HALVES_W, HALVES_NET_H, label, parts)


def halves_chart(
    book: str,
    names: Sequence[str],
    halves: Sequence[tuple[Decimal | None, Decimal | None, Decimal]],
    written: Sequence[Sequence],
    labels: Sequence[str],
    *,
    notes: Sequence[str] = (),
) -> Markup:
    """One book's two halves as a figure: the rate it won at marked beside break-even on one rate
    scale, then net per trade as two bars from one zero line, then every figure as a text table.

    ``halves`` is ``[(win, break_even, net_per_trade), ...]``, one per name, as the table has them;
    ``written`` is each row of ``labels`` as the table writes it (each cell a Figure's link to its
    trades), one cell per half. The hidden text table writes them as plain text, so nothing a
    keyboard can reach is out of sight; the page's visible table keeps the links, so the
    drawing and its table can't differ. ``notes`` are the lines above each drawing: the rate's
    title, what its marks are, the net's title. Nothing here says which half is better."""

    def said(cell) -> str:
        return Markup(str(cell)).striptags()

    spoken = "; ".join(
        f"{name}: "
        + ", ".join(
            f"{label} {said(cells[i])}" for label, cells in zip(labels, written, strict=True)
        )
        for i, name in enumerate(names)
    )
    lines = [f'<p class="body-small hh-note">{escape(n)}</p>' for n in notes]
    return Markup(
        '<figure class="hh" data-chart="hidden-halves">'
        + (lines[0] if lines else "")
        + (lines[1] if len(lines) > 1 else "")
        + str(
            _halves_rates(
                [(n, h[0], h[1]) for n, h in zip(names, halves, strict=True)],
                f"{book}: {spoken}",
            )
        )
        + (lines[2] if len(lines) > 2 else "")
        + str(
            _halves_nets(
                [(n, h[2]) for n, h in zip(names, halves, strict=True)],
                f"{book}: net per trade, {names[0]} and {names[1]}",
            )
        )
        + f'<div class="table-scroll visually-hidden" role="group" aria-label="{escape(book)}">'
        + str(
            text_table(
                [
                    [label, *(said(c) for c in cells)]
                    for label, cells in zip(labels, written, strict=True)
                ],
                ["", *names],
                caption=book,
                p="hh",
            )
        )
        + "</div></figure>"
    )


# ---------- numbers to carry: a figure against its break-even mark ----------
# Its classes are ``ntc-<role>``, styled in static/css/pages/numbers-to-carry.css.

CARRY_W, CARRY_ROW_H = 358, 34


def carry_marks(
    book: str, rows: Sequence[tuple[str, float | Decimal, float | Decimal, str, str]]
) -> Markup:
    """One drawing for a book: a row per line, each a bar from zero to what the trader did and a
    mark where break-even is, on a scale of its own that runs from zero to just past the larger of
    the two. ``rows`` is ``[(name, you, mark, you_said, mark_said), ...]``: the figures, then as the
    page writes them for a screen reader. No colour: ink and grey only, since colour
    is for rupees. The figures are read from the table the page puts beside it, not from here."""
    parts = []
    for i, (name, you, mark, _you_said, _mark_said) in enumerate(rows):
        top = i * CARRY_ROW_H
        x = rate_scale(0, float(max(you, mark)) * 1.15 or 1, 0, CARRY_W)
        parts.append(
            f'<text x="0" y="{top + 11}" class="ntc-name">{escape(name)}</text>'
            f'<rect x="0" y="{top + 17}" width="{CARRY_W}" height="8" class="ntc-track"/>'
            f'<rect x="0" y="{top + 17}" width="{x(float(you)):.1f}" height="8" class="ntc-you"/>'
            f'<line x1="{x(float(mark)):.1f}" x2="{x(float(mark)):.1f}" y1="{top + 13}" '
            f'y2="{top + 29}" class="ntc-mark"/>'
        )
    label = f"{book}: " + "; ".join(
        f"{name}, you {you_said}, break-even {mark_said}"
        for name, _you, _mark, you_said, mark_said in rows
    )
    return rate_chart("ntc-chart", CARRY_W, CARRY_ROW_H * len(rows), label, parts)


# ---------- the ten days on one clock and one rupee scale ----------

TEN_W = 358  # the drawing's width; it scales to its column, so a phone never scrolls
TEN_LABEL = 84  # where a day's name ends and its line begins
TEN_NET = 62  # the width kept at the right for the day's result
TEN_ROW = 32  # one day's row
TEN_PAD = 4  # inside a row, above and below the line
TEN_HEAD = 18  # a group's heading
TEN_AXIS = 20  # the clock's labels, under the last row
TEN_DOT = 2.5
TEN_GROUPS = {"best": "Best five", "worst": "Worst five"}


@dataclass(frozen=True)
class TenDayStep:
    """One trade on a day's line: when it closed, where the running result stood once it had, and
    its own result (only its sign draws). ``at`` is minutes after midnight on the day the trade
    opened, and None for a trade that closed on a later day: that dot sits at the clock's end."""

    at: float | None
    running: Decimal
    result: Decimal


@dataclass(frozen=True)
class TenDay:
    iso: str
    label: str
    group: str  # "best" or "worst"
    href: str  # where the day's trades are
    net: Decimal
    start: float  # minutes after midnight when the first trade opened: the line starts here, at 0
    steps: tuple[TenDayStep, ...]  # in the order the trades closed


def _clock(days: Sequence[TenDay]) -> tuple[int, int]:
    """The one clock every day is drawn on: whole hours, from before the first trade of any day to
    after the last close that day's own."""
    moments = [d.start for d in days] + [s.at for d in days for s in d.steps if s.at is not None]
    lo = int(min(moments) // 60) * 60
    hi = -int(-max(moments) // 60) * 60
    return lo, (hi if hi > lo else lo + 60)


def _ten_row(
    d: TenDay, top: float, x: Callable[[float | None], float], zero: float, scale: float, x0: float
) -> str:
    """One day: its zero line, its running result as a line, a dot where each trade closed, its
    name and its result. The whole row is one link to the day's trades."""
    line = [f"{x(d.start):.2f},{zero:.2f}"]
    dots = []
    for step in d.steps:
        cx, cy = x(step.at), zero - float(step.running) * scale
        line.append(f"{cx:.2f},{cy:.2f}")
        dots.append(
            f'<circle class="td-dot td-dot--{formatting.tone(step.result)}" '
            f'cx="{cx:.2f}" cy="{cy:.2f}" r="{TEN_DOT}"/>'
        )
    mid = top + TEN_ROW / 2 + 4
    said = _WRITE["rupees"](Figure(d.net, "rupees"))
    return (
        f'<a class="td-day td-day--{d.group}" data-day="{escape(d.iso)}" data-group="{d.group}" '
        f'href="{escape(d.href)}" aria-label="{escape(d.label)}, {TEN_GROUPS[d.group].lower()}, '
        f'{escape(said)}: opens its trades">'
        f'<rect class="td-hit" x="0" y="{top:.2f}" width="{TEN_W}" height="{TEN_ROW}"/>'
        f'<text class="td-label" x="0" y="{mid:.2f}">{escape(d.label)}</text>'
        f'<line class="td-zero" x1="{x0:.2f}" x2="{x(None):.2f}" y1="{zero:.2f}" y2="{zero:.2f}"/>'
        f'<polyline class="td-run" fill="none" points="{" ".join(line)}"/>'
        f"{''.join(dots)}"
        f'<text class="td-net td-net--{formatting.tone(d.net)}" x="{TEN_W}" y="{mid:.2f}" '
        f'text-anchor="end">{escape(said)}</text></a>'
    )


def ten_days_chart(days: Sequence[TenDay]) -> Markup:
    """Ten days, the five best then the five worst, each as its running result through the day on
    one clock (across, in hours) and one rupee scale (the same pixels for every rupee, one zero
    line's height in every row), with a dot where each trade closed. A trade that closed on a later
    day sits at the clock's end. Each day is a link to its trades; the figures follow as a text
    table that is visually hidden, so its cells are plain text and nothing in it takes focus.
    Colour is for rupees: a dot, and a result, are green or red by sign; the lines are ink."""
    lo, hi = _clock(days)
    x0, x1 = TEN_LABEL, TEN_W - TEN_NET

    def x(minutes: float | None) -> float:
        return x1 if minutes is None else x0 + (minutes - lo) / (hi - lo) * (x1 - x0)

    values = [Decimal(0)] + [s.running for d in days for s in d.steps]
    top_value, low_value = max(values), min(values)
    scale = (TEN_ROW - 2 * TEN_PAD) / float((top_value - low_value) or Decimal(1))
    step = 60 if hi - lo <= 360 else 120
    parts: list[str] = []
    rows: list[str] = []
    y, group = 0.0, None
    for d in days:
        if d.group != group:
            group = d.group
            rows.append(f'<text class="td-group" x="0" y="{y + 12:.2f}">{TEN_GROUPS[group]}</text>')
            y += TEN_HEAD
        zero = y + TEN_PAD + float(top_value) * scale
        rows.append(_ten_row(d, y, x, zero, scale, x0))
        y += TEN_ROW
    for m in range(lo, hi + 1, step):
        parts.append(
            f'<line class="td-grid" x1="{x(m):.2f}" x2="{x(m):.2f}" y1="0" y2="{y:.2f}"/>'
            f'<text class="td-axis" x="{x(m):.2f}" y="{y + 14:.2f}" text-anchor="middle">'
            f"{m // 60:02d}:00</text>"
        )
    height = y + TEN_AXIS
    figures = text_table(
        [
            (
                d.label,
                TEN_GROUPS[d.group],
                str(len(d.steps)),
                _WRITE["rupees"](Figure(d.net, "rupees")),
            )
            for d in days
        ],
        ("Day", "Group", "Trades", "Result"),
        caption="The ten days, as numbers",
        p="td",
    )
    return Markup(
        '<figure class="td" data-chart="ten-days">'
        f'<svg class="td-svg" viewBox="0 0 {TEN_W} {height:.0f}" width="100%" role="img" '
        'aria-label="Your five best days and your five worst, each as your running result '
        'through the day, on one clock and one rupee scale">'
        + "".join(parts)
        + "".join(rows)
        + "</svg>"
        + '<div class="table-scroll visually-hidden" role="group" aria-label="The ten days">'
        + str(figures)
        + "</div></figure>"
    )


# ---------- books as one chart ----------
# Each book is a row: what it made or lost as a bar on one rupee scale shared by every row, its
# trades, and its win rate marked beside its break-even on one rate scale shared by every row.
# Colour is for the rupee bar and its figure alone; a count and a rate are ink, and the side of the
# zero line and the minus sign carry a result's sign as well. A row with no rate to draw (under the
# minimum, pooled, or one instrument of a pool) is hatched with the kit's pattern, never coloured,
# and says why in words the caller gives. Every figure is written by the filter every page uses;
# every bar and every figure opens the row's trades.

BOOKS_W = 358
BOOKS_BAR_H = 22
BOOKS_RATE_H = 14
BOOKS_AXIS_H = 18
COLOURED = "counted"
"""The one row state drawn in colour: a book with a win rate to show."""


@dataclass(frozen=True)
class BookBar:
    """One row of the books chart: the figures as the page prints them, in the order the page
    gives them. ``win`` and ``need`` are a win rate and its break-even; both None for a row with no
    rate. ``state`` is counted, thin, pooled or instrument."""

    name: str
    net: Decimal
    trades: int
    href: str | None
    win: Decimal | None
    need: Decimal | None
    note: str | None
    state: str
    only: str | None = None
    """The one instrument in a book of shares or futures, named beside it, so a sentence naming
    the instrument meets its book (rikk, 19 Dec 2026)."""
    same_day: int | None = None
    """The same-day trades a rate is over: the result is the whole book, held positions too, so
    the rate says what it counts (rikk's Scope home review, 26 Dec 2026)."""
    held: int | None = None
    """How many of the book's trades were held past the day, said beside its trades, so a green
    result over same-day trades that lost reads as what it is (rikk's ninth review)."""
    worst_day: str | None = None
    """The day the book lost most (ISO date) and what it lost: the line ends on the day a trader
    remembers, opening it (rikk's tenth review, 26 Dec 2026). None if it never lost a day."""
    worst_net: Decimal | None = None
    pooled: str | None = None
    """On Scope home, the pooled row's link to the instruments under the chart ("8 instruments,
    pooled"); None for every other row and every other page."""


def books_scale(nets: Iterable[Decimal]) -> tuple[Decimal, Decimal]:
    """The one rupee scale for a set of rows: round steps that hold every result and the zero."""
    values = [Decimal(n) for n in nets] or [Decimal(0)]
    lo, hi, _tick = ticks(min(Decimal(0), *values), max(Decimal(0), *values))
    return lo, hi


def _opens(href: str | None, noun: str, value, text) -> Markup:
    if not href:
        return Markup(escape(text))
    return opened(Figure(value, noun, opens=href), text)


def _books_bar(row: BookBar, x: Callable[[object], float], zero: float) -> Markup:
    written = formatting.rupees(row.net)
    end = x(float(row.net))
    left, wide = (min(zero, end), abs(end - zero))
    if row.state != COLOURED:
        # the rupees' sign kept beside the hatch: Scope home colours every rupee bar by it, the
        # hatch being about a win rate, which home doesn't draw
        cls = (
            "chart__hatch books-chart__fill books-chart__fill--hatched "
            f"books-chart__fill--sign-{formatting.tone(row.net)}"
        )
    else:  # a result printed as ₹0 is plain, as the figure beside it is
        cls = f"books-chart__fill books-chart__fill--{formatting.tone(row.net)}"
    label = f"{row.name}: {written} on {formatting.count(row.trades)} {units.noun(row.trades)}"
    svg = (
        f'<svg class="books-chart__bar" viewBox="0 0 {BOOKS_W} {BOOKS_BAR_H}" width="100%" '
        f'role="img" aria-label="{escape(label)}">'
        f'<line x1="{zero:.1f}" x2="{zero:.1f}" y1="0" y2="{BOOKS_BAR_H}" '
        'class="books-chart__zero"/>'
        f'<rect x="{left:.1f}" y="4" width="{wide:.1f}" height="14" class="{cls}"/></svg>'
    )
    if not row.href:
        return Markup(svg)
    return Markup(
        f'<a class="books-chart__bar-link" href="{escape(row.href)}" '
        f'aria-label="{escape(label)}: open the trades behind it">{svg}</a>'
    )


def _books_rate(win: Decimal, need: Decimal) -> Markup:
    x = rate_scale(0, 100, 0, BOOKS_W)
    won, needed = float(win), float(need)
    lo, hi = sorted((won, needed))
    side = "short" if needed > won else "above"
    grid = "".join(
        f'<line x1="{x(v):.1f}" x2="{x(v):.1f}" y1="0" y2="{BOOKS_RATE_H}" class="ch-grid"/>'
        for v in (0, 50, 100)
    )
    return Markup(
        f'<svg class="books-chart__rate" viewBox="0 0 {BOOKS_W} {BOOKS_RATE_H}" width="100%" '
        'aria-hidden="true" focusable="false">'
        f'<rect x="0" y="4" width="{BOOKS_W}" height="6" class="books-chart__track"/>{grid}'
        f'<rect x="{x(lo):.1f}" y="4" width="{x(hi) - x(lo):.1f}" height="6" '
        f'class="books-chart__gap books-chart__gap--{side}"/>'
        f'<line x1="{x(won):.1f}" x2="{x(won):.1f}" y1="0" y2="{BOOKS_RATE_H}" '
        'class="books-chart__win"/>'
        f'<line x1="{x(needed):.1f}" x2="{x(needed):.1f}" y1="0" y2="{BOOKS_RATE_H}" '
        'class="books-chart__need"/></svg>'
    )


def _held(row: BookBar) -> str:
    if not row.held:
        return ""
    held = formatting.count(row.held)
    return f' <span class="books-chart__held">· {held} held past the day</span>'


def _worst(row: BookBar) -> str:
    """The day the book lost most. Its date opens the day, as home's list did; the amount is plain,
    as a day page holds every book's trades that day, not only this book's."""
    if not row.worst_day or row.worst_net is None:
        return ""
    tone = formatting.tone(row.worst_net)
    return (
        ' <span class="books-chart__sep">·</span> '
        f'<span class="books-chart__worst">Worst day: {formatting.day_link(row.worst_day)}, '
        f'<span class="num num--{tone}">{escape(formatting.rupees(row.worst_net))}</span></span>'
    )


def _only(row: BookBar) -> str:
    return f' <span class="books-chart__only">· {escape(row.only)}</span>' if row.only else ""


def _books_row(row: BookBar, x: Callable[[object], float], zero: float) -> str:
    # Every rupee figure takes its sign's colour (rikk's ruling, 19 Dec 2026); a
    # book under the minimum still says so by its hatched bar and its note.
    tone = formatting.tone(row.net)
    result = _opens(row.href, "rupees", row.net, formatting.rupees(row.net))
    trades = _opens(
        row.href,
        units.noun(),
        row.trades,
        f"{formatting.count(row.trades)} {units.noun(row.trades)}",
    )
    if row.win is not None and row.need is not None:
        rate = (
            f"win rate {formatting.out_of_a_hundred_beside(row.win, row.need)} · "
            f"break-even {formatting.out_of_a_hundred_beside(row.need, row.win)}"
        )
        if row.same_day is None:
            said = rate[0].upper() + rate[1:]
        else:
            noun = "trade" if row.same_day == 1 else "trades"
            said = f"Over its {formatting.count(row.same_day)} same-day {noun}: {rate}"
        marks = _books_rate(row.win, row.need)
        rate = f'<span class="books-chart__rate-text">{escape(said)}</span>{marks}'
    else:
        rate = f'<span class="books-chart__note">{escape(row.note or "")}</span>'
    if row.pooled:
        rate += (
            f'<a class="link books-chart__pooled" href="#books-chart-other">'
            f"{escape(row.pooled)} ›</a>"
        )
    return (
        f'<li class="books-chart__row" data-book="{escape(row.name)}" data-state="{row.state}">'
        f'<p class="books-chart__head"><span class="books-chart__name">{escape(row.name)}'
        f"{_only(row)}</span> "
        f'<span class="books-chart__result num num--{tone}">{result}</span></p>'
        f"{_books_bar(row, x, zero)}"
        f'<p class="books-chart__meta"><span class="books-chart__trades">{trades}</span>'
        f"{_held(row)}{_worst(row)}</p>"
        f'<div class="books-chart__rate-line">{rate}</div></li>'
    )


def _books_axis(lo: Decimal, hi: Decimal, x: Callable[[object], float]) -> Markup:
    """The shared axes under the rows: rupees on the one scale, then rates on theirs."""
    _lo, _hi, tick = ticks(lo, hi)
    out, v = [], lo
    while v <= hi:
        anchor = ' text-anchor="start"' if v == lo else ' text-anchor="end"' if v == hi else ""
        out.append(
            f'<line x1="{x(float(v)):.1f}" x2="{x(float(v)):.1f}" y1="0" y2="4" class="ch-grid"/>'
            f'<text x="{x(float(v)):.1f}" y="{BOOKS_AXIS_H - 4}"{anchor} '
            f'class="ch-axis ch-axis--x">{short(v)}</text>'
        )
        v += tick
    y = rate_scale(0, 100, 0, BOOKS_W)
    rates = rate_axis_across(0, 100, 50, y, top=0, bottom=4)
    return Markup(
        '<div class="books-chart__axes">'
        '<p class="books-chart__axis-name">Result</p>'
        f'<svg class="books-chart__axis" viewBox="0 0 {BOOKS_W} {BOOKS_AXIS_H}" width="100%" '
        'aria-hidden="true" focusable="false">' + "".join(out) + "</svg>"
        '<p class="books-chart__axis-name">Win rate and break-even, out of 100</p>'
        f'<svg class="books-chart__axis" viewBox="0 0 {BOOKS_W} {BOOKS_AXIS_H + 4}" width="100%" '
        f'aria-hidden="true" focusable="false">{rates}</svg></div>'
    )


def _books_table(rows: Sequence[BookBar], label: str) -> Markup:
    headings = ("Book", "Result", units.noun().capitalize(), "Win rate", "Break-even", "Note")
    body = [
        (
            r.name,
            Figure(r.net, "rupees"),
            Figure(r.trades, units.noun()),
            formatting.out_of_a_hundred_beside(r.win, r.need) if r.win is not None else "-",
            formatting.out_of_a_hundred_beside(r.need, r.win) if r.need is not None else "-",
            r.note or "",
        )
        for r in rows
    ]
    return Markup('<div class="visually-hidden">{}</div>').format(
        text_table(body, headings, caption=label)
    )


def books_chart(
    rows: Sequence[BookBar],
    scale: tuple[Decimal, Decimal],
    *,
    label: str,
    axis: bool = False,
) -> Markup:
    """The books as rows on one rupee scale and one rate scale, and the same figures as a plain
    text table that is hidden from the eye and carries no link."""
    lo, hi = scale
    x = rate_scale(float(lo), float(hi), 0, BOOKS_W)  # a linear map, here from rupees to pixels
    zero = x(0.0)
    body = "".join(_books_row(r, x, zero) for r in rows)
    drawn = Markup(f'<ol class="books-chart__rows" aria-label="{escape(label)}">{body}</ol>')
    return drawn + (_books_axis(lo, hi, x) if axis else Markup("")) + _books_table(rows, label)
