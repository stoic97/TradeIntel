"""The "Where the money went" page, as its template draws it (TICKET-995).

The figures are decided in ``charges.waterfall``; this words and draws them. The chart is
server-drawn SVG through the chart toolkit (992): its ticks, its axis and its rupee labels, so
it rounds a rupee the way every other chart does. Each bar is a link to the trades behind it.

Decided here:

* **The jolt line** ("Over the N trades whose charges we have: your average winner made ₹A after
  charges, and the average trade paid ₹C in charges.") shows only
  with 30 or more trades in the waterfall (``mx.CLOCK_MINIMUM_TRADES``, the report's own
  minimum). Both figures are over the same trades, the waterfall's: its charges over its
  trades, and ``mx.break_even``'s average winner over those trades. A trade with no charge
  of its own is in neither, though Before and After charges count it.
* **Every printed rupee is rounded once, from one place** (``ends``, ``printed``): After
  charges is cut as every rupee figure is, the charges in all is cut once as Scope's card and
  Home print it (``home_numbers.charges_of``), Before charges is their sum, and the charge
  lines are the charges shared out (``formatting.printed_parts``), so Before charges and every
  line come to After charges, to the rupee, and both pages print the same two figures. The
  list, the chart's titles and the "Charges in all" line beside the cost drag all read them.
* **Nothing says what he would have made** without charges. The bars show what happened, in
  order: before charges, each charge, after charges.
"""

from __future__ import annotations

from decimal import Decimal

from markupsafe import Markup, escape

from services.production.api import charts, formatting, home_numbers
from services.production.api import scope_map as S
from services.production.charges import waterfall as W
from services.production.mirror import metrics as mx

KEY = "charges"
JOLT_MINIMUM = mx.CLOCK_MINIMUM_TRADES
"""Trades a waterfall needs before "each trade pays" is said: a rate's own minimum."""

CHART_W, CHART_H, LEFT, RIGHT, TOP, BOTTOM = 358, 220, 6, 58, 10, 210


def step_href(key: str) -> str:
    return S.see_all_href(KEY, charge=key)


def ends(wf: W.Waterfall) -> tuple[Decimal, Decimal, Decimal]:
    """Before charges, the charges in all and After charges as printed: After cut once, the
    charges cut once as Scope's card and Home print them, and Before charges their sum."""
    after = Decimal(formatting.whole(wf.after))
    charges = home_numbers.charges_of(wf)
    return after + charges, charges, after


def printed(wf: W.Waterfall) -> list[Decimal]:
    """Each step as printed, stepping the result down: the steps share out the charges in all
    as printed, so the printed lines add up from Before to After charges."""
    return formatting.printed_parts([-s.amount for s in wf.steps], total=-ends(wf)[1])


def chart(wf: W.Waterfall) -> Markup:
    """Before charges, each charge stepping down, after charges: one bar each. A bar's title
    names its step as the list prints it (``printed``)."""
    bars: list[tuple[str, Decimal, Decimal, str, str]] = []  # name, from, to, kind, href
    bars.append(("Before charges", Decimal(0), wf.before, "total", S.see_all_href(KEY)))
    level = wf.before
    shown: list[Decimal | None] = [None]
    for s, stepped in zip(wf.steps, printed(wf), strict=True):
        bars.append((s.name, level, level - s.amount, "step", step_href(s.key)))
        shown.append(stepped)
        level -= s.amount
    shown.append(None)
    first, _, last = ends(wf)
    bars.append(("After charges", Decimal(0), wf.after, "total", S.see_all_href(KEY)))
    lo = min([Decimal(0)] + [min(a, b) for _, a, b, _, _ in bars])
    hi = max([Decimal(0)] + [max(a, b) for _, a, b, _, _ in bars])
    lo, hi, tick = charts.ticks(lo, hi)
    span = (hi - lo) or tick

    def y(v: Decimal) -> float:
        return TOP + float((hi - v) / span) * (BOTTOM - TOP)

    behind, in_front = charts.axis(
        lo, hi, tick, y, left=LEFT, right=RIGHT, width=CHART_W, last=wf.after
    )
    step = (CHART_W - LEFT - RIGHT) / len(bars)
    out = [
        (
            f'<svg class="wf-chart" viewBox="0 0 {CHART_W} {CHART_H}" role="img" '
            f'aria-label="Where the money went: before charges, each charge, after charges">'
        ),
        behind,
    ]
    for i, (name, a, b, kind, href) in enumerate(bars):
        top, bottom = sorted((y(a), y(b)))
        x = LEFT + step * i + step * 0.15
        amount = (first if i == 0 else last) if kind == "total" else shown[i]
        tone = formatting.tone(amount) if kind == "total" else "loss"
        title = f"{name}: {formatting.rupees(amount)}"
        out.append(
            f'<a href="{escape(href)}" class="wf-bar wf-bar--{kind} wf-bar--{tone}">'
            f"<title>{escape(title)}</title>"
            f'<rect x="{x:.1f}" y="{top:.1f}" width="{step * 0.7:.1f}" '
            f'height="{max(1.2, bottom - top):.1f}"/></a>'
        )
    out.append(in_front + Markup("</svg>"))
    return Markup("".join(out))


HUNDRED = Decimal(100)


def cost_drag(wf: W.Waterfall) -> Decimal | None:
    """Cost drag: the waterfall's charges for every ₹100 of its result before charges, on the
    result's size (a loss before charges drags by its size too). None when nothing was
    charged on a result of zero, or there is no waterfall (definitions_v1.md 15)."""
    if not wf.included or not wf.before:
        return None
    return wf.charges / abs(wf.before) * HUNDRED


def view(wf: W.Waterfall, ctx: dict) -> dict:
    """Everything the page draws; the template computes nothing."""
    if not wf.included:
        return {"waterfall": wf, "rows": [], "jolt": None, "left_out": wf.left_out}
    jolt = None
    if len(wf.included) >= JOLT_MINIMUM:
        # Both figures over the waterfall's own trades: the line compares them.
        priced = set(wf.included)
        winner = mx.break_even([t for t in ctx["trips"] if t.trip_id in priced]).average_winner
        jolt = {"winner": winner, "per_trade": wf.per_trade, "trades": len(priced)}
    stepped = printed(wf)
    before, charges, after = ends(wf)
    return {
        "waterfall": wf,
        "before": before,
        "after": after,
        "rows": [
            {
                "name": s.name,
                "amount": s.amount,
                "stepped": shown,
                "href": step_href(s.key),
                "trades": len(s.trip_ids),
            }
            for s, shown in zip(wf.steps, stepped, strict=True)
        ],
        "svg": chart(wf),  # the page's own; "chart" is the card's, from CHARTS
        "jolt": jolt,
        "left_out": wf.left_out,
        "included": len(wf.included),
        "all_href": S.see_all_href(KEY),
        "drag": cost_drag(wf),
        "charged": wf.charges,
        "total": charges,  # Before less After, as printed
    }
