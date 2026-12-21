"""His year in review: one private page of his own trades in one calendar year.

Every line is a count or a sum over his own trades that year, each opening the trades behind
it. Nothing here compares him with anyone, gives advice or counts a streak. The page is behind
sign-in, sends noindex like every signed-in page, and has no share button, no image export and
no public address: SEBI's circular of January 2025 bars claims about returns, so his year is his
alone.

Two lines read figures that are on main, imported plainly: the max drawdown
(``metrics.fall_from_peak``) and rule adherence (``rules.rule_adherence``).

**Months that made money** counts his same-day trades only (``metrics.same_day_trips``), by the
day each was opened: a position held past its day is never in a month's figure, as on Your
numbers, so a held position's mark never turns a month to money made or lost.

Words here are new copy, D9-signed on the ticket.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from services.production.api import formatting
from services.production.api import scope_map as SM
from services.production.api.routes_consent import trader_today
from services.production.mirror import metrics as mx
from services.production.rules import rule_adherence

LINK_DAYS = 14
"""For the first fourteen days of a year, home links to the year just ended."""

TITLE = "Your {year}"
INTRO = "Your own trades in {year}, every one your record holds. Each line opens its trades."
HOME_LINE = "Your {year} in review is ready."
HOME_LINK = "Open your {year}"
INDEX_LINK = "Your {year} in review"
LABELS = {
    "trades": "Trades",
    "net": "Net after charges",
    "net_before": "Net before charges",
    "charges": "Charges",
    "months": "Months that made money",
    "best": "Best month",
    "worst": "Worst month",
    # Exact month words (rikk, 19 Dec; D9 on the ticket): "best" never names a losing month.
    "smallest_loss": "Smallest loss",
    "largest_loss": "Largest loss",
    "largest_gain": "Largest gain",
    "smallest_gain": "Smallest gain",
    "only": "One month traded",
    "hour": "Busiest hour",
    "drawdown": "Max drawdown (peak to trough)",
    "adherence": "Rule adherence",
}
MONTHS_LINE = "{made} of the {traded} months you traded"
MONTHS_LINE_ONE = "{made} of the {traded} month you traded"  # review of 19 Dec, D9 on the ticket
HOUR_LINE = "{hour}, when you opened {count}"
RECOVER_LINE = "Time to recover: {days}"
NOT_BACK = "Not back at that peak yet"
NO_FALL = "No fall from a peak this year"
KEPT_LINE = "Kept your rules on {share} of every 100 trades"
NOT_ENOUGH = "Not enough trades yet"


def today() -> date:
    """Today where he is. Tests replace this to move the calendar."""
    return trader_today()


def years(trips: list[mx.Trip]) -> list[int]:
    """The calendar years he has trades in, oldest first, by the day each was opened."""
    return sorted({int(t.trading_day[:4]) for t in trips})


def of_year(trips: list[mx.Trip], year: int) -> list[mx.Trip]:
    return [t for t in trips if t.trading_day.startswith(f"{year}-")]


def home_link_year(trips: list[mx.Trip], on: date) -> int | None:
    """The year home links to: the year just ended, in the first fourteen days of the next, and
    only when he traded in it. None the rest of the year."""
    if on.month != 1 or on.day > LINK_DAYS:
        return None
    last = on.year - 1
    return last if last in years(trips) else None


@dataclass(frozen=True)
class Month:
    key: str  # 2026-03
    net: Decimal


@dataclass(frozen=True)
class Hour:
    hour: int
    trades: int


@dataclass(frozen=True)
class YearReview:
    year: int
    trades: int
    net: Decimal
    charges: Decimal | None  # None when no trade's charges are known
    months_made: int
    months_traded: int
    high: Month | None  # the higher month of the pair, named by high_label
    high_label: str | None
    low: Month | None  # the lower month of the pair, named by low_label
    low_label: str | None
    only: Month | None  # set, and no pair, when he traded in one month only
    busiest: Hour | None
    drawdown: mx.PeakFall
    adherence: rule_adherence.Adherence | None  # None when he set no rules


def _months(trips: list[mx.Trip]) -> list[Month]:
    """Each month he traded, by the day each trade was opened, with its net after charges."""
    nets: dict[str, Decimal] = defaultdict(Decimal)
    for t in trips:
        nets[t.trading_day[:7]] += t.net
    return [Month(key, nets[key]) for key in sorted(nets)]


def month_pair(
    months: list[Month],
) -> tuple[Month | None, str | None, Month | None, str | None]:
    """The two months the page names, and the words for each, so that "best" never names a
    losing month. A month at exactly zero is neither a gain nor a loss.

    - Gains and losses both: best (highest net) and worst (lowest net).
    - Losses only: smallest loss (nearest zero) and largest loss; one losing month, largest only.
    - Gains only: largest gain and smallest gain; one winning month, largest only.
    - One month traded, or every month at zero: no pair.
    """
    if len(months) < 2:
        return None, None, None, None
    gains = [m for m in months if m.net > 0]
    losses = [m for m in months if m.net < 0]

    def top(ms: list[Month]) -> Month:
        return max(ms, key=lambda m: (m.net, m.key))

    def bottom(ms: list[Month]) -> Month:
        return min(ms, key=lambda m: (m.net, m.key))

    if gains and losses:
        return top(months), "best", bottom(months), "worst"
    if losses:
        if len(losses) == 1:
            return None, None, losses[0], "largest_loss"
        return top(losses), "smallest_loss", bottom(losses), "largest_loss"
    if gains:
        if len(gains) == 1:
            return gains[0], "largest_gain", None, None
        return top(gains), "largest_gain", bottom(gains), "smallest_gain"
    return None, None, None, None


def months_line(made: int, traded: int) -> str:
    """The months line, in the singular when he traded in one month."""
    return (MONTHS_LINE_ONE if traded == 1 else MONTHS_LINE).format(made=made, traded=traded)


def _busiest(trips: list[mx.Trip]) -> Hour | None:
    """The hour he opened the most trades in, by the trade's own clock; earlier hour on a tie.

    A trade from a day-level file (Dhan's Global Transactions) has its day and no time
    (``metrics.has_times``): it has no hour, so it is left out, and with no trade left there is no
    busiest hour."""
    counts = Counter(t.entry_ts.hour for t in trips if mx.has_times(t))
    if not counts:
        return None
    hour = min(counts, key=lambda h: (-counts[h], h))
    return Hour(hour, counts[hour])


def drawdown_of(trips: list[mx.Trip]) -> mx.PeakFall:
    """The year's deepest fall from a peak (``metrics.fall_from_peak``)."""
    return mx.fall_from_peak(trips)


def fall_printed(fall: mx.PeakFall) -> Decimal:
    """The fall as Home's "Biggest drop" card prints the same drop: its peak and its bottom each cut
    as every rupee figure is, the fall their difference (``formatting.printed_parts``)."""
    peak = fall.points[fall.first - 1][1] if fall.first >= 1 else Decimal(0)
    return -formatting.printed_parts([-fall.amount], start=peak)[0]


def adherence_of(rules: list | None, trips: list[mx.Trip]) -> rule_adherence.Adherence | None:
    """Rule adherence over the year (``rules.rule_adherence``); None when he set no rules."""
    if not rules:
        return None
    # Each trade at the net every page prints for it (whole days, so the year's own suffice).
    return rule_adherence.reckon(rules, trips, SM.trade_nets(trips))


def build(
    trips: list[mx.Trip],
    year: int,
    charges: Decimal | None = None,
    rules: list | None = None,
) -> YearReview:
    """His year from his trades in it. ``charges`` is the year's charges as the waterfall
    counted them; ``rules`` are the rules he set, for rule adherence."""
    mine = of_year(trips, year)
    months = _months(mine)
    high, high_label, low, low_label = month_pair(months)
    # Same-day trades only: a held position is never in the count (as on Your numbers).
    counted = _months(mx.same_day_trips(mine))
    return YearReview(
        year=year,
        trades=len(mine),
        net=sum((t.net for t in mine), Decimal(0)),
        charges=charges,
        months_made=sum(1 for m in counted if m.net > 0),
        months_traded=len(counted),
        high=high,
        high_label=high_label,
        low=low,
        low_label=low_label,
        only=months[0] if len(months) == 1 else None,
        busiest=_busiest(mine),
        drawdown=drawdown_of(mine),
        adherence=adherence_of(rules, mine),
    )


def list_href(year: int, **choices: object) -> str:
    """The full trade list, chosen to the year and any other filter (month, hour)."""
    rest = "".join(f"&{k}={v}" for k, v in choices.items())
    return f"/mirror/fact/risk/trades?year={year}{rest}"


def charges_href(year: int) -> str:
    return f"/mirror/fact/charges/trades?year={year}"


def month_label(key: str) -> str:
    """2026-03 as a trader reads it: March 2026."""
    return date.fromisoformat(f"{key}-01").strftime("%B %Y")


def hour_label(hour: int) -> str:
    return f"{hour:02d}:00"
