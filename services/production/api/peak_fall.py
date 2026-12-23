"""His max drawdown (peak to trough), on "Where the money came from": the running net as a line with
the fall shaded, three facts, and the way to the trades in it.

The figure is ``metrics.fall_from_peak`` (definitions_v1.md section 13, signed by the founder on
18 Dec 2026). The words are D9-signed on the ticket. Nothing here names a cause or calls the fall
good or bad: it says how deep, when, how many days below, and whether he is back.
"""

from __future__ import annotations

from decimal import Decimal

from markupsafe import Markup

from services.production.api import charts, formatting
from services.production.api import scope_map as S
from services.production.api.figures import Figure
from services.production.mirror import metrics as mx

FILTER = "deepest"
"""The trade list's choice for the trades in the fall (``trade_list``'s ``fall`` filter)."""

FACT = "money"
"""The fact the fall sits on: the list of its trades leads back there."""

LIST_HEADING = "The trades closed in your max drawdown"
LIST_CRUMB = "Your max drawdown"
"""The list of the fall's trades, named for what it is: its heading, and its place in the path."""

WIDTH, HEIGHT, PAD = 320.0, 96.0, 4.0


def _x(i: int, n: int) -> float:
    return PAD + (WIDTH - 2 * PAD) * (i / (n - 1) if n > 1 else 0.5)


def _geometry(fall: mx.PeakFall) -> dict | None:
    """The line, the zero line and the shaded stretch, in the chart's own units."""
    values = [v for _day, v in fall.points]
    if len(values) < 2:
        return None
    low, high = min(Decimal(0), *values), max(Decimal(0), *values)
    span = (high - low) or Decimal(1)

    def y(v: Decimal) -> float:
        return PAD + float((high - v) / span) * (HEIGHT - 2 * PAD)

    n = len(values)
    line = " ".join(f"{_x(i, n):.1f},{y(v):.1f}" for i, v in enumerate(values))
    band = None
    if fall.trip_ids:
        start = _x(fall.first - 1, n) if fall.first >= 1 else PAD
        band = {"x": round(start, 1), "width": round(_x(fall.last, n) - start, 1)}
    return {
        "width": WIDTH,
        "height": HEIGHT,
        "line": line,
        "zero": round(y(Decimal(0)), 1),
        "band": band,
    }


def printed(fall: mx.PeakFall) -> Decimal:
    """The fall as Home's "Biggest drop" card prints the same drop: its peak and its bottom each cut
    as every rupee figure is, the fall their difference (``formatting.printed_parts``). Cut alone,
    a fall with paise can print a rupee away from Home's, and one fall has one amount."""
    peak = fall.points[fall.first - 1][1] if fall.first >= 1 else Decimal(0)
    return -formatting.printed_parts([-fall.amount], start=peak)[0]


def view(trips: list[mx.Trip]) -> dict:
    """What the money page draws for the fall: the figure, its words, the chart and the table."""
    fall = mx.fall_from_peak(trips)
    if not fall.trip_ids:
        return {"none": True, "chart": _geometry(fall)}
    href = S.see_all_href("risk", fall=FILTER)
    to_day = fall.to_day or ""  # a fall always has its bottom's day
    from_said = formatting.day(fall.from_day) if fall.from_day else "the start of your file"
    back_said = formatting.day(fall.back_day) if fall.back_day else "Not yet"
    return {
        "none": False,
        "fall": fall,
        "amount": printed(fall),
        "from_day": fall.from_day,
        "to_day": fall.to_day,
        "back_day": fall.back_day,
        "href": href,
        "chart": _geometry(fall),
        "table": charts.text_table(
            [
                (
                    Markup('<a class="link" href="{}">{}</a>').format(href, from_said),
                    formatting.day(to_day),
                    Figure(-printed(fall), "rupees"),  # a fall, printed as Home prints it
                    Figure(fall.days_below, "trading days"),
                    back_said,
                )
            ],
            ("From", "To", "Fall", "Trading days below", "Back at the peak"),
            caption="Your max drawdown, as numbers",
        ),
    }


def list_head(fall: mx.PeakFall) -> dict:
    """What the list of the fall's trades is headed with: its name, the tab's title with the fall's
    dates, and the money page's own line for the fall (the amount, from, to)."""
    from_said = formatting.day(fall.from_day) if fall.from_day else "the start of your file"
    return {
        "heading": LIST_HEADING,
        "crumb": LIST_CRUMB,
        "title": f"{LIST_HEADING}, from {from_said} to {formatting.day(fall.to_day or '')}",
        "amount": printed(fall),
        "from_day": fall.from_day,
        "to_day": fall.to_day,
    }
