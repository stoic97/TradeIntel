"""The minute before you bought: did the market already move his way, and did it after (TICKET-899).

Reads what the bar-figure job stored for each trade (``bar_trade_figure.prior_minute``: the
market's sign in the minute before entry and after it, or the reason there is none) and never a
bar. The page counts those readings with 891's own ``tally``, so its figures and its shuffle band
are the module's, worked out when the page is built so that the report filter and the band stay
together: a filter that keeps fewer trades gets the band for those trades.

* **Before:** the last full minute before the entry minute, read close to close, both bars on the
  entry's day (spec 4.7.5, v1.0.5). Not the minute's own move.
* **After:** the 30 minutes from the close of the entry minute (ruled: +30 minutes, and the
  sentence names them).
* **Flat minutes** count in the total and agree with neither side (ruled: they stay in the total).
* **Whole record, all underlyings.** Counts, not points, so one NIFTY and one crude trade are two
  trades. No split by book (not ruled in).
* **Thirty measured trades, or no figure** (``mx.CLOCK_MINIMUM_TRADES``, as ruled).
* **A figure inside its band still shows**, with the band and the chance line (as ruled). The
  page names no cause: it counts what the market did.
* Every trade not measured is counted with its reason, never dropped.

Rates are said out of 100, rounded half up, with the exact counts under them (as ruled).
"""

from __future__ import annotations

from collections import Counter
from decimal import ROUND_CEILING, ROUND_FLOOR, ROUND_HALF_UP, Decimal

from services.production.api import after_clicked as AC
from services.production.api import formatting
from services.production.api.figures import Figure
from services.production.ctr.adapters import units
from services.production.mirror import metrics as mx
from services.production.mirror import prior_minute as pm

KEY = "before"
HORIZON = 30
MINIMUM = mx.CLOCK_MINIMUM_TRADES
NOT_WORKED_OUT = AC.NOT_WORKED_OUT
COVERAGE = frozenset({pm.Reason.NO_SERIES, pm.Reason.NOT_COVERED})
"""The reasons that say the price series isn't there for these trades: the "no price series for
your dates" state when they are all that is left."""

WORDS = {
    pm.Reason.NO_SERIES: "no price series for this market",
    pm.Reason.NOT_COVERED: "these days aren't covered",
    pm.Reason.NO_DIRECTION: pm.Reason.NO_DIRECTION.value,
    pm.Reason.NO_PRIOR_BAR: pm.Reason.NO_PRIOR_BAR.value,
    pm.Reason.NO_BAR_TWO_BEFORE: pm.Reason.NO_BAR_TWO_BEFORE.value,
    pm.Reason.NO_ENTRY_BAR: "no bar at entry",
    pm.Reason.NO_HORIZON_BAR: f"no bar {HORIZON} minutes on",
}
"""A reason as the page says it (D9-signed words); the module's own words where the draft has
none."""


def _read(trip_id: str, row: dict | None):
    """A stored reading as 891 counts it, or why there is none: ("month", text), "unworked"."""
    prior = row.get("prior") if row else None
    if prior is None:
        return "unworked"
    if prior.get("m"):
        return ("month", prior["m"])
    return pm.read_of_stored(trip_id, prior)


def minute_before(trip_id: str, row: dict | None) -> dict | None:
    """One trade's minute before, for its Journal card: the stored move in points,
    whatever its sign, and ``your_way`` (+1 the trade's way, -1 against it, 0 level), read from the
    same stored reading this page counts. None, and no line, when there is no reading, a month
    reason, no single direction, no sign for the minute before, or no stored points."""
    got = _read(trip_id, row)
    if not isinstance(got, pm.TripRead) or got.left_out is not None:
        return None
    if got.direction not in (1, -1) or not pm.is_sign(got.before) or got.points is None:
        return None
    # is_sign(got.before) held above, so its TypeGuard has narrowed got.before to int here
    return {"points": abs(got.points), "your_way": got.before * got.direction}


def _of_100(agreed: int, measured: int, how=ROUND_HALF_UP) -> int:
    return int((Decimal(agreed) * 100 / Decimal(measured)).quantize(Decimal(1), rounding=how))


def _figure(count: pm.Count) -> dict:
    """One count as the page says it: the rate out of 100, the exact counts, the band out of 100."""
    if not count.measured:
        return {
            "agreed": 0,
            "measured": 0,
            "rate": None,
            "low": None,
            "high": None,
            "enough": False,
            "count": count,
        }
    low = high = None
    if count.band is not None:  # whole numbers of 100, widened outward so the figure never sits
        low = _of_100(count.band[0], count.measured, ROUND_FLOOR)  # outside a band it is inside
        high = _of_100(count.band[1], count.measured, ROUND_CEILING)
    return {
        "agreed": count.agreed,
        "measured": count.measured,
        "rate": _of_100(count.agreed, count.measured),
        "low": low,
        "high": high,
        "enough": count.measured >= MINIMUM,
        "count": count,
    }


def _reasons(counter: Counter) -> list[tuple[str, int]]:
    return sorted(counter.items(), key=lambda kv: (-kv[1], kv[0]))


def view(ctx: dict) -> dict:
    """The fact's figures for the trades in ``ctx`` (the report filter's)."""
    if "_before_view" in ctx:
        return ctx["_before_view"]
    stored = (ctx.get("bars") or {}).get("trades", {})
    month: Counter = Counter()
    reads, unworked = [], 0
    for t in ctx["trips"]:
        got = _read(t.trip_id, stored.get(t.trip_id))
        if got == "unworked":
            unworked += 1
        elif isinstance(got, tuple):
            month[got[1]] += 1
        else:
            reads.append(got)
    tallied = pm.tally(reads)
    before, after = _figure(tallied.before), _figure(tallied.after[HORIZON])
    shared: Counter = Counter()
    for u in tallied.unmeasured:
        shared[WORDS[u.reason]] += 1
    shared.update(month)
    if unworked:
        shared[NOT_WORKED_OUT] += unworked
    own_before = Counter(WORDS[u.reason] for u in tallied.unmeasured_before)
    own_after = Counter(WORDS[u.reason] for u in tallied.unmeasured_after[HORIZON])
    not_before = _reasons(shared + own_before)
    not_after = _reasons(shared + own_after)
    covered_out = sum(1 for u in tallied.unmeasured if u.reason in COVERAGE)
    seen = len(ctx["trips"])
    out = {
        "trades": seen,
        "before": before,
        "after": after,
        "not_before": sum(n for _, n in not_before),
        "reasons_before": not_before,
        "not_after": sum(n for _, n in not_after),
        "reasons_after": not_after,
        "minimum": MINIMUM,
        "no_prices": bool(seen) and covered_out == seen,
        "unworked": unworked == seen and bool(seen),
        "measured_ids": sorted(
            {
                r.trip_id
                for r in reads
                if r.left_out is None and (pm.is_sign(r.before) or pm.is_sign(r.after.get(HORIZON)))
            }
        ),
    }
    ctx["_before_view"] = out
    return out


def state(v: dict) -> str:
    """ "", "not-enough", "unworked" or "no-prices": the last is its own, not "not in your file",
    which would claim a series is in his file. "unworked" is every trade's figures not worked out
    yet, which is not the same as too few trades."""
    if v["no_prices"]:
        return "no-prices"
    if v["unworked"]:
        return "unworked"
    if not v["before"]["enough"]:
        return "not-enough"
    return ""


def too_few(v: dict) -> str:
    """The box's line: the too-few counts, or for a fact wholly unworked its own sentence."""
    if v["unworked"]:
        return "Its figures aren't worked out yet."
    return (
        f"{formatting.count(v['before']['measured'])} {units.noun()} measured; "
        f"this needs {formatting.count(v['minimum'])}."
    )


def figure(v: dict) -> Figure:
    """What the fact leads with, as its card and wedge say it: how many of 100 moved his way the
    minute before."""
    rate = v["before"]["rate"]
    if rate is None:
        return Figure("—", units.noun())
    return Figure(f"{rate} of 100 {units.noun()}", units.noun())
