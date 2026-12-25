"""All his trading days by result, for the worst-days page: one bar per rupee band.

A day's net is the worst-days page's own (``metrics.same_day_series``, the same-day trades the
worst and best days are picked from); nothing here counts a new figure. Decided here:

* **Green, red and flat** go by the rupee a day prints: a day under one rupee either way prints
  as ₹0 and is flat, as its figure is plain (``formatting.tone``).
* **The bands** are round steps set from his own range, the step the charts toolkit picks for an
  axis over his worst and best day (``charts.ticks``): 1, 2, 2.5 or 5 times a power of ten.
  Loss bands run left of zero, gain bands right of it, and every band between his worst and best
  day is kept, with no day in it or not, so the shape is never squeezed.
* **An edge** belongs to the band nearer zero: a loss band runs from its low edge up to, not
  including, its high edge; a gain band from above its low edge up to and including its high
  edge.
* **Under five days** (the worst-days page's own threshold, ``scope_map.title_of``) there is no
  chart, and the page says so in one line.
* **A day opens the trades its figure counts**: its day page, or, on a day he also opened a
  position he held past it, that day's same-day trades alone.

The words a trader reads are D9-signed on the ticket that built this.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import ROUND_CEILING, Decimal

from markupsafe import Markup, escape

from services.production.api import charts, formatting, trade_list
from services.production.api.figures import Figure
from services.production.mirror.metrics import DayNet

MINIMUM_DAYS = 5
"""The worst-days page's own threshold: under five counted days it names "trading days"."""

W, H = 358, 168
"""The drawing's box; it scales to its card, so a phone never scrolls it."""


@dataclass(frozen=True)
class Band:
    low: Decimal
    high: Decimal
    side: str  # "loss" or "gain"
    days: tuple[DayNet, ...]

    @property
    def words(self) -> str:
        """The band's two edges as the chart's axis writes rupees: "−₹5k to ₹0"."""
        return f"{charts.short(self.low)} to {charts.short(self.high)}"

    @property
    def label(self) -> Markup:
        """The same, each edge one unit its sign is never parted from (a line may break between
        the two edges, never inside one)."""
        edge = Markup('<span class="num num--plain">{}</span>')
        return Markup("{} to {}").format(
            edge.format(charts.short(self.low)), edge.format(charts.short(self.high))
        )


@dataclass(frozen=True)
class View:
    green: int
    red: int
    flat: int
    step: Decimal
    bands: tuple[Band, ...]
    enough: bool
    held_days: frozenset[str] = frozenset()  # days he opened a position he held past the day

    @property
    def drawn(self) -> Markup:
        return chart(self)

    @property
    def as_text(self) -> Markup:
        return table(self)

    def anchor(self, i: int) -> str:
        return anchor(i)

    def opens(self, day: str) -> str:
        """The trades a day's figure counts, and no other."""
        if day in self.held_days:
            return trade_list.range_href(day, day, same_day="yes")
        return f"/mirror/day/{day}"


def _flat(net: Decimal) -> bool:
    return formatting.tone(net) == "plain"


def _how_many(extent: Decimal, step: Decimal) -> int:
    return int((extent / step).to_integral_value(rounding=ROUND_CEILING)) if extent > 0 else 0


def view(days: Sequence[DayNet], held_days: frozenset[str] = frozenset()) -> View:
    """His days counted green, red and flat, and the non-flat ones put in round rupee bands.
    ``held_days`` are the days he opened a position he held past the day."""
    moved = [d for d in days if not _flat(d.net)]
    flat = len(days) - len(moved)
    green = sum(1 for d in moved if d.net > 0)
    red = len(moved) - green
    if len(days) < MINIMUM_DAYS or not moved:
        return View(green, red, flat, Decimal(0), (), False)
    lo = min(Decimal(0), *(d.net for d in moved))
    hi = max(Decimal(0), *(d.net for d in moved))
    _lo, _hi, step = charts.ticks(lo, hi)
    bands: list[Band] = []
    for k in range(_how_many(-lo, step), 0, -1):
        low, high = -k * step, -(k - 1) * step
        bands.append(
            Band(low, high, "loss", tuple(d for d in moved if d.net < 0 and low <= d.net < high))
        )
    for k in range(1, _how_many(hi, step) + 1):
        low, high = (k - 1) * step, k * step
        bands.append(
            Band(low, high, "gain", tuple(d for d in moved if d.net > 0 and low < d.net <= high))
        )
    return View(green, red, flat, step, tuple(bands), True, held_days)


def anchor(i: int) -> str:
    """Where a band's list of days sits on the page, counted from one."""
    return f"days-band-{i}"


def chart(v: View) -> Markup:
    """One bar per band, as tall as its count, the count printed on it; each bar opens its band's
    days. Rupee colour only: a loss band red, a gain band green. The zero line sits between the
    last loss band and the first gain band."""
    top, foot = 18.0, 18.0
    plot = H - top - foot
    most = max((len(b.days) for b in v.bands), default=0) or 1
    slot = W / max(len(v.bands), 1)
    out = []
    for i, b in enumerate(v.bands, 1):
        x = (i - 1) * slot
        n = len(b.days)
        size = plot * n / most
        y = top + plot - size
        said = f"{b.words}: {formatting.count(n)} {'day' if n == 1 else 'days'}"
        bar = (
            f'<rect x="{x + slot * 0.12:.1f}" y="{y:.1f}" width="{slot * 0.76:.1f}" '
            f'height="{max(size, 0.6):.1f}" class="dbr-bar dbr-bar--{b.side}"/>'
            if n
            else ""
        )
        out.append(
            f'<a href="#{anchor(i)}" aria-label="{escape(said)}: see those days">{bar}'
            f'<text x="{x + slot / 2:.1f}" y="{y - 4:.1f}" class="dbr-count">'
            f"{escape(formatting.count(n))}</text></a>"
        )
        out.append(
            f'<text x="{x + slot / 2:.1f}" y="{H - 4}" class="ch-axis ch-axis--x">'
            f"{escape(charts.short(b.low if b.side == 'loss' else b.high))}</text>"
        )
    zero = sum(1 for b in v.bands if b.side == "loss") * slot
    out.append(
        f'<line x1="{zero:.1f}" x2="{zero:.1f}" y1="{top - 6}" y2="{top + plot}" class="ch-zero"/>'
    )
    out.append(f'<line x1="0" x2="{W}" y1="{top + plot}" y2="{top + plot}" class="dbr-base"/>')
    return Markup(
        f'<svg class="dbr-chart" viewBox="0 0 {W} {H}" width="100%" role="img" '
        'aria-label="Your days by result">' + "".join(out) + "</svg>"
    )


def table(v: View) -> Markup:
    """The same bands as text, each band a link to its days: the way in with JavaScript off."""
    rows = [
        (
            Markup('<a class="link" href="#{}">{}</a>').format(anchor(i), b.label),
            Figure(len(b.days), "days"),
        )
        for i, b in enumerate(v.bands, 1)
    ]
    return charts.text_table(rows, ("Result band", "Days"), caption="Your days by result")
