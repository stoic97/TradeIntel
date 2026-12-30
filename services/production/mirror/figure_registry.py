"""Every figure Scope prints, with its one written formula.

Each entry names a figure, the rows it counts, its formula, its unit and how it is rounded. The
pages do not read their figures from here: each figure is still decided where it always was
(``mirror/metrics.py`` and the views that print it). The registry writes down what that code
works out, and the tests hold the two together: a test works each formula by hand over a made-up
record and checks it against the figure the page prints, and a page that prints a figure with no
entry fails (``tests/unit/mirror/test_figure_registry.py``).

**The operators are qlib's.** Every formula is written in the expression operators of qlib, as
``qlib/data/ops.py`` names and defines them at microsoft/qlib commit
8a165037314818e6d6b93dc165841e5582063a74 (7 Dec 2026). ``OPERATORS`` copies each operator's name
and the words its docstring defines it with. qlib is the reference for the expression language
only: nothing is imported from it, and none of its finance definitions is used (not its
annualising, its summed returns or its costs). Its arithmetic is float; Scope's is Decimal, worked
exact. An operator qlib lacks is in ``ADDITIONS``, marked as Scope's and defined in one line.

**How a formula is read.** A field is written ``$name``, as qlib writes a feature. A formula is
worked over its rows in the order they closed (exit time, then trip id), as one series. Every
rolling operator is written with the window 0, which qlib defines as expanding ("When the window
is set to 0, the behaviour of the operator should follow `expanding`"), so the figure is the
formula's value at the last of its rows: ``Sum($net, 0)`` is every row's net added up.

**Which rows** (definitions_v1.md sections 1 and 8): a money figure counts every closed trade; a
behaviour figure counts the trades opened and closed the same day only, a position held past the
day being said on its own line.

**Where it rests, what makes it, where it is written** (the figure register's fields). Each
entry names the section of ``docs/product/definitions_v1.md`` that defines it (``definition``, the
section's number), the function that works it out (``producer``, a dotted path) and the places
``Figure(...)`` is written for it (``sites``). A site pattern is the first argument as written,
alone (every page that writes it) or as ``<path tail>::<argument>`` (one page's). The pages are
not typed in: the tests read them from the templates and the code.
"""

# The definition, producer and sites fields, and the site rule, are the figure register's
# (TICKET-1443), blended in here.
from __future__ import annotations

import ast
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from statistics import median

OPERATORS_COMMIT = "8a165037314818e6d6b93dc165841e5582063a74"

OPERATORS: dict[str, str] = {
    # The element-wise operators.
    "Abs": "Feature Absolute Value: a feature instance with absolute output",
    "Sign": "Feature Sign: a feature instance with sign",
    "Log": "Feature Log: a feature instance with log",
    "Mask": "Feature Mask: a feature instance with masked instrument",
    "Not": "Not Operator: feature elementwise not output",
    # The pair-wise operators.
    "Power": "Power Operator: The bases in feature_left raised to the exponents in feature_right",
    "Add": "Add Operator: two features' sum",
    "Sub": "Subtract Operator: two features' subtraction",
    "Mul": "Multiply Operator: two features' product",
    "Div": "Division Operator: two features' division",
    "Greater": "Greater Operator: greater elements taken from the input two features",
    "Less": "Less Operator: smaller elements taken from the input two features",
    "Gt": "Greater Than Operator: bool series indicate `left > right`",
    "Ge": "Greater Equal Than Operator: bool series indicate `left >= right`",
    "Lt": "Less Than Operator: bool series indicate `left < right`",
    "Le": "Less Equal Than Operator: bool series indicate `left <= right`",
    "Eq": "Equal Operator: bool series indicate `left == right`",
    "Ne": "Not Equal Operator: bool series indicate `left != right`",
    "And": "And Operator: two features' row by row & output",
    "Or": "Or Operator: two features' row by row | outputs",
    # The triple-wise operator: where the condition holds, the left feature, else the right.
    "If": "If Operator: condition, feature instance with bool values as condition",
    # The rolling operators. N = 0 follows `expanding`.
    "Rolling": "Rolling Operator: rolling outputs",
    "Ref": (
        "Feature Reference: N = 0, retrieve the first data; N > 0, retrieve data of N periods "
        "ago; N < 0, future data"
    ),
    "Mean": "Rolling Mean (MA): a feature instance with rolling average",
    "Sum": "Rolling Sum: a feature instance with rolling sum",
    "Std": "Rolling Std: a feature instance with rolling std",
    "Var": "Rolling Variance: a feature instance with rolling variance",
    "Skew": "Rolling Skewness: a feature instance with rolling skewness",
    "Kurt": "Rolling Kurtosis: a feature instance with rolling kurtosis",
    "Max": "Rolling Max: a feature instance with rolling max",
    "IdxMax": "Rolling Max Index: a feature instance with rolling max index",
    "Min": "Rolling Min: a feature instance with rolling min",
    "IdxMin": "Rolling Min Index: a feature instance with rolling min index",
    "Quantile": "Rolling Quantile: a feature instance with rolling quantile",
    "Med": "Rolling Median: a feature instance with rolling median",
    "Mad": (
        "Rolling Mean Absolute Deviation: a feature instance with rolling mean absolute deviation"
    ),
    "Rank": "Rolling Rank (Percentile): a feature instance with rolling rank",
    "Count": "Rolling Count: a feature instance with rolling count of number of non-NaN elements",
    "Delta": "Rolling Delta: a feature instance with end minus start in rolling window",
    "Slope": "Rolling Slope: This operator calculate the slope between `idx` and `feature`.",
    "Rsquare": (
        "Rolling R-value Square: a feature instance with linear regression r-value square of "
        "given window"
    ),
    "Resi": (
        "Rolling Regression Residuals: a feature instance with regression residuals of given window"
    ),
    "WMA": "Rolling WMA: a feature instance with weighted moving average output",
    "EMA": "Rolling Exponential Mean (EMA)",
    # The pair rolling operators.
    "Corr": (
        "Rolling Correlation: a feature instance with rolling correlation of two input features"
    ),
    "Cov": "Rolling Covariance",
}
"""The operators of the source's OpsList, each with its docstring's own words. Left out: the
loaders (Feature, PFeature), the instrument switch (ChangeInstrument) and the resampler
(TResample), which read the source's own data store and have no meaning over a trader's rows."""

ADDITIONS: dict[str, str] = {
    "RoundHalfAway": (
        "Scope's own: the value to the nearest whole rupee, a value exactly half way going away "
        "from zero."
    ),
    "NaN": "Scope's own: a missing value, which every rolling operator skips.",
}

FIELDS: dict[str, str] = {
    "net": "The trade's result after charges, exact: its result before charges less its charges.",
    "gross": "The trade's result before charges, exact; a trade with no charges known has its net.",
    "charges": "The trade's charges, exact: its result before charges less its result after them.",
    "net_printed": (
        "The trade's result as every page prints it: the step between its day's running result "
        "before it and after it, each rounded once, half away from zero."
    ),
    "hold_seconds": "How long the trade was open, entry to exit, in seconds.",
    "same_day": "Whether the trade was opened and closed the same day (1 or 0).",
    "in_group": "Whether the day the trade closed on is in this group of days (1 or 0).",
}

NOTATION_LABEL = "PlusEV notation"
"""What the formula is called wherever a trader reads it."""

EVERY_CLOSED_TRADE = "Every closed trade"
SAME_DAY_ONLY = "Same-day trades only: opened and closed the same day"

MONEY = "money"
BEHAVIOUR = "behaviour"

UNITS = ("rupees", "per 100", "trades", "minutes", "rupees per 100 rupees")

ROUNDINGS = {
    "once": "Worked exact, then rounded once to the whole rupee, half away from zero.",
    "parts": (
        "Each trade as its day prints it, added up: a trade is the step between its day's "
        "running result before and after it, each rounded once, half away from zero. The sum "
        "is not rounded again."
    ),
    "difference": (
        "The difference of two printed figures, each rounded once to the whole rupee, half away "
        "from zero, so the page's lines add up to its two ends."
    ),
    "rate": (
        "Worked to one decimal, half away from zero, and written as the whole number, half away "
        "from zero."
    ),
    "trades": "To the nearest whole trade, half away from zero, and never below one.",
    "minutes": "The median's whole seconds, written in whole minutes, cut toward zero.",
    "count": "A count of trades: a whole number, with nothing to round.",
    "paise": "Worked exact, then written to the paisa, half away from zero.",
}


@dataclass(frozen=True)
class Entry:
    key: str
    name: str
    kind: str  # MONEY or BEHAVIOUR
    plain: str  # one short line a trader reads: the formula in plain words
    formula: str  # the formula, in the operators above
    rows: str
    unit: str
    rounding: str
    printed_at: tuple[str, ...] = ()
    """The places a template prints it, as ``template: expression``."""
    tiles: tuple[str, ...] = ()
    """Home's Know your numbers tiles that print it, by label."""
    source: str = ""
    """Where the figure is decided."""
    definition: str = ""
    """The number of the section of definitions_v1.md it rests on, e.g. "8"."""
    producer: str = ""
    """The dotted path of the function that works it out."""
    sites: tuple[str, ...] = ()
    """Where ``Figure(...)`` is written for it: ``argument`` or ``<path tail>::argument``."""

    @property
    def notation(self) -> str:
        """The formula as the trader is shown it, under ``NOTATION_LABEL``."""
        return self.formula


# Pieces the formulas share, each written once.
_WINS = "Sum(Gt($net, 0), 0)"
_LOSSES = "Sum(Lt($net, 0), 0)"
_WON = "Sum(If(Gt($net, 0), $net, 0), 0)"
_LOST = "Sum(If(Lt($net, 0), Abs($net), 0), 0)"
_AVERAGE_WINNER = f"Div({_WON}, {_WINS})"
_AVERAGE_LOSER = f"Div({_LOST}, {_LOSSES})"
_BREAK_EVEN = f"Div({_AVERAGE_LOSER}, Add({_AVERAGE_WINNER}, {_AVERAGE_LOSER}))"
_NEEDED = f"Div({_LOST}, {_WINS})"

_MATH = "scope/_math.html"
_FACT = "scope/facts/math.html"
_HERO = "scope/hero/money/_each_book.html"
_CHARGES = "scope/facts/charges.html"
_CARD = "scope/cards/charges.html"
_HOME = "home/_numbers.html"
_KPI = "home/_account_progress.html"
_CARD_MATH = "scope/cards/math.html"
_CARD_MONEY = "scope/cards/money.html"
_FACT_MONEY = "scope/facts/money.html"

# Where each figure is worked out (``producer``).
_M = "services.production.mirror.metrics"
_CV = "services.production.api.charges_view"

ENTRIES: tuple[Entry, ...] = (
    # ---------- Money: every closed trade ----------
    Entry(
        "net-pnl",
        "Net P&L",
        MONEY,
        "Your result after charges: every closed trade's result, added up.",
        "Sum($net, 0)",
        EVERY_CLOSED_TRADE,
        "rupees",
        ROUNDINGS["once"],
        printed_at=(
            f'{_KPI}: Figure(k.net, "rupees")|rupees',
            f'{_HOME}: Figure(f.value, "rupees")|rupees',
            f'{_HOME}: Figure(spot.net, "rupees")|rupees',
            f'{_CHARGES}: Figure(f.after, "rupees")|rupees',
            f'{_CARD}: Figure(f.after, "rupees")|rupees',
        ),
        tiles=("Net P&L",),
        source="mirror.metrics.period_result",
        definition="15",
        producer=f"{_CV}.view",
        sites=("scope/facts/charges.html::f.after",),
    ),
    Entry(
        "before-charges",
        "Before charges",
        MONEY,
        "Your result before charges: every closed trade's, added up.",
        "Sum($gross, 0)",
        EVERY_CLOSED_TRADE,
        "rupees",
        ROUNDINGS["once"],
        printed_at=(
            f'{_CHARGES}: Figure(f.before, "rupees")|rupees',
            f'{_CARD}: Figure(f.before, "rupees")|rupees',
        ),
        source="charges.waterfall.build (before)",
        definition="15",
        producer=f"{_CV}.view",
        sites=("scope/facts/charges.html::f.before",),
    ),
    Entry(
        "charges",
        "Charges in all",
        MONEY,
        "Before charges, less After charges, each as printed.",
        "Sub(RoundHalfAway(Sum($gross, 0)), RoundHalfAway(Sum($net, 0)))",
        EVERY_CLOSED_TRADE,
        "rupees",
        ROUNDINGS["difference"],
        printed_at=(f'{_CHARGES}: Figure(f.total, "rupees")|rupees(signed=false)',),
        source="api.charges_view.view (total)",
        definition="15",
        producer=f"{_CV}.view",
        sites=("scope/facts/charges.html::f.total",),
    ),
    Entry(
        "money-line-charges",
        "Charges took",
        MONEY,
        "The charges as the charges page prints them: Before charges, less After charges, each "
        "as printed.",
        "Sub(RoundHalfAway(Sum($gross, 0)), RoundHalfAway(Sum($net, 0)))",
        EVERY_CLOSED_TRADE,
        "rupees",
        ROUNDINGS["difference"],
        printed_at=(f'{_HOME}: Figure(spot.charges, "rupees")|rupees(signed=false)',),
        source="api.home_numbers.charges_of",
        definition="15",
        producer="services.production.api.home_numbers.charges_of",
        sites=("home/_numbers.html::spot.charges",),
    ),
    Entry(
        "per-trade",
        "Per trade",
        MONEY,
        "Net P&L, over the number of trades.",
        "Div(Sum($net, 0), Count($net, 0))",
        EVERY_CLOSED_TRADE,
        "rupees",
        ROUNDINGS["once"],
        printed_at=(f'{_HOME}: Figure(f.value, "rupees")|rupees',),
        tiles=("Per trade",),
        source="api.home_numbers.numbers (Per trade)",
        definition="1",
        producer="services.production.api.home_numbers.numbers",
    ),
    # ---------- Money: where it came from (section 1), every closed trade ----------
    Entry(
        "held-past-day-trades",
        "Positions you held past the day",
        MONEY,
        "The trades you did not close on the day you opened them, counted.",
        "Sum(Not($same_day), 0)",
        EVERY_CLOSED_TRADE,
        "trades",
        ROUNDINGS["count"],
        source="mirror.metrics.held_past_day (count)",
        definition="1",
        producer=f"{_M}.held_past_day",
        sites=("f.held.count",),
        printed_at=(
            'scope/facts/clock.html: Figure(f.held.count, "positions")|count',
            'scope/facts/hidden.html: Figure(f.held.count, "positions")|count',
            f'{_FACT_MONEY}: Figure(f.held.count, "positions")|count',
            f'{_CARD_MATH}: Figure(f.held.count, "positions")|count',
            'scope/cards/clock.html: Figure(f.held.count, "positions")|count',
            f'{_FACT}: Figure(f.held.count, "positions")|count',
        ),
    ),
    Entry(
        "held-past-day-net",
        "Positions you held past the day: their result",
        MONEY,
        "The results of the trades you held past the day, added up.",
        "Sum(If(Not($same_day), $net, 0), 0)",
        EVERY_CLOSED_TRADE,
        "rupees",
        ROUNDINGS["once"],
        source="mirror.metrics.held_past_day (net)",
        definition="1",
        producer=f"{_M}.held_past_day",
        sites=("f.held.net",),
        printed_at=(
            f'{_FACT_MONEY}: Figure(f.held.net, "rupees")|rupees',
            f'{_CARD_MONEY}: Figure(f.held.net, "rupees")|rupees',
        ),
    ),
    Entry(
        "same-day-trades",
        "Everything you closed the same day: trades",
        MONEY,
        "The trades you opened and closed the same day, counted.",
        "Sum($same_day, 0)",
        EVERY_CLOSED_TRADE,
        "trades",
        ROUNDINGS["count"],
        source="mirror.metrics.money_found (same_day_count)",
        definition="1",
        producer=f"{_M}.money_found",
        sites=("f.found.same_day_count",),
        printed_at=(
            "scope/_money_headline.html: Figure(f.found.same_day_count, unit_noun())|count",
            "scope/facts/money.html: Figure(f.found.same_day_count, unit_noun())|count",
        ),
    ),
    Entry(
        "same-day-net",
        "Everything you closed the same day",
        MONEY,
        "The results of the trades you opened and closed the same day, added up.",
        "Sum(If($same_day, $net, 0), 0)",
        EVERY_CLOSED_TRADE,
        "rupees",
        ROUNDINGS["once"],
        source="mirror.metrics.money_found (same_day_net)",
        definition="1",
        producer=f"{_M}.money_found",
        sites=("f.found.same_day_net",),
        printed_at=(
            f'{_FACT_MONEY}: Figure(f.found.same_day_net, "rupees")|rupees',
            f'{_CARD_MONEY}: Figure(f.found.same_day_net, "rupees")|rupees',
        ),
    ),
    # ---------- Money: the cost drag (section 15), every closed trade ----------
    Entry(
        "cost-drag",
        "Cost drag",
        MONEY,
        "Your charges for every ₹100 of your result before charges, on its size.",
        "Mul(Div(Sum($charges, 0), Abs(Sum($gross, 0))), 100)",
        EVERY_CLOSED_TRADE,
        "rupees per 100 rupees",
        ROUNDINGS["paise"],
        source="api.charges_view.cost_drag",
        definition="15",
        producer=f"{_CV}.cost_drag",
        sites=("scope/facts/charges.html::f.drag",),
        printed_at=(f'{_CHARGES}: Figure(f.drag, "rupees")|price',),
    ),
    # ---------- Behaviour: same-day trades only ----------
    Entry(
        "day-trades-group",
        "Your days by how many trades you took: a group's result",
        BEHAVIOUR,
        "The trades of this group's days, each as its day prints it, added up.",
        "Sum(If($in_group, $net_printed, 0), 0)",
        SAME_DAY_ONLY,
        "rupees",
        ROUNDINGS["parts"],
        printed_at=(
            '_day_trades_table.html: Figure(t.net, "rupees")|rupees',
            'scope/hero/behaviour/_day_trades.html: Figure(m.net, "rupees", opens=m.href)|rupees',
            'scope/hero/behaviour/_day_trades.html: Figure(q.net, "rupees", opens=q.href)|rupees',
        ),
        source="api.numbers.day_trades",
        definition="1",
        producer="services.production.api.numbers.day_trades",
        sites=(
            "_day_trades_table.html::t.net",
            "scope/hero/behaviour/_day_trades.html::m.net",
            "scope/hero/behaviour/_day_trades.html::q.net",
        ),
    ),
    Entry(
        "winners",
        "Winners",
        BEHAVIOUR,
        "Your trades that made money, counted.",
        _WINS,
        SAME_DAY_ONLY,
        "trades",
        ROUNDINGS["count"],
        source="mirror.metrics.strike_rate (wins)",
        definition="8",
        producer=f"{_M}.strike_rate",
        sites=("strike.wins",),
        printed_at=(
            "scope/cards/math.html: Figure(strike.wins, unit_noun())|count",
            f"{_FACT}: Figure(strike.wins, unit_noun())|count",
        ),
    ),
    Entry(
        "losers",
        "Losers",
        BEHAVIOUR,
        "Your trades that lost money, counted.",
        _LOSSES,
        SAME_DAY_ONLY,
        "trades",
        ROUNDINGS["count"],
        source="mirror.metrics.strike_rate (losses)",
        definition="8",
        producer=f"{_M}.strike_rate",
        sites=("strike.losses",),
        printed_at=(
            f"{_FACT}: Figure(strike.losses, unit_noun())|count",
            "scope/cards/math.html: Figure(strike.losses, unit_noun())|count",
        ),
    ),
    Entry(
        "level-trades",
        "Level trades",
        BEHAVIOUR,
        "Your trades that closed at exactly zero, counted: in neither winners nor losers.",
        "Sum(Eq($net, 0), 0)",
        SAME_DAY_ONLY,
        "trades",
        ROUNDINGS["count"],
        source="mirror.metrics.strike_rate (scratches)",
        definition="8",
        producer=f"{_M}.strike_rate",
        sites=("strike.scratches",),
        printed_at=(
            f"{_FACT}: Figure(strike.scratches, unit_noun())|count",
            "scope/cards/math.html: Figure(strike.scratches, unit_noun())|count",
        ),
    ),
    Entry(
        "win-rate",
        "You win",
        BEHAVIOUR,
        "Your winners, out of winners plus losers, per 100.",
        f"Mul(Div({_WINS}, Add({_WINS}, {_LOSSES})), 100)",
        SAME_DAY_ONLY,
        "per 100",
        ROUNDINGS["rate"],
        printed_at=(
            (
                f'{_MATH}: Figure(row.win_percent, "percent")|'
                "out_of_a_hundred_beside(row.break_even_percent)"
            ),
            (
                f'{_FACT}: Figure(strike.rate_percent, "percent")|'
                "out_of_a_hundred_beside(break_even.percent)"
            ),
            f'{_KPI}: Figure(k.strike, "percent")|out_of_a_hundred_beside(k.even)',
            f'{_HOME}: Figure(f.value, "percent")|out_of_a_hundred_beside(f.beside)',
            (
                f'{_CARD_MATH}: Figure(strike.rate_percent, "percent")|'
                "out_of_a_hundred_beside(break_even.percent)"
            ),
            (
                f'{_CARD_MATH}: Figure(row.win_percent, "percent")|'
                "out_of_a_hundred_beside(row.break_even_percent)"
            ),
        ),
        tiles=("Batting average",),
        source="mirror.metrics.strike_rate",
        definition="8",
        producer=f"{_M}.strike_rate",
        sites=("strike.rate_percent", "row.win_percent"),
    ),
    Entry(
        "break-even",
        "Break even at",
        BEHAVIOUR,
        "Average loser, over average winner plus average loser, per 100.",
        f"Mul({_BREAK_EVEN}, 100)",
        SAME_DAY_ONLY,
        "per 100",
        ROUNDINGS["rate"],
        printed_at=(
            (
                f'{_MATH}: Figure(row.break_even_percent, "percent")|'
                "out_of_a_hundred_beside(row.win_percent)"
            ),
            (
                f'{_FACT}: Figure(break_even.percent, "percent")|'
                "out_of_a_hundred_beside(strike.rate_percent)"
            ),
            (
                f'{_FACT}: Figure(w.break_even_percent, "percent")|'
                "out_of_a_hundred_beside(w.win_percent)"
            ),
            (
                f'{_HERO}: Figure(w.break_even_percent, "percent")|'
                "out_of_a_hundred_beside(w.win_percent)"
            ),
            f'{_KPI}: Figure(k.even, "percent")|out_of_a_hundred_beside(k.strike)',
            f'{_HOME}: Figure(f.value, "percent")|out_of_a_hundred_beside(f.beside)',
            (
                f'{_CARD_MATH}: Figure(break_even.percent, "percent")|'
                "out_of_a_hundred_beside(strike.rate_percent)"
            ),
            (
                f'{_CARD_MATH}: Figure(row.break_even_percent, "percent")|'
                "out_of_a_hundred_beside(row.win_percent)"
            ),
        ),
        tiles=("Needed to break even",),
        source="mirror.metrics.break_even",
        definition="8",
        producer=f"{_M}.break_even",
        sites=("break_even.percent", "w.break_even_percent", "row.break_even_percent"),
    ),
    Entry(
        "winner-needed",
        "Or at an average winner of",
        BEHAVIOUR,
        "Average loser, times your losers, over your winners.",
        _NEEDED,
        SAME_DAY_ONLY,
        "rupees",
        ROUNDINGS["once"],
        printed_at=(
            f'{_MATH}: Figure(row.winner_needed, "rupees")|rupees(signed=false)',
            f'{_FACT}: Figure(w.winner_needed, "rupees")|rupees(signed=false)',
            f'{_HERO}: Figure(w.winner_needed, "rupees")|rupees(signed=false)',
        ),
        source="mirror.metrics.math_row (winner_needed)",
        definition="8",
        producer=f"{_M}.math_row",
        sites=("row.winner_needed", "w.winner_needed"),
    ),
    Entry(
        "winner-gap",
        "Or a bigger winner by",
        BEHAVIOUR,
        "The average winner needed, less your average winner.",
        f"Sub({_NEEDED}, {_AVERAGE_WINNER})",
        SAME_DAY_ONLY,
        "rupees",
        ROUNDINGS["once"],
        printed_at=(f'{_MATH}: Figure(row.winner_gap, "rupees")|rupees',),
        source="mirror.metrics.math_row (winner_gap)",
        definition="8",
        producer=f"{_M}.math_row",
        sites=("row.winner_gap",),
    ),
    Entry(
        "more-winners",
        "More winners",
        BEHAVIOUR,
        "Break even at, times winners plus losers, less your winners.",
        (
            f"If(Lt({_WON}, {_LOST}), Greater(RoundHalfAway(Sub(Mul({_BREAK_EVEN}, "
            f"Add({_WINS}, {_LOSSES})), {_WINS})), 1), NaN)"
        ),
        SAME_DAY_ONLY,
        "trades",
        ROUNDINGS["trades"],
        printed_at=(
            f'{_FACT}: Figure(w.more_winners, "winners")|count',
            f'{_HERO}: Figure(w.more_winners, "winners")|count',
        ),
        source="mirror.metrics.math_row (more_winners)",
        definition="8",
        producer=f"{_M}.math_row",
        sites=("w.more_winners",),
    ),
    Entry(
        "average-winner",
        "Average winner",
        BEHAVIOUR,
        "Your winners' results added up, over your winners.",
        "Mean(If(Gt($net, 0), $net, NaN), 0)",
        SAME_DAY_ONLY,
        "rupees",
        ROUNDINGS["once"],
        printed_at=(
            f'{_MATH}: Figure(value, "rupees")|rupees(signed=false)',
            f'{_FACT}: Figure(break_even.average_winner, "rupees")|rupees(signed=false)',
            f'{_FACT}: Figure(w.average_winner, "rupees")|rupees(signed=false)',
            f'{_HERO}: Figure(w.average_winner, "rupees")|rupees(signed=false)',
            f'{_KPI}: Figure(k.winner, "rupees")|rupees(signed=false)',
            f'{_CARD_MATH}: Figure(break_even.average_winner, "rupees")|rupees(signed=false)',
        ),
        tiles=("Average win",),
        source="mirror.metrics.break_even (average_winner)",
        definition="8",
        producer=f"{_M}.break_even",
        sites=("break_even.average_winner", "w.average_winner"),
    ),
    Entry(
        "average-loser",
        "Average loser",
        BEHAVIOUR,
        "Your losers' losses added up, over your losers.",
        "Mean(If(Lt($net, 0), Abs($net), NaN), 0)",
        SAME_DAY_ONLY,
        "rupees",
        ROUNDINGS["once"],
        printed_at=(
            f'{_MATH}: Figure(value, "rupees")|rupees(signed=false)',
            f'{_FACT}: Figure(break_even.average_loser, "rupees")|rupees(signed=false)',
            f'{_KPI}: Figure(k.loser, "rupees")|rupees(signed=false)',
            f'{_CARD_MATH}: Figure(break_even.average_loser, "rupees")|rupees(signed=false)',
        ),
        source="mirror.metrics.break_even (average_loser)",
        definition="8",
        producer=f"{_M}.break_even",
        sites=("break_even.average_loser",),
    ),
    Entry(
        "median-winner",
        "Typical winner (median)",
        BEHAVIOUR,
        "The middle of your winners' results.",
        "Med(If(Gt($net, 0), $net, NaN), 0)",
        SAME_DAY_ONLY,
        "rupees",
        ROUNDINGS["once"],
        printed_at=(
            f'{_MATH}: Figure(value, "rupees")|rupees(signed=false)',
            f'{_FACT}: Figure(w.median_winner, "rupees")|rupees(signed=false)',
            f'{_HERO}: Figure(w.median_winner, "rupees")|rupees(signed=false)',
        ),
        source="mirror.metrics.math_row (median_winner)",
        definition="8",
        producer=f"{_M}.math_row",
        sites=("w.median_winner",),
    ),
    Entry(
        "median-loser",
        "Typical loser (median)",
        BEHAVIOUR,
        "The middle of your losers' losses.",
        "Med(If(Lt($net, 0), Abs($net), NaN), 0)",
        SAME_DAY_ONLY,
        "rupees",
        ROUNDINGS["once"],
        printed_at=(
            f'{_MATH}: Figure(value, "rupees")|rupees(signed=false)',
            f'{_FACT}: Figure(w.median_loser, "rupees")|rupees(signed=false)',
            f'{_HERO}: Figure(w.median_loser, "rupees")|rupees(signed=false)',
        ),
        source="mirror.metrics.math_row (median_loser)",
        definition="8",
        producer=f"{_M}.math_row",
        sites=("w.median_loser",),
    ),
    Entry(
        "median-hold-winners",
        "Winners open (median)",
        BEHAVIOUR,
        "The middle of your winners' times open.",
        "Med(If(Gt($net, 0), $hold_seconds, NaN), 0)",
        SAME_DAY_ONLY,
        "minutes",
        ROUNDINGS["minutes"],
        printed_at=(
            f'{_MATH}: Figure(seconds, "seconds")|minutes',
            f'{_FACT}: Figure(holding.winners_median_seconds, "seconds")|minutes',
            f'{_FACT}: Figure(w.winners_median_seconds, "seconds")|minutes',
            f'{_HERO}: Figure(w.winners_median_seconds, "seconds")|minutes',
            f'{_CARD_MATH}: Figure(holding.winners_median_seconds, "seconds")|minutes',
        ),
        source="mirror.metrics.holding_time (winners)",
        definition="8",
        producer=f"{_M}.holding_time",
        sites=("holding.winners_median_seconds", "w.winners_median_seconds"),
    ),
    Entry(
        "median-hold-losers",
        "Losers open (median)",
        BEHAVIOUR,
        "The middle of your losers' times open.",
        "Med(If(Lt($net, 0), $hold_seconds, NaN), 0)",
        SAME_DAY_ONLY,
        "minutes",
        ROUNDINGS["minutes"],
        printed_at=(
            f'{_MATH}: Figure(seconds, "seconds")|minutes',
            f'{_FACT}: Figure(holding.losers_median_seconds, "seconds")|minutes',
            f'{_FACT}: Figure(w.losers_median_seconds, "seconds")|minutes',
            f'{_HERO}: Figure(w.losers_median_seconds, "seconds")|minutes',
            f'{_CARD_MATH}: Figure(holding.losers_median_seconds, "seconds")|minutes',
        ),
        source="mirror.metrics.holding_time (losers)",
        definition="8",
        producer=f"{_M}.holding_time",
        sites=("holding.losers_median_seconds", "w.losers_median_seconds"),
    ),
)


# ---------- Working a formula over its rows ----------

_NAN = None


def _value(x):
    if isinstance(x, bool):
        return Decimal(int(x))
    if isinstance(x, (int, float)):
        return Decimal(str(x))
    return x


def _each(fn, *series):
    """Element-wise over series of equal length; a missing value stays missing."""
    return [None if any(v is None for v in vs) else fn(*vs) for vs in zip(*series, strict=True)]


def _expanding(fn, series):
    """The window of 0: at each row, ``fn`` over every value so far that is not missing."""
    out, seen = [], []
    for v in series:
        if v is not None:
            seen.append(v)
        out.append(fn(seen) if seen else None)
    return out


def _divide(a, b):
    return None if b == 0 else a / b


def _half_away(x):
    return Decimal(x).quantize(Decimal(1), rounding=ROUND_HALF_UP)


_ELEMENT = {
    "Abs": abs,
    "Add": lambda a, b: a + b,
    "Sub": lambda a, b: a - b,
    "Mul": lambda a, b: a * b,
    "Div": _divide,
    "Greater": max,
    "Less": min,
    "Gt": lambda a, b: a > b,
    "Ge": lambda a, b: a >= b,
    "Lt": lambda a, b: a < b,
    "Le": lambda a, b: a <= b,
    "Eq": lambda a, b: a == b,
    "Ne": lambda a, b: a != b,
    "And": lambda a, b: bool(a) and bool(b),
    "Or": lambda a, b: bool(a) or bool(b),
    "Not": lambda a: not a,
    "RoundHalfAway": _half_away,
}
_ROLLING = {
    "Sum": lambda seen: sum((_value(v) for v in seen), Decimal(0)),
    "Mean": lambda seen: sum((_value(v) for v in seen), Decimal(0)) / len(seen),
    "Count": lambda seen: Decimal(len(seen)),
    "Max": max,
    "Min": min,
    "Med": lambda seen: median(_value(v) for v in seen),
}


def _eval(node, rows: list[dict], n: int):
    if isinstance(node, ast.Constant):
        return [_value(node.value)] * n
    if isinstance(node, ast.Name):
        if node.id == "NaN":
            return [_NAN] * n
        return [_value(r[node.id.removeprefix("F_")]) for r in rows]
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        return [None if v is None else -v for v in _eval(node.operand, rows, n)]
    if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Name):
        raise ValueError(f"not a formula: {ast.dump(node)}")
    name = node.func.id
    if name in _ROLLING:
        feature, window = node.args
        if not (isinstance(window, ast.Constant) and window.value == 0):
            raise ValueError(f"{name}: only the window of 0 (expanding) is read here")
        return _expanding(_ROLLING[name], _eval(feature, rows, n))
    if name == "If":
        cond, left, right = (_eval(a, rows, n) for a in node.args)
        return [
            None if c is None else (lv if c else rv)
            for c, lv, rv in zip(cond, left, right, strict=True)
        ]
    if name in _ELEMENT:
        args = [_eval(a, rows, n) for a in node.args]
        return [_value(v) if isinstance(v, bool) else v for v in _each(_ELEMENT[name], *args)]
    raise ValueError(f"{name}: an operator this registry does not work")


def work(formula: str, rows: list[dict]) -> Decimal | None:
    """The formula's value at the last of its rows, worked exact: the figure before it is
    printed. Rows are dicts of field name to value, in the order the trades closed. None when the
    rows give no figure (none at all, a missing value at the end, or a division by zero)."""
    if not rows:
        return None
    tree = ast.parse(formula.replace("$", "F_"), mode="eval")
    return _eval(tree.body, rows, len(rows))[-1]


def entry(key: str) -> Entry:
    return next(e for e in ENTRIES if e.key == key)


NOT_YET_WRITTEN: dict[str, str] = {
    "charges-by-kind": (
        "scope/facts/charges.html::r.stepped, each kind of charge as the charges page steps it "
        "(the register's charges): its formula needs each trade's charges by kind as fields."
    ),
    "charges-stated-by-file": (
        "scope/facts/charges.html::r.stated, the charges his file states (the register's "
        "charges_stated_by_file, charges.tie_out.tie_out): read from the file, not worked over "
        "trades."
    ),
}
"""Figures the figure register listed that have no entry here yet, with why. Their sites stay on the
unwritten list until each has its formula and a hand-worked test."""


# ---------- Where a figure is written: its sites ----------

SITE = "::"
"""Between a site's path and the first argument of the ``Figure(...)`` written there."""


def _hits(pattern: str, site: str) -> bool:
    tail, sep, argument = pattern.rpartition(SITE)
    path, _, shown = site.rpartition(SITE)
    return shown == argument and (not sep or path.endswith(tail))


def matching(pattern: str, sites) -> list[str]:
    """The sites a pattern names."""
    return [s for s in sites if _hits(pattern, s)]


def keys_for(site: str) -> list[str]:
    """The entries that claim a site: none if it is unclaimed; more than one is a mistake."""
    return [e.key for e in ENTRIES if any(_hits(p, site) for p in e.sites)]
