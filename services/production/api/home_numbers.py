"""Home's Know your numbers: General and Performance, nine tiles each, and the charges strip.

Each tile is a link to the trades it counts or the page that counts it. A rupee figure that
opens a list of trades is that list's total (``scope_map.printed_sum``), so the two agree to the
rupee; Net P&L is the one exception. Gross P&L, Charges and Net P&L add up exactly: Net is his
whole-period result cut once (``mx.period_result``), the figure Home's KPI, Scope's dial and After
charges print; Charges are the charges stored with his trades (the waterfall's, cut once as a
rupee figure is), and Gross is Net + Charges over the same trades.

Batting average, average win and loss, win/loss ratio and longest losing run count same-day
trades only, as Home's KPIs and Your numbers do (the held-past-the-day ruling); the card says so
when it sets something apart.

The sparklines are his own months, the last 18 at most: Net P&L and Charges cumulative, Batting
average and Per trade over a rolling 3 months. Under 3 months, none is drawn.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from dataclasses import replace as dc_replace
from decimal import ROUND_HALF_UP, Decimal
from statistics import median

from markupsafe import Markup

from services.production.api import charges_view, formatting
from services.production.api import how_you_got_here as how
from services.production.api import scope_map as SM
from services.production.ctr.adapters import units
from services.production.mirror import metrics as mx

TENTH = Decimal("0.1")
HUNDREDTH = Decimal("0.01")
SPARK_MONTHS = 18
SPARK_MINIMUM = 3
"""Months a sparkline needs before it is drawn."""

CORE = (
    "Total trades",
    "Net P&L",
    "Gross P&L",
    "Charges",
    "Batting average",
    "Win/loss ratio",
    "Average win",
    "Average loss",
)
"""The 8 tiles a phone shows before "Show all numbers"."""


@dataclass(frozen=True)
class Fig:
    """A tile's figure and how it is written (rupees | count | rate | ratio | times | hold |
    run), through the house filters in the template; the tile is the link."""

    value: object
    how: str
    beside: object = None
    unit: str = ""
    noun: str = ""


def trades_href(**filters) -> str:
    return SM.see_all_href("risk", **filters)


def ratio(winner: Decimal | None, loser: Decimal | None) -> Decimal | None:
    """Average win over average loss, to one decimal."""
    if not winner or not loser:
        return None
    return (winner / loser).quantize(TENTH, ROUND_HALF_UP)


def _tile(label, fig, href, *, sub=None, info=None, strong=None, wide=False) -> dict:
    if fig is not None and fig.value is None:
        fig = None
    return {
        "label": label,
        "fig": fig,
        "href": href,
        "sub": sub,
        "info": info,
        "strong": strong,
        "wide": wide,
        "core": label in CORE,
        "spark": None,
    }


def _trade_note(t) -> str:
    return f"{t.symbol} · {formatting.day(t.trading_day)}"


def _drop(trips, nets) -> dict | None:
    """His biggest drop, on each trade as printed, as Home's chart prints it: the step from the
    high it fell from, and the day it reached its low."""
    printed = [dc_replace(t, net=nets[t.trip_id]) for t in trips]
    drop = mx.running_result(printed).drop
    if not drop.value:
        return None
    return {
        "value": -formatting.printed_parts([-drop.value], start=drop.from_value)[0],
        "from": drop.from_value,
        "day": how._day_closed(printed, drop.to_day),
    }


def charges_of(wf) -> Decimal:
    """The charges stored with his trades as the charges page prints them (``charges_view.ends``:
    Before and After charges each rounded once, the charges their difference), so every page that
    prints Before charges and the charges prints the same two."""
    return charges_view.ends(wf)[1] if wf.included else Decimal(0)


def strip(wf, gross: Decimal, charges: Decimal, net: Decimal) -> dict | None:
    """Charges vs trading P&L: "₹X in charges", and what that is when it holds: N of every 100
    rupees he lost, or more than half his gross P&L. The bar (Gross + Charges = Net) is drawn
    when both are losses, so the two lengths add up to the loss."""
    if not wf.included or not charges:
        return None
    share, words = None, None
    if net < 0 and charges < -net:
        share = int((charges * 100 / -net).quantize(Decimal(1), ROUND_HALF_UP))
    elif gross > 0 and charges * 2 > gross:
        words = "more than half your gross P&L"
    return {
        "charges": charges,
        "gross": gross,
        "net": net,
        "share": share,
        "words": words,
        "gw": (-gross / (-gross + charges) * 100).quantize(TENTH) if gross < 0 else None,
        "href": SM.fact_href("charges", lens=False),
    }


def money_line(trips, wf) -> dict | None:
    """Home's one line on the charges, for a record Know your numbers is left off: the strip
    from the same result and charges the tiles cut, so it says what it would say beside them."""
    if not trips:
        return None
    net = Decimal(formatting.whole(mx.period_result(t.net for t in trips)))
    charges = charges_of(wf)
    return strip(wf, net + charges, charges, net)


def numbers(trips, nets, wf, gross_only: bool, timed=None) -> dict:
    """The two columns and the strip; the template computes nothing.

    Net P&L, Gross P&L, Charges and the strip read every closed trade (``everything``); the
    other tiles read ``timed``, the trades with times, where a record has day-level lines too."""
    everything = trips
    trips = everything if timed is None else timed
    # His whole-period result cut once, Home's Net P&L KPI: Gross is it plus the charges cut once.
    net = Decimal(formatting.whole(mx.period_result(t.net for t in everything)))
    charged = bool(wf.included)
    charges = charges_of(wf)
    gross = net + charges
    same = mx.same_day_trips(trips) or trips
    only = {"same_day": "yes"} if len(same) < len(trips) else {}
    be = mx.break_even(same)
    enough = mx.rate_has_enough(same)
    strike = mx.strike_rate(same).rate_percent if enough else None
    even = be.percent
    best = max(trips, key=lambda t: (nets[t.trip_id], t.trip_id))
    worst = min(trips, key=lambda t: (nets[t.trip_id], t.trip_id))
    lots = [t for t in trips if mx.in_lots(t)]
    volume = (
        (sum(t.lots for t in lots), "lots")
        if lots
        else (sum((t.units or 0) for t in trips), "units")
    )
    won = sum((t.net for t in trips if t.is_win), Decimal(0))
    lost = -sum((t.net for t in trips if t.is_loss), Decimal(0))
    pf = (won / lost).quantize(HUNDREDTH, ROUND_HALF_UP) if lost else None
    # The median, as every median hold is worked (mx.holding_time): whole seconds, cut.
    median_hold = int(median(t.holding_seconds for t in trips)) if trips else None
    run = mx.longest_losing_run(same)
    drop = _drop(trips, nets)
    uncharged = len(everything) - len(wf.included) if charged else 0
    days = len({t.trading_day for t in trips})
    general = [
        _tile("Total trades", Fig(len(trips), "count"), trades_href()),
        _tile("Volume", Fig(volume[0], "count", unit=volume[1], noun=volume[1]), trades_href()),
        _tile("Trading days", Fig(days, "count", noun="trading days"), "/numbers"),
        # The charges page's "Before charges" is this gross over every trade, but that page
        # opens from the Charges tile; this tile opens nothing.
        _tile("Gross P&L", Fig(gross, "rupees"), None),
        _tile(
            "Charges",
            Fig(-charges, "rupees") if charged else None,
            SM.fact_href("charges", lens=False) if charged else None,
            sub=f"none on {formatting.count(uncharged)} {units.noun(uncharged)}"
            if uncharged
            else None,
            info=None if charged else "Before charges: your file has no charges column",
        ),
        _tile(
            "Net P&L",
            Fig(net, "rupees"),
            trades_href(),
            info="Before charges: your file has no charges column" if gross_only else None,
            strong=formatting.tone(net),
        ),
        _tile(
            "Best trade",
            Fig(nets[best.trip_id], "rupees"),
            f"/mirror/day/{best.trading_day}",
            sub=_trade_note(best),
        ),
        _tile(
            "Worst trade",
            Fig(nets[worst.trip_id], "rupees"),
            f"/mirror/day/{worst.trading_day}",
            sub=_trade_note(worst),
        ),
        _tile(
            "Biggest drop",
            Fig(-drop["value"], "rupees") if drop else None,
            f"/mirror/day/{drop['day']}" if drop and drop["day"] else None,
            sub=f"from {formatting.rupees(drop['from'])}" if drop else None,
            wide=True,
        ),
    ]
    performance = [
        _tile(
            "Batting average",
            Fig(strike, "rate", beside=even) if strike is not None else None,
            trades_href(result="winners", **only),
        ),
        _tile(
            "Needed to break even",
            Fig(even, "rate", beside=strike) if even is not None else None,
            SM.fact_href("math", lens=False),
        ),
        _tile(
            "Win/loss ratio",
            Fig(ratio(be.average_winner, be.average_loser), "ratio"),
            SM.fact_href("math", lens=False),
            sub="average win ÷ average loss",
        ),
        _tile(
            "Average win", Fig(be.average_winner, "rupees"), trades_href(result="winners", **only)
        ),
        _tile(
            "Average loss",
            Fig(-be.average_loser if be.average_loser else None, "rupees"),
            trades_href(result="losers", **only),
        ),
        _tile(
            "Profit factor",
            Fig(pf, "times"),
            SM.fact_href("money", lens=False),
            sub="money won ÷ money lost",
        ),
        _tile(
            "In/out average",
            Fig(median_hold, "hold"),
            SM.fact_href("held", lens=False),
            sub="entry to exit, median",
        ),
        _tile(
            # Worked from the exact result of the trades it reads (the timed ones, on a mixed
            # record), so the filter rounds it once.
            "Per trade",
            Fig(mx.period_result(t.net for t in trips) / len(trips), "rupees"),
            trades_href(),
        ),
        _tile(
            "Longest losing run",
            Fig(run.length or None, "run"),
            SM.fact_href("run", lens=False),
            wide=True,
        ),
    ]
    return {
        "general": general,
        "performance": performance,
        "net": net,
        "gross": gross,
        "charges": charges,
        "strip": strip(wf, gross, charges, net),
        "same_day_basis": bool(only),
    }


# ---------- the sparklines ----------


def monthly_points(trips, nets, wf, entries) -> dict[str, list[Decimal]]:
    """His months in order, the last SPARK_MONTHS: Net P&L and Charges cumulative over the whole
    record, Batting average and Per trade over a rolling 3 months (a rate only over enough
    decided trades; a month without one is left out)."""
    by_month: dict[str, list] = defaultdict(list)
    for t in sorted(trips, key=lambda t: (t.exit_ts, t.trip_id)):
        by_month[t.exit_ts.strftime("%Y-%m")].append(t)
    months = sorted(by_month)
    month_of = {t.trip_id: t.exit_ts.strftime("%Y-%m") for t in trips}
    kept = set(wf.included)
    fees: dict[str, Decimal] = defaultdict(Decimal)
    for e in entries:
        if e.trip_id in kept and e.trip_id in month_of:
            fees[month_of[e.trip_id]] += e.total
    running, paid = Decimal(0), Decimal(0)
    net_pts: list[Decimal] = []
    fee_pts: list[Decimal] = []
    rate_pts: list[Decimal] = []
    per_pts: list[Decimal] = []
    for i, month in enumerate(months):
        running += SM.printed_sum(by_month[month], nets)
        paid += fees.get(month, Decimal(0))
        net_pts.append(running)
        fee_pts.append(-paid)
        window = [t for mo in months[max(0, i - 2) : i + 1] for t in by_month[mo]]
        same = mx.same_day_trips(window)
        if mx.rate_has_enough(same):
            rate_pts.append(Decimal(str(mx.strike_rate(same).rate_percent)))
        per_pts.append(SM.printed_sum(window, nets) / len(window))
    keep = slice(-SPARK_MONTHS, None)
    out = {
        "Net P&L": net_pts[keep],
        "Batting average": rate_pts[keep],
        "Per trade": per_pts[keep],
    }
    if kept:
        out["Charges"] = fee_pts[keep]
    return out


def mini_spark(points: list[Decimal], tone: str | None = None, w: float = 60, h: float = 18):
    """A smooth line through the months, with a dot on the last; None under SPARK_MINIMUM."""
    if len(points) < SPARK_MINIMUM:
        return None
    lo, hi = min(points), max(points)
    span = (hi - lo) or Decimal(1)
    step = w / (len(points) - 1)
    xy = [
        (i * step * (w - 4) / w + 1, 2 + float((hi - v) / span) * (h - 4))
        for i, v in enumerate(points)
    ]
    d = f"M{xy[0][0]:.1f} {xy[0][1]:.1f}"
    for (x0, y0), (x1, y1) in zip(xy, xy[1:], strict=False):
        mid = (x0 + x1) / 2
        d += f" C{mid:.1f} {y0:.1f} {mid:.1f} {y1:.1f} {x1:.1f} {y1:.1f}"
    tone = tone or formatting.tone(points[-1])
    ex, ey = xy[-1]
    return Markup(
        f'<svg class="hs-mspark hs-mspark--{tone}" viewBox="0 0 {w:g} {h:g}" width="{w:g}" '
        f'height="{h:g}" aria-hidden="true"><path d="{d}"/>'
        f'<circle cx="{ex:.1f}" cy="{ey:.1f}" r="1.8"/></svg>'
    )


TONES = {"Batting average": "plain", "Charges": "loss"}


def context(trips, nets, wf, entries, gross_only: bool, timed=None) -> dict:
    """Know your numbers, with each tile's sparkline where it has 3 months or more. Net P&L and
    Charges draw every closed trade's months; Batting average and Per trade the timed trades'."""
    nums = numbers(trips, nets, wf, gross_only, timed)
    points = monthly_points(trips, nets, wf, entries)
    if timed is not None and len(timed) < len(trips):
        per_trade = monthly_points(timed, nets, wf, entries)
        points |= {k: per_trade[k] for k in ("Batting average", "Per trade")}
    for tile in nums["general"] + nums["performance"]:
        if tile["label"] in points:
            tile["spark"] = mini_spark(points[tile["label"]], TONES.get(tile["label"]))
    return {"nums": nums}
