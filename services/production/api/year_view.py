"""His year in review: one private page of his own trades in one calendar year.

Every line is a count or a sum over his own trades that year, each opening the trades behind
it. Nothing here compares him with anyone, gives advice or counts a streak. The page is behind
sign-in, sends noindex like every signed-in page, and has no share button, no image export and
no public address: SEBI's circular of January 2025 bars claims about returns, so his year is his
alone.

Two lines come from figures other tickets add: the max drawdown (``metrics.fall_from_peak``)
and rule adherence (``rules.rule_adherence``). Each shows only once its code exists, so this
page needs neither to be merged first.

Words here are new copy, D9-signed on the ticket.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

from services.production.api.routes_consent import trader_today
from services.production.mirror import metrics as mx  # noqa: F401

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
    "charges": "Charges",
    "months": "Months that made money",
    "best": "Best month",
    "worst": "Worst month",
    "hour": "Busiest hour",
    "drawdown": "Max drawdown (peak to trough)",
    "adherence": "Rule adherence",
}
MONTHS_LINE = "{made} of the {traded} months you traded"
HOUR_LINE = "{hour}, when you opened {count}"
RECOVER_LINE = "Time to recover: {days}"
NOT_BACK = "Not back at that peak yet"
NO_FALL = "No fall from a peak this year"
KEPT_LINE = "Kept your rules on {share} of every 100 trades"
NOT_ENOUGH = "Not enough trades yet"


def today() -> date:
    return trader_today()


def years(trips):
    return []


def of_year(trips, year):
    return []


def home_link_year(trips, on):
    return None


@dataclass(frozen=True)
class Month:
    key: str
    net: Decimal


@dataclass(frozen=True)
class Hour:
    hour: int
    trades: int


@dataclass(frozen=True)
class YearReview:
    year: int
    trades: int = 0
    net: Decimal = Decimal(0)
    charges: Decimal | None = None
    months_made: int = 0
    months_traded: int = 0
    best: Month | None = None
    worst: Month | None = None
    busiest: Hour | None = None
    drawdown: Any | None = None
    adherence: Any | None = None


def build(trips, year, charges=None, rules=None):
    return YearReview(year)


def list_href(year, **choices):
    return ""


def charges_href(year):
    return ""
