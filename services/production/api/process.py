"""Your process: one sheet of counted rows, the way an evaluation desk reads a trader.

Risk, Sizing, Under drawdown, Day control and Consistency. **Every line is a count of what he
did, opening the trades behind it**: no grade, no advice, no would-have money, no adjective.

**The rows are a registry.** ``ROWS`` is a list of row builders, each taking a ``Reading`` (his
trades, and the capital he told us if he did) and returning a ``Row`` of ``Line``s. The page
draws whatever the list holds, in its order, and the trade list opens any line's trades through
one quiet filter (``line``) by asking the same builders (``members``). A later row (Execution,
Market) is one more builder appended here; neither the page nor the trade list changes.

Decided here, and each threshold is his own:

* **Worst trades:** the worst tenth of his losing trades, at least 3. Against them, the fewest
  of his best wins whose sum reaches their loss.
* **Average winner** is ``mx.break_even``'s. **Days** are the day he closed, as the calendar
  counts them. **Usual size** is his median lots (the lower middle, so it is a size he traded;
  ``mx.usual_lots``, which the Journal reads too);
  **biggest** is his top tenth by lots, from the smallest size among them up.
* **Lots** are counted on option trades, as ``mx.average_lots`` counts them; every other trade
  is left out of the Sizing row and counted.
* **Same-day trades only** (``mx.same_day_trips``, applied once, in ``Reading``): every line
  counts them and opens them. Positions held past the day have their own line (``held_line``).
* **The biggest drop** is ``mx.running_result``'s over every closed trade, held positions
  included, so one drop has one pair of dates on every page. By the day he closed, inside from
  its high's day to its low's day; the trades counted inside and outside it are same-day.
* **His usual losing day** is the median result of his losing days, a trading day's running
  result read in order of exit time: ``mx.losing_days`` and ``mx.usual_of_or_none``, which the
  Journal reads too, with its minimum (``mx.USUAL_LOSING_DAY_MINIMUM``); under it the row gives
  the count and "too few for this line".
* **A rate needs 30 trades** in its group (``mx.CLOCK_MINIMUM_TRADES``); a thinner group shows
  its count and "too few for a rate".
* **What moved:** each line's figure beside the earlier reading's, only when both meet the line's
  minimum. No arrow, no colour, no "better" or "worse".

**Execution** reads the bar figures stored off the web app (``bar_trade_figure``: how
far each trade's underlying went his way while he held, and what he took, in points), never bars.
Only holds of 45 minutes or more: on 1-minute bars the best price reached is biased for short
holds (TD-004). Per underlying, because points never add across markets. Kept is Σ took ÷ Σ way
over the trades the market moved his way, written as what happened, never as money left over.
"""

from __future__ import annotations

import dataclasses
import statistics
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from decimal import Decimal
from math import ceil

from markupsafe import Markup, escape

from services.production.api import formatting
from services.production.api import scope_map as S
from services.production.api.figures import Figure
from services.production.ctr.adapters import units
from services.production.mirror import metrics as mx

RATE_AT = mx.CLOCK_MINIMUM_TRADES
MEASURED_HOLD = 45 * 60  # seconds; shorter holds are too short to measure on minute bars (TD-004)
WORST_AT_LEAST = 3
BEST_DAYS = 3

LABELS: dict[str, str] = {
    "worst": "Your worst trades",
    "best-wins": "Your best wins, as many as reach them",
    "losses": "Your losing trades",
    "small-losses": "Losses smaller than your average winner",
    "best-days": "Your best days",
    "usual": "At your usual size",
    "biggest": "At your biggest sizes",
    "left-out": "Not in option lots",
    "drop": "Inside your biggest drop",
    "rest": "Outside your biggest drop",
    "dipped": "Days down more than your usual losing day",
    "fell": "Days that finished lower than that",
    "months": "Months that made money",
    "held": "Held past the day",
}
"""What the trade list's filter says a line's trades are. A later row adds its own keys here."""


@dataclass(frozen=True)
class Bars:
    """One trade's stored bar figures, in underlying points in its direction, or why it has none."""

    underlying: str | None
    way: Decimal | None
    took: Decimal | None
    reason: str | None = None
    against: Decimal | None = None
    """How far it went against him while he held (MAE), in points; None where not stored."""


@dataclass(frozen=True)
class Reading:
    """One record as the rows read it. Built from every closed trade; ``trips`` then holds the
    same-day trades, which every trading figure reads, and ``every`` all of them."""

    trips: list
    capital: Decimal | None = None
    figures: dict[str, Bars] | None = None  # by trip id; None when none are stored for this file
    ranges: dict[tuple[str, str], Decimal] | None = (
        None  # (underlying, day) -> the day's range, points
    )
    every: list = field(init=False)

    def __post_init__(self) -> None:
        every = list(self.trips)
        object.__setattr__(self, "every", every)
        object.__setattr__(self, "trips", mx.same_day_trips(every))


@dataclass(frozen=True)
class Measure:
    """The one figure a line is compared on, earlier against today."""

    value: Decimal | int
    noun: str
    how: str
    signed: bool = False


@dataclass(frozen=True)
class Line:
    key: str
    parts: tuple  # words and written figures, in order
    sets: dict[str, frozenset[str]] = field(default_factory=dict)  # what each figure opens
    measure: Measure | None = None
    meets: bool = True  # this reading meets the line's minimum
    was: Markup | None = None

    @property
    def text(self) -> Markup:
        out = Markup("").join(escape(p) for p in self.parts)
        return out + Markup(" ") + self.was if self.was else out


@dataclass(frozen=True)
class Row:
    key: str
    name: str
    lines: tuple[Line, ...]
    empty: str | None = None  # why the row has nothing to show
    notes: tuple[str, ...] = ()


def href(key: str) -> str:
    """Every trade behind a line's figure, on the trade list."""
    return S.see_all_href("risk", line=key)


def _write(value, noun: str, how: str, opens: str | None = None, *, signed: bool = False) -> Markup:
    figure = Figure(value, noun, opens=href(opens) if opens else None)
    write = formatting._FIGURE_FILTERS[how]
    written = write(figure, signed=signed) if how == "rupees" else write(figure)
    return Markup('<span class="num">{}</span>').format(written)


def _count(n: int, noun: str, opens: str | None = None) -> Markup:
    return _write(n, noun, "count", opens if n else None)


def _rupees(value: Decimal, opens: str | None = None, *, signed: bool = False) -> Markup:
    return _write(value, "rupees", "rupees", opens, signed=signed)


def _rate(part: int, whole: int, opens: str | None = None) -> Markup:
    return _write(Decimal(part) * 100 / Decimal(whole), "percent", "out_of_a_hundred", opens)


def _amount(value: Decimal, noun: str) -> Markup:
    """A count when whole, else to one decimal (lots and trades a day are averages)."""
    if value == value.to_integral_value():
        return _write(int(value), noun, "count")
    return _write(value, noun, "lots")


def _ids(trips) -> frozenset[str]:
    return frozenset(t.trip_id for t in trips)


def _s(n, one: str, many: str) -> str:
    if (one, many) == ("trade", "trades"):  # a count of the record's lines says its unit
        return units.noun(n)
    return one if n == 1 else many


def _closed(t) -> str:
    return t.exit_ts.date().isoformat()


def _made_money(group, key: str) -> tuple:
    """ "you made money N of 100", or the group's count and "too few for a rate"."""
    if len(group) >= RATE_AT:
        return ("you made money ", _rate(sum(t.is_win for t in group), len(group), key))
    return (
        _count(len(group), units.noun(), key),
        f" {_s(len(group), 'trade', 'trades')}: too few for a rate",
    )


# ---------- Held past the day ----------


def held_line(reading: Reading) -> Line | None:
    """The positions no trading figure counts, said once and opening them; None with none."""
    held = mx.held_past_day(reading.every)
    if not held.count:
        return None
    return Line(
        "held",
        (
            _count(held.count, "positions", "held"),
            f" {formatting.held_not_counted(held.count)}",
        ),
        {"held": _ids(held.trips)},
    )


# ---------- Risk ----------


def _worst(trips) -> Line:
    losses = sorted((t for t in trips if t.is_loss), key=lambda t: (t.net, t.trip_id))
    if len(losses) < WORST_AT_LEAST:
        return Line(
            "worst",
            (
                _count(len(losses), f"losing {units.noun()}", "losses" if losses else None),
                f" losing {_s(len(losses), 'trade', 'trades')}: too few for this line.",
            ),
            {"losses": _ids(losses)},
            meets=False,
        )
    n = max(WORST_AT_LEAST, ceil(len(losses) / 10))
    worst = losses[:n]
    lost = -sum((t.net for t in worst), Decimal(0))
    wins = sorted((t for t in trips if t.is_win), key=lambda t: (-t.net, t.trip_id))
    reached, m = Decimal(0), 0
    for t in wins:
        if reached >= lost:
            break
        reached += t.net
        m += 1
    parts = [
        "Your ",
        _count(n, units.noun(), "worst"),
        f" worst {units.noun()} lost ",
        _rupees(lost, "worst"),
    ]
    sets = {"worst": _ids(worst)}
    if reached >= lost:
        parts += [
            ", as much as your best ",
            _count(m, "wins", "best-wins"),
            f" {_s(m, 'win', 'wins')} made.",
        ]
        sets["best-wins"] = _ids(wins[:m])
    else:
        parts.append(", more than all your wins made.")
    return Line("worst", tuple(parts), sets, Measure(lost, "rupees", "rupees"))


def _small_losses(trips) -> Line:
    losses = [t for t in trips if t.is_loss]
    winner = mx.break_even(trips).average_winner
    if winner is None:
        return Line("small-losses", ("No winners to set your losses against.",), meets=False)
    if len(losses) < RATE_AT:
        return Line(
            "small-losses",
            (
                _count(len(losses), "losses", "losses"),
                f" {_s(len(losses), 'loss', 'losses')} against your average winner: too few for a "
                "rate.",
            ),
            {"losses": _ids(losses)},
            meets=False,
        )
    smaller = [t for t in losses if -t.net < winner]
    rate = Decimal(len(smaller)) * 100 / len(losses)
    return Line(
        "small-losses",
        (
            _rate(len(smaller), len(losses), "small-losses"),
            " losses were smaller than your average winner.",
        ),
        {"small-losses": _ids(smaller)},
        Measure(rate, "percent", "out_of_a_hundred"),
    )


def _best_days(trips) -> Line:
    by_day: dict[str, Decimal] = defaultdict(Decimal)
    for t in trips:
        by_day[_closed(t)] += t.net
    if len(by_day) < BEST_DAYS:
        return Line(
            "best-days",
            (
                _count(len(by_day), "days"),
                f" {_s(len(by_day), 'day', 'days')} with a trade closed: too few for this line.",
            ),
            meets=False,
        )
    best = sorted(by_day, key=lambda d: (-by_day[d], d))[:BEST_DAYS]
    made = sum((by_day[d] for d in best), Decimal(0))
    total = sum((t.net for t in trips), Decimal(0))
    sets = {"best-days": _ids(t for t in trips if _closed(t) in best)}
    parts = [
        "Your ",
        _count(BEST_DAYS, "days", "best-days"),
        " best days made ",
        _rupees(made, "best-days", signed=made < 0),
    ]
    if total > 0:
        parts += [
            ", ",
            _write(made * 100 / total, "percent", "out_of_a_hundred"),
            " of your total.",
        ]
    else:
        parts += ["; your record overall ", _rupees(total, signed=True), "."]
    return Line("best-days", tuple(parts), sets, Measure(made, "rupees", "rupees", signed=made < 0))


def risk(reading: Reading) -> Row:
    trips = reading.trips
    return Row("risk", "Risk", (_worst(trips), _small_losses(trips), _best_days(trips)))


# ---------- Sizing ----------


def _lots(n) -> str:
    return _s(n, "lot", "lots")


def _usual(n) -> Markup:
    """His usual size, written as every page writes it (``formatting.usual_size``)."""
    return _write(n, "lots", "usual_size")


def sizing(reading: Reading) -> Row:
    # An option whose lot is not known is sized in units: in neither group.
    opts = [t for t in reading.trips if mx.in_lots(t)]
    others = [t for t in reading.trips if not t.is_option]
    if not opts:
        return Row("sizing", "Sizing", (), empty="No trades in lots.")
    usual = mx.usual_lots(opts)
    top = sorted((t.lots for t in opts), reverse=True)[ceil(len(opts) / 10) - 1]
    at_usual = [t for t in opts if t.lots == usual]
    sets = {"usual": _ids(at_usual)}
    parts: list = []
    if top > usual:
        biggest = [t for t in opts if t.lots >= top]
        sets["biggest"] = _ids(biggest)
        parts += [
            "At your biggest sizes, ",
            _count(top, "lots"),
            f" {_lots(top)} or more, ",
            *_made_money(biggest, "biggest"),
            "; at your usual size, ",
        ]
    else:
        parts.append("At your usual size, ")
    parts += [_usual(usual), f" {_lots(usual)}, ", *_made_money(at_usual, "usual"), "."]
    measure = (
        Measure(
            Decimal(sum(t.is_win for t in at_usual)) * 100 / len(at_usual),
            "percent",
            "out_of_a_hundred",
        )
        if len(at_usual) >= RATE_AT
        else None
    )
    lines = [Line("sizes", tuple(parts), sets, measure, meets=measure is not None)]

    if len(opts) >= RATE_AT:
        rest = [t.lots for t in opts if t.lots != usual]
        share = [
            "",
            _rate(len(at_usual), len(opts), "usual"),
            f" {units.noun()} at your usual ",
            _usual(usual),
            f" {_lots(usual)}",
        ]
        if not rest:
            share.append("; every other trade too.")
        elif min(rest) == max(rest):
            share += ["; the rest at ", _count(min(rest), "lots"), f" {_lots(min(rest))}."]
        else:
            share += [
                "; the rest from ",
                _count(min(rest), "lots"),
                " to ",
                _count(max(rest), "lots"),
                " lots.",
            ]
        lines.append(
            Line(
                "usual-share",
                tuple(share),
                {"usual": _ids(at_usual)},
                Measure(Decimal(len(at_usual)) * 100 / len(opts), "percent", "out_of_a_hundred"),
            )
        )
    else:
        lines.append(
            Line(
                "usual-share",
                (
                    _count(len(opts), units.noun()),
                    f" {_s(len(opts), 'trade', 'trades')} in lots: too few for a rate.",
                ),
                meets=False,
            )
        )
    if others:
        kinds = " or ".join(
            sorted(
                {
                    "futures" if t.lines and t.lines[0].segment == "FUT" else "shares"
                    for t in others
                },
                reverse=True,
            )
        )
        lines.append(
            Line(
                "left-out",
                (
                    _count(len(others), units.noun(), "left-out"),
                    (
                        f" {_s(len(others), 'trade', 'trades')} in {kinds} "
                        f"{_s(len(others), 'is', 'are')} left out of this row."
                    ),
                ),
                {"left-out": _ids(others)},
            )
        )
    if "size" in S.FACTS:
        lines.append(
            Line(
                "size-after",
                (
                    Markup('<a class="link" href="{}">Your size after a loss</a>').format(
                        S.fact_href("size")
                    ),
                ),
            )
        )
    return Row("sizing", "Sizing", tuple(lines))


# ---------- Under drawdown ----------


def _group(trips, key: str) -> tuple:
    days = len({_closed(t) for t in trips})
    per_day = Decimal(len(trips)) / days
    lots = mx.average_lots(trips).mean
    out = [_amount(per_day, "trades a day"), f" {_s(per_day, 'trade', 'trades')} a day, "]
    if lots is None:
        out.append("no trades in lots, ")
    else:
        out += [
            _amount(Decimal(lots), "lots on average"),
            f" {_s(lots, 'lot', 'lots')} on average, ",
        ]
    return (*out, *_made_money(trips, key))


SAME_DAY_COUNTS = "These are trades you closed the day you opened them."
"""Said under the drop when some positions were held: the report's own sentence, so the counts
here are not read against a total that holds them."""


def _counted(group, key: str) -> tuple:
    return (*_group(group, key), ".") if group else ("no trades.",)


def under_drawdown(reading: Reading) -> Row:
    trips = reading.trips
    drop = mx.running_result(reading.every).drop
    notes: tuple[str, ...] = (SAME_DAY_COUNTS,) if len(trips) < len(reading.every) else ()
    notes += () if reading.capital else ("No capital told.",)
    if not drop.value or drop.to_day is None:
        return Row(
            "drawdown",
            "Under drawdown",
            (),
            empty="No drop: your result never fell from a high.",
            notes=notes,
        )
    start = drop.from_day or min(_closed(t) for t in reading.every)
    inside = [t for t in trips if start <= _closed(t) <= drop.to_day]
    # The complement by the same test, not by list membership: comparing whole trades one by one
    # took most of Home's time on a record of a few thousand trades.
    rest = [t for t in trips if not start <= _closed(t) <= drop.to_day]
    parts = [
        "In your biggest drop, ",
        formatting.day(start),
        " to ",
        formatting.day(drop.to_day),
        ": ",
        *_counted(inside, "drop"),
        " The rest of your record: ",
        *_counted(rest, "rest"),
    ]
    per_day = (
        Measure(Decimal(len(inside)) / len({_closed(t) for t in inside}), "trades a day", "lots")
        if inside
        else None
    )
    sets = {"drop": _ids(inside), "rest": _ids(rest)}
    lines = [Line("drop", tuple(parts), sets, per_day, meets=per_day is not None)]
    if reading.capital:
        lines.append(
            Line(
                "capital",
                (
                    "Your biggest drop was ",
                    _write(
                        drop.value * 100 / reading.capital,
                        "percent",
                        "out_of_a_hundred",
                        "drop" if inside else None,
                    ),
                    " of the capital you told us.",
                ),
                {"drop": _ids(inside)},
                Measure(drop.value * 100 / reading.capital, "percent", "out_of_a_hundred"),
            )
        )
    return Row("drawdown", "Under drawdown", tuple(lines), notes=notes)


# ---------- Day control ----------


def _left_out(n: int) -> Line:
    """The count of day-level lines a line read in order of exit time leaves out, in the words
    the ID strip and the held page use (``mx.untimed_words``)."""
    return Line("day-control-untimed", (_count(n, "contract-days"), f" {mx.untimed_words(n)}"))


def day_control(reading: Reading) -> Row:
    """His usual losing day, over every losing day, and the days he was down more than that at
    some point, read in order of exit time. That order needs times: a day with any trade the
    file gave no times is left out of the two counts, and the row says how many such lines it
    left out. On a record with no times at all the usual stands alone, and the days down more
    than it are their label, which the page gives the field's state (``scope_map``)."""
    by_day: dict[str, list] = defaultdict(list)
    for t in sorted(reading.trips, key=lambda t: (t.exit_ts, t.trip_id)):
        by_day[t.trading_day].append(t)
    untimed = {d for d, day_trips in by_day.items() if mx.untimed(day_trips)}
    left_out = mx.untimed(reading.trips)
    by_day = {d: day_trips for d, day_trips in by_day.items() if d not in untimed}
    low, final = {}, {}
    for day, day_trips in by_day.items():
        running, lowest = Decimal(0), Decimal(0)
        for t in day_trips:
            running += t.net
            lowest = min(lowest, running)
        low[day], final[day] = lowest, running
    losing = mx.losing_days(reading.trips)  # the Journal's losing days (definitions section 10)
    if not losing:
        return Row("day-control", "Day control", (), empty="No losing days.")
    usual = mx.usual_of_or_none(losing)  # the Journal's minimum of losing days, with it
    timed = bool(mx.timed_trips(reading.trips))
    if usual is None:
        n = len(losing)
        too_few = Line(
            "day-control" if timed else "usual-losing-day",
            (_count(n, "days"), f" losing {_s(n, 'day', 'days')}: too few for this line."),
            meets=False,
        )
        return Row("day-control", "Day control", (too_few,))
    measure = Measure(usual, "rupees", "rupees", signed=True)
    if not timed:
        # No trade's order within a day is known: the usual, from each day's total, stands; the
        # days down more than it keep their label, and the page says the field in place of a count.
        said = ("Your usual losing day: ", _rupees(usual, signed=True), ".")
        lines = (
            Line("usual-losing-day", said, measure=measure),
            Line("day-control", (LABELS["dipped"],)),
        )
        return Row("day-control", "Day control", lines)
    dipped = [d for d in by_day if low[d] < usual]
    fell = [d for d in dipped if final[d] < usual]
    sets = {
        "dipped": _ids(t for d in dipped for t in by_day[d]),
        "fell": _ids(t for d in fell for t in by_day[d]),
    }
    parts = (
        "Your usual losing day: ",
        _rupees(usual, signed=True),
        ". On ",
        _count(len(dipped), "days", "dipped"),
        (f" {_s(len(dipped), 'day', 'days')} you were down more than that at some point; on "),
        _count(len(fell), "days", "fell"),
        " of them you finished lower than that.",
    )
    lines = [Line("day-control", parts, sets, measure)]
    if left_out:
        lines.append(_left_out(left_out))
    return Row("day-control", "Day control", tuple(lines))


# ---------- Consistency ----------


def consistency(reading: Reading) -> Row:
    months = mx.months_made_money(reading.trips)
    lines = [
        Line(
            "months",
            (
                "Made money in ",
                _count(months.made, "months", "months"),
                " of ",
                _count(months.of, "months"),
                f" {_s(months.of, 'month', 'months')}.",
            ),
            {"months": months.trip_ids},
            Measure(months.made, "months", "count"),
        ),
        Line(
            "halves",
            (
                Markup('<a class="link" href="{}">What your tradebook has been hiding</a>').format(
                    S.fact_href("hidden")
                ),
                ": each book's first half against its second.",
            ),
        ),
    ]
    return Row("consistency", "Consistency", tuple(lines))


# ---------- Execution ----------


def _median(values: list[Decimal]) -> Decimal:
    return Decimal(str(statistics.median(values))) if values else Decimal(0)


def _points(value: Decimal) -> Markup:
    return _amount(
        value.normalize() if value == value.to_integral_value() else value.quantize(Decimal("0.1")),
        "points",
    )


UNDERLYING_POINTS = "in the underlying's points, not your option's price."


def _points_opening(value: Decimal, key: str) -> Markup:
    """A median in points, as ``_points`` writes it, opening the trades behind it."""
    shown = (
        value.normalize() if value == value.to_integral_value() else value.quantize(Decimal("0.1"))
    )
    if shown == shown.to_integral_value():
        return _write(int(shown), "points", "count", key)
    return _write(shown, "points", "lots", key)


def _excursion(name: str, group: list) -> Line | None:
    """The median MAE and MFE of his winners beside his losers' (MAE and MFE named on the ticket
    that added them). Only trades with both stored. Each side needs the rate minimum on its own:
    a side under it gives its count and "too few", never a median; a side with none is left out."""
    both = [(t, b) for t, b in group if b.against is not None and b.way is not None]
    won = [(t, b) for t, b in both if t.net > 0]
    lost = [(t, b) for t, b in both if t.net < 0]
    if not won and not lost:
        return None
    sides = (("winners", won), ("losers", lost))
    sets: dict[str, frozenset[str]] = {}
    medians: list = []
    few: list = []
    for side, trades in sides:
        if not trades:
            continue
        key = f"excursion-{side}-{name}"
        sets[key] = _ids(t for t, _b in trades)
        if len(trades) < RATE_AT:
            n = len(trades)
            few.append(
                (side, (_count(n, units.noun(), key), f" {_s(n, 'trade', 'trades')}, too few"))
            )
            continue
        named = not medians  # the first median shown names MAE and MFE and says "a median"
        medians += ["; your losers went "] if medians else [f"your {side} went a median "]
        medians += [
            _points_opening(_median([b.against for _t, b in trades]), key),
            " points against you (MAE) and " if named else " points against you and ",
            _points_opening(_median([b.way for _t, b in trades]), key),
            " points your way (MFE)" if named else " points your way",
        ]
    parts: list = [f"In {name}, while open, "]
    if medians:
        parts += [*medians, f", {UNDERLYING_POINTS}"]
        for side, count in few:
            parts += [f" Your {side}: ", *count, "."]
    else:
        for i, (side, count) in enumerate(few):
            parts += ["; " if i else "", f"your {side}: ", *count]
        parts.append(".")
    return Line(f"excursion-{name}", tuple(parts), sets, meets=not few)


def _coverage(reading: Reading) -> tuple[str, ...]:
    """How many of his trades have market figures, said only when some don't."""
    figures = reading.figures or {}
    total = len(reading.trips)
    have = sum(
        1
        for t in reading.trips
        if t.trip_id in figures
        and figures[t.trip_id].reason is None
        and figures[t.trip_id].way is not None
    )
    if total == 0 or have == total:
        return ()
    return (coverage_words(have, total),)


def coverage_words(have: int, total: int) -> str:
    """The coverage note's words (D9): one trade's own form, else "each of the others"."""
    if total == 1:
        if have:
            return f"1 of 1 {units.noun(1)} has market figures from minute bars."
        return (
            f"0 of 1 {units.noun(1)} has market figures from minute bars; "
            "it shows why on its day's chart."
        )
    return (
        f"{have} of {total} {units.noun(total)} have market figures from minute bars; "
        "each of the others shows why on its day's chart."
    )


def execution(reading: Reading) -> Row:
    """Kept points and gave-back trades, per underlying, from the stored bar figures."""
    figures = reading.figures
    if figures is None:
        return Row("execution", "Execution", (), empty="No market figures for this file yet.")
    measured = [
        (t, figures[t.trip_id])
        for t in reading.trips
        if t.trip_id in figures
        and figures[t.trip_id].reason is None
        and figures[t.trip_id].way is not None
        and figures[t.trip_id].took is not None
    ]
    short = [t for t, _b in measured if t.holding_seconds < MEASURED_HOLD]
    held = [(t, b) for t, b in measured if t.holding_seconds >= MEASURED_HOLD]
    by_underlying: dict[str, list] = defaultdict(list)
    for t, b in held:
        by_underlying[b.underlying or ""].append((t, b))
    lines: list[Line] = []
    for name in sorted(by_underlying, key=lambda u: (-len(by_underlying[u]), u)):
        group = by_underlying[name]
        moved = [(t, b) for t, b in group if b.way > 0]
        kept_key, back_key = f"kept-{name}", f"gave-back-{name}"
        ids = _ids(t for t, _b in moved)
        trades = _s(len(moved), "trade", "trades")
        if len(moved) < RATE_AT:
            too_few = (
                f" {trades} held 45 minutes or more where the market moved your way: too few "
                "for a rate."
            )
            lines.append(
                Line(
                    kept_key,
                    (f"In {name}: ", _count(len(moved), units.noun(), kept_key), too_few),
                    {kept_key: ids},
                    meets=False,
                )
            )
        else:
            way = sum((b.way for _t, b in moved), Decimal(0))
            took = sum((b.took for _t, b in moved), Decimal(0))
            if took < 0:
                gave = f"In {name} you gave back more than it moved your way while you held, over "
                lines.append(
                    Line(
                        kept_key,
                        (
                            gave,
                            _count(len(moved), units.noun(), kept_key),
                            f" {trades}, {UNDERLYING_POINTS}",
                        ),
                        {kept_key: ids},
                        meets=False,
                    )
                )
            else:
                rate = took * 100 / way
                kept = f" points the market moved your way while you held, {UNDERLYING_POINTS}"
                lines.append(
                    Line(
                        kept_key,
                        (
                            f"In {name} you kept ",
                            _write(rate, "percent", "out_of_a_hundred", kept_key),
                            kept,
                        ),
                        {kept_key: ids},
                        Measure(rate, "percent", "out_of_a_hundred"),
                    )
                )
        # "Your usual" is the middle of his moves, so it needs as many trades behind it as the kept
        # line needs for a rate (D9, 30 Nov). Shown or hidden by how many trades it rests on, never
        # by what it counted: at or above the minimum it shows whatever the count, 0 included.
        if len(group) < RATE_AT:
            continue
        usual = _median([b.way for _t, b in group])
        back = [t for t, b in group if b.way > usual and t.net < 0]
        went = f" {_s(len(back), 'trade', 'trades')} went more than your usual "
        lines.append(
            Line(
                back_key,
                (
                    f"In {name}, ",
                    _count(len(back), units.noun(), back_key),
                    went,
                    _points(usual),
                    f" points your way and closed at a loss, {UNDERLYING_POINTS}",
                ),
                {back_key: _ids(back)},
                Measure(len(back), "trades", "count"),
            )
        )
        excursion = _excursion(name, group)
        if excursion is not None:
            lines.append(excursion)
    are = "is" if len(short) == 1 else "are"
    too_short = (
        f"{len(short)} {_s(len(short), 'trade', 'trades')} under 45 minutes {are} too "
        "short to measure"
    )
    notes = ((f"{too_short} on minute bars.",) if short else ()) + _coverage(reading)
    if not lines:
        empty = "No trades held 45 minutes or more with market figures."
        return Row("execution", "Execution", (), empty=empty, notes=notes)
    return Row("execution", "Execution", tuple(lines), notes=notes)


# ---------- Market ----------

THIRDS = ("quiet", "middle", "wide")
DAYS_AT = 30  # traded days an underlying needs before its days are split into thirds
MONTH_REASON = "contract month differs from the near-month series"
"""The bar-figures worker's reason for a crude trade on another month's contract; a page may not
name the worker module, so the words are held here and a test holds them to the worker's."""


def _cut(values: list[Decimal]) -> tuple[Decimal, Decimal]:
    """His own cut points: the range at the end of his first third of days and of his second."""
    v = sorted(values)
    return v[ceil(len(v) / 3) - 1], v[ceil(2 * len(v) / 3) - 1]


def market(reading: Reading) -> Row:
    """His days in thirds by how far the market moved that day, per underlying."""
    ranges, figures = reading.ranges, reading.figures or {}
    if ranges is None:
        return Row("market", "Market", (), empty="No market figures for this file yet.")
    by_day: dict[str, dict[str, list]] = defaultdict(lambda: defaultdict(list))
    apart = 0
    for t in reading.trips:
        bars = figures.get(t.trip_id)
        if bars is None or bars.underlying is None:
            continue
        if bars.reason == MONTH_REASON:
            apart += 1
            continue
        if (bars.underlying, t.trading_day) in ranges:
            by_day[bars.underlying][t.trading_day].append(t)
    lines: list[Line] = []
    for name in sorted(by_day, key=lambda u: (-len(by_day[u]), u)):
        traded = by_day[name]
        if len(traded) < DAYS_AT:
            few = f" {_s(len(traded), 'day', 'days')} with the market's range: too few days."
            lines.append(
                Line(
                    f"range-{name}", (f"In {name}: ", _count(len(traded), "days"), few), meets=False
                )
            )
            continue
        quiet_to, wide_from = _cut([ranges[(name, d)] for d in traded])
        cut = (
            f"In {name}, by how far the market moved on the days you traded: quiet: up to ",
            _points(quiet_to),
            " points · middle · wide: over ",
            _points(wide_from),
            " points.",
        )
        lines.append(Line(f"range-{name}", cut))
        for third in THIRDS:
            chosen = [
                d
                for d in traded
                if (
                    ranges[(name, d)] <= quiet_to
                    if third == "quiet"
                    else ranges[(name, d)] > wide_from
                    if third == "wide"
                    else quiet_to < ranges[(name, d)] <= wide_from
                )
            ]
            trades = [t for d in chosen for t in traded[d]]
            made = sum(1 for d in chosen if sum((t.net for t in traded[d]), Decimal(0)) > 0)
            key = f"range-{name}-{third}"
            result = sum((t.net for t in trades), Decimal(0))
            lines.append(
                Line(
                    key,
                    (
                        f"{third.capitalize()} days: ",
                        _count(len(chosen), "days", key),
                        f" {_s(len(chosen), 'day', 'days')}, ",
                        _count(len(trades), units.noun(), key),
                        f" {_s(len(trades), 'trade', 'trades')}, ",
                        _rupees(result, signed=True),
                        "; made money on ",
                        _count(made, "days"),
                        " of ",
                        _count(len(chosen), "days"),
                        f" {_s(len(chosen), 'day', 'days')}.",
                    ),
                    {key: _ids(trades)},
                    Measure(made, "days", "count"),
                )
            )
    left = "is left out" if apart == 1 else "are left out"
    apart_line = (
        f"{apart} {_s(apart, 'trade', 'trades')} on a different contract month from the "
        f"market series {left}."
    )
    notes = (apart_line,) if apart else ()
    if not lines:
        return Row(
            "market", "Market", (), empty="No traded days with the market's range yet.", notes=notes
        )
    return Row("market", "Market", tuple(lines), notes=notes)


ROWS: list[Callable[[Reading], Row]] = [
    risk,
    sizing,
    under_drawdown,
    day_control,
    consistency,
    execution,
    market,
]
"""The page's rows, in order. A later row is one more builder here."""


def _was(today: Line, earlier: Line | None) -> Line:
    if (
        earlier is None
        or not (today.meets and earlier.meets)
        or not (today.measure and earlier.measure)
    ):
        return today
    m, e = today.measure, earlier.measure
    was = Markup("{}, was {}.").format(
        _write(m.value, m.noun, m.how, signed=m.signed),
        _write(e.value, e.noun, e.how, signed=e.signed),
    )
    return dataclasses.replace(today, was=was)


def label(key: str) -> str:
    """What the trade list says a line's trades are."""
    if key.startswith("kept-"):
        return f"Moved your way, held 45 minutes or more, {key[5:]}"
    if key.startswith("range-"):
        _r, *name, third = key.split("-")
        return f"{third.capitalize()} days, {'-'.join(name)}"
    if key.startswith("gave-back-"):
        return f"Went more than your usual move your way and closed at a loss, {key[10:]}"
    return LABELS.get(key, "From Your process")


def build(reading: Reading, earlier: Reading | None = None) -> list[Row]:
    rows = [builder(reading) for builder in ROWS]
    if earlier is None or not earlier.trips:
        return rows
    before = {ln.key: ln for row in (builder(earlier) for builder in ROWS) for ln in row.lines}
    return [
        dataclasses.replace(row, lines=tuple(_was(ln, before.get(ln.key)) for ln in row.lines))
        for row in rows
    ]


def members(
    trips,
    key: str,
    figures: dict[str, Bars] | None = None,
    ranges: dict[tuple[str, str], Decimal] | None = None,
) -> frozenset[str] | None:
    """The trades behind one figure, asked of the same builders the page drew it from."""
    reading = Reading(list(trips), figures=figures, ranges=ranges)
    held = held_line(reading)
    lines = [held] if held else []
    lines += [ln for builder in ROWS for ln in builder(reading).lines]
    return next((ln.sets[key] for ln in lines if key in ln.sets), None)
