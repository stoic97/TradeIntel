"""Every trading day by its result, one bar per rupee band, on the worst-days page.

A day is the worst-days page's own (``metrics.daily_series``): the IST date a trade was opened,
and the net after charges of every trade opened that day. Nothing here counts a new figure: it
sorts those days into bands and counts them.

**The bands.** Their width is one round step (1, 2 or 5 times a power of ten, never under a
rupee) from his own range: the span from his lowest day to his highest, zero included, over
about ``BANDS_ABOUT``. Edges sit on whole steps out from zero, so zero is always an edge, loss
bands run left of it and gain bands right. A day on an edge counts in the band nearer zero. A
flat day (a net of exactly zero, as a scratch trade is) has a ₹0 bar of its own between the two
sides, drawn only when there is one.

**Colour.** A day's result is rupees, so a loss band's bar is the loss colour and a gain band's
the gain colour; the counts are ink, like every count. No curve, no line, no average is drawn.

**Opening.** Each bar, each count in the table under it and each green, red or flat count is a
link to a list of those days on the same page, shown when it is the page's target (CSS
``:target``, so it works with JavaScript off); each listed day opens its day page and its trades.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import ROUND_CEILING, Decimal

from markupsafe import Markup, escape

from services.production.api import charts, formatting
from services.production.api.figures import Figure
from services.production.mirror import metrics as mx

MIN_DAYS = 5
"""The page's own minimum: the worst-days page names five worst days from five trading days on
(``scope_map.title_of``). Under it the chart is not drawn and one line says so."""

BANDS_ABOUT = 8
"""About how many bands his range is cut into: enough to show a shape, few enough for a phone."""

STEPS = (1, 2, 5, 10)

W, H = 358, 168
TOP = 16  # room above the tallest bar for its count
AXIS = 20  # room under the bars for the edges' labels
GAP = 3  # between two bars
THIN_PAST = 6
"""With more bands than this, the axis names every second edge out from zero, and the last."""

LOSS, GAIN, FLAT = "loss", "gain", "plain"


@dataclass(frozen=True)
class Band:
    """One bar: its edges in rupees (``lo`` < ``hi``; both zero for the flat bar), its sign and
    the days in it, in date order."""

    lo: Decimal
    hi: Decimal
    sign: str
    days: tuple[mx.DayNet, ...]


@dataclass(frozen=True)
class DaysByBand:
    days: int
    green: int
    red: int
    flat: int
    step: Decimal
    bands: tuple[Band, ...]  # left to right

    @property
    def enough(self) -> bool:
        return self.days >= MIN_DAYS


def band_step(nets: Sequence[Decimal]) -> Decimal:
    """The band width: the first round step at or over his span over BANDS_ABOUT."""
    span = max(Decimal(0), *nets) - min(Decimal(0), *nets)
    raw = span / BANDS_ABOUT
    if raw <= 1:
        return Decimal(1)
    mag = Decimal(10) ** raw.adjusted()
    return next(m * mag for m in STEPS if m * mag >= raw)


def _out_from_zero(net: Decimal, step: Decimal) -> int:
    """Which band out from zero a non-zero day falls in: 1 is the one touching zero."""
    return int((abs(net) / step).to_integral_value(rounding=ROUND_CEILING))


def by_band(series: Sequence[mx.DayNet]) -> DaysByBand:
    """His days sorted into bands, left to right, with the green, red and flat days counted."""
    nets = [d.net for d in series]
    step = band_step(nets) if nets else Decimal(1)
    losses = [d for d in series if d.net < 0]
    gains = [d for d in series if d.net > 0]
    flats = [d for d in series if d.net == 0]
    far_loss = max((_out_from_zero(d.net, step) for d in losses), default=0)
    far_gain = max((_out_from_zero(d.net, step) for d in gains), default=0)
    bands = [
        Band(
            -k * step,
            -(k - 1) * step,
            LOSS,
            tuple(d for d in losses if _out_from_zero(d.net, step) == k),
        )
        for k in range(far_loss, 0, -1)
    ]
    if flats:
        bands.append(Band(Decimal(0), Decimal(0), FLAT, tuple(flats)))
    bands += [
        Band(
            (k - 1) * step,
            k * step,
            GAIN,
            tuple(d for d in gains if _out_from_zero(d.net, step) == k),
        )
        for k in range(1, far_gain + 1)
    ]
    return DaysByBand(len(series), len(gains), len(losses), len(flats), step, tuple(bands))


def label(band: Band) -> str:
    """A band as the table and its list name it: "−₹500 to ₹0", "₹0", "₹0 to +₹500"."""
    if band.sign == FLAT:
        return formatting.rupees(0)
    return f"{formatting.rupees(band.lo)} to {formatting.rupees(band.hi)}"


def written(band: Band) -> Markup:
    """The band's name as the page writes it: each edge one unbreakable figure, so no line
    parts a minus or a plus from its rupee sign. Ink, not toned: an edge is not a result."""
    edges = [band.lo] if band.sign == FLAT else [band.lo, band.hi]
    return Markup(" to ").join(
        Markup('<span class="num num--plain">{}</span>').format(formatting.rupees(e)) for e in edges
    )


def _id(i: int) -> str:
    return f"days-band-{i + 1}"


def _days_word(n: int) -> str:
    return f"{formatting.count(n)} {'day' if n == 1 else 'days'}"


def _anchor(x: float) -> str:
    return "start" if x <= 0 else "end" if x >= W else "middle"


def _edges(got: DaysByBand, slot: float) -> list[tuple[float, str, str]]:
    """The axis: (x, words, anchor) for each edge it names, left to right. Each loss band names
    its outer edge at its left, each gain band its outer edge at its right, and ₹0 sits between
    the sides (under the flat bar when there is one). With many bands, every second edge out
    from zero is named, and the outermost on each side always."""
    thin = len(got.bands) > THIN_PAST
    far_loss = sum(1 for b in got.bands if b.sign == LOSS)
    far_gain = sum(1 for b in got.bands if b.sign == GAIN)
    out: list[tuple[float, str, str]] = []
    for i, b in enumerate(got.bands):
        if b.sign == FLAT:
            out.append(((i + 0.5) * slot, charts.short(Decimal(0)), "middle"))
            continue
        x, edge, far = (
            (i * slot, b.lo, far_loss) if b.sign == LOSS else ((i + 1) * slot, b.hi, far_gain)
        )
        k = int(abs(edge) / got.step)
        if not thin or k % 2 == 0 or k == far:
            out.append((x, charts.short(edge), _anchor(x)))
    if got.flat == 0:
        x = far_loss * slot
        out.append((x, charts.short(Decimal(0)), _anchor(x)))
    return sorted(out)


def chart(got: DaysByBand) -> Markup:
    """One bar per band, its count printed on it, each bar a link to its days."""
    slot = W / len(got.bands)
    base = H - AXIS
    most = max(len(b.days) for b in got.bands)
    parts = [f'<line class="dbb-base" x1="0" x2="{W}" y1="{base}" y2="{base}"/>']
    for i, b in enumerate(got.bands):
        n = len(b.days)
        if not n:
            continue
        tall = max(2.0, (base - TOP) * n / most)
        x = i * slot
        said = f"{label(b)}: {_days_word(n)}"
        parts.append(
            f'<a class="dbb-bar-link" href="#{_id(i)}" aria-label="{escape(said)}">'
            f'<rect class="dbb-hit" x="{x:.1f}" y="0" width="{slot:.1f}" height="{base}"/>'
            f'<rect class="dbb-bar dbb-bar--{b.sign}" x="{x + GAP / 2:.1f}" '
            f'y="{base - tall:.1f}" width="{slot - GAP:.1f}" height="{tall:.1f}"/>'
            f'<text class="dbb-count" x="{x + slot / 2:.1f}" y="{base - tall - 4:.1f}" '
            f'text-anchor="middle">{formatting.count(n)}</text></a>'
        )
    for x, words, anchor in _edges(got, slot):
        parts.append(
            f'<text class="dbb-axis" x="{x:.1f}" y="{H - 5}" text-anchor="{anchor}">'
            f"{escape(words)}</text>"
        )
    return Markup(
        f'<svg class="dbb-chart" viewBox="0 0 {W} {H}" width="100%" role="group" '
        'aria-label="Your days by result">' + "".join(parts) + "</svg>"
    )


def table(got: DaysByBand) -> Markup:
    """The chart's figures as text, under it: each band and its days, the count a link to them."""
    rows = [
        (written(b), Figure(len(b.days), "days", opens=f"#{_id(i)}" if b.days else None))
        for i, b in enumerate(got.bands)
    ]
    return charts.text_table(rows, ("Band", "Days"), caption="Your days by result", p="dbb")


def _listed(days: Sequence[mx.DayNet]) -> list[dict]:
    return [{"iso": d.trading_day, "net": d.net} for d in days]


def view(series: Sequence[mx.DayNet], opens: str | None = None) -> dict:
    """What the worst-days page's section draws; the template makes each count a Figure.
    ``opens`` is where every trade behind the page is listed: under the minimum, the line's
    count of his days opens it (the worst days' list, which then holds every day)."""
    got = by_band(series)
    if not got.enough:
        return {"enough": False, "have": got.days, "need": MIN_DAYS, "have_opens": opens}
    sides = []
    for side, sign, n in (
        ("days-red", LOSS, got.red),
        ("days-flat", FLAT, got.flat),
        ("days-green", GAIN, got.green),
    ):
        bands = [
            {"id": _id(i), "label": written(b), "days": _listed(b.days)}
            for i, b in enumerate(got.bands)
            if b.sign == sign and b.days
        ]
        if n:
            sides.append({"id": side, "bands": bands})
    return {
        "enough": True,
        "green": got.green,
        "red": got.red,
        "flat": got.flat,
        "opens": {
            "green": "#days-green" if got.green else None,
            "red": "#days-red" if got.red else None,
            "flat": "#days-flat" if got.flat else None,
        },
        "chart": chart(got),
        "table": table(got),
        "sides": sides,
    }
