"""Your week: the latest closed week in his tradebook, beside his own usual week.

Its figures are his own: the week's trades, its result after charges and how many of them made
money, each set beside his usual week, the middle of his own last 8 weeks with trades. Never
another trader's, no cause, no advice, and nothing is sent to him.

Decided here (the founder's ruling on the UAT of Your week, 25 Dec 2026, and its amendments):

* **A week** is Monday to Friday. Only same-day trades count (``mx.same_day_trips``), each in the
  week of its trading day, as Your last session, Home and Your process count them. A position
  held past the day is in no week's figures; the week it opened in says so in one line, in
  Your process's words (``formatting.held_not_counted``).
* **The week shown** is read from his tradebook, never from today's calendar week: the latest
  Monday-to-Friday with a same-day trade in his file that has ended by today. Only the newest
  week of a file still being traded waits until it ends. ``want`` opens an earlier closed week
  with trades; any other date falls back to the latest.
* **His usual week** is the middle of his last 8 weeks before it that have trades in the file.
  Weeks with no trades between them are skipped, not counted as zero. Usual trades and usual
  made money are their lower middle (a count he did reach); usual result is their middle (the
  mean of the two middle ones when the count is even), in whole rupees. Fewer than 4 such weeks
  give no usual week.
* **Each result is the sum of its trades as printed** (``scope_map.trade_nets`` over the whole
  record), so the week equals its days to the rupee.
* **Made money** is a count, "{w} of {n} trades": a week is too few trades for a rate. It
  counts the trades its link's Winners list holds (``mx.Trip.is_win``), the rule every Winners
  link reads, so the figure and the list it opens never differ.

It opens from the Journal (its "Your week" card), not from Home (the founder's ruling of 25 Dec
2026). The words below are D9-signed on that ruling's ticket; the templates read them from here.
"""

from __future__ import annotations

import statistics
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal

from services.production.api import formatting
from services.production.api import scope_map as SM
from services.production.mirror import metrics as mx

EVERY_TRADE = "risk"
WEEKS_BACK = 8
USUAL_FROM = 4

# ---------- The words (D9-signed by the founder, 25 Dec 2026) ----------

TITLE = "Your week"
UNDER = "{monday} to {friday}, beside your usual week: the middle of your last {n}."
DATES = "{monday} to {friday}"
TRADES = "Trades"
RESULT = "Result after charges"
MADE = "Made money"
MADE_VALUE = "{w} of {n} trades"
USUAL = "Usual week:"
HERO = "The week, beside your usual week"
BASIS = "Your usual week is the middle of your last {n} weeks with trades. Same-day trades only."
TOO_FEW = "Fewer than 4 earlier weeks with trades, so no usual week yet."
EARLIER = "‹ Week of {date}"
LATER = "Week of {date} ›"
NO_EARLIER = "‹ Earlier"
NO_LATER = "Latest ›"
DAYS = "Your days this week"
DAYS_KEY = "✓ looked back · — no trades that day"
LOOK_BACK = "Look back at {weekday} {date} ›"
NO_JOURNAL = "Nothing written in your Journal this week."
WROTE_ON = "You wrote in your Journal on"
SET_ONE = "Set one and your next week shows each day you kept it."
START = "Start 10 days with this ›"  # the Rules page's own words (rules/_hero.html)
OWN_RULE = "Or set your own rule ›"
WHY = (
    "The latest week of same-day trades in your file. After it, your file has only {n} "
    "position(s) held past the day, not counted here."
)
OPEN = "Open your week ›"
BACK = "‹ Your Journal"
NONE_YET = "Your week shows once your tradebook has a full week of trades."


def step(words: str, monday: date) -> dict[str, str]:
    """A step to another week of his file: its link (``?week=``) and its words."""
    return {
        "href": f"/week?week={monday.isoformat()}",
        "label": words.format(date=formatting.day(monday.isoformat())),
    }


def look_back(weekday: str, day: str) -> str:
    """The look-back button's words for one day ("Mon", "2026-07-13")."""
    return LOOK_BACK.format(weekday=weekday, date=formatting.day(day))


def parts(sentence: str, n: int) -> tuple[str, str]:
    """The sentence's words before and after its count, so a page can mark the count as a
    figure. The words are the signed ones for any count ("position(s)", as signed)."""
    before, _, after = sentence.partition("{n}")
    return before, after


def today() -> date:
    """The trader's day, in India."""
    return datetime.now(formatting.TRADER_ZONE).date()


def monday_of(day: date) -> date:
    return day - timedelta(days=day.weekday())


def week_closed(on: date) -> date:
    """The Monday of the last Monday-to-Friday that has ended by ``on``."""
    this = monday_of(on)
    return this if on.weekday() >= 5 else this - timedelta(days=7)


def day_of(t) -> date:
    """The day a trade counts on: its trading day."""
    return date.fromisoformat(t.trading_day)


def week_href(monday: date, **more) -> str:
    """The week's same-day trades on the trade list: for those, the week they closed in is the
    week of their trading day."""
    return SM.see_all_href(EVERY_TRADE, week=monday.isoformat(), same_day="yes", **more)


def closed_weeks(trips, on: date) -> list[date]:
    """The Monday of every Monday-to-Friday in his file with a same-day trade that has ended by
    ``on``, newest first."""
    closed = week_closed(on)
    weeks = {monday_of(day_of(t)) for t in trips if t.closed_same_day}
    return sorted((w for w in weeks if w <= closed), reverse=True)


@dataclass(frozen=True)
class Card:
    monday: date
    friday: date
    trades: int
    net: Decimal
    made_money: int
    earlier_weeks: int
    usual_trades: int | None
    usual_net: Decimal | None
    usual_made: int | None = None
    held: int = 0
    """Positions held past the day that opened in this week: in no week's figures."""
    held_after: int = 0
    """Positions held past the day that opened after this week."""
    same_day_after: int = 0
    """Same-day trades after this week, in a week still open or one not shown."""
    latest: bool = True
    """Whether this is the latest closed week with trades in his file."""

    @property
    def trades_href(self) -> str:
        return week_href(self.monday)

    @property
    def net_href(self) -> str:
        return self.trades_href

    @property
    def made_money_href(self) -> str:
        return week_href(self.monday, result="winners")

    @property
    def why(self) -> bool:
        """Whether to say why the latest week is older than his file: after it, his file has
        only positions held past the day."""
        return self.latest and self.held_after > 0 and not self.same_day_after

    @property
    def dates(self) -> str:
        """Its Monday to its Friday: "13 Jul 2026 to 17 Jul 2026"."""
        return DATES.format(
            monday=formatting.day(self.monday.isoformat()),
            friday=formatting.day(self.friday.isoformat()),
        )

    @property
    def under(self) -> str:
        """The card's line: the weeks its middle is of (at most 8), or only its dates below the
        usual week's floor, where there is no middle."""
        if self.earlier_weeks < USUAL_FROM:
            return self.dates
        return UNDER.format(
            monday=formatting.day(self.monday.isoformat()),
            friday=formatting.day(self.friday.isoformat()),
            n=self.earlier_weeks,
        )


def _rupees(value: Decimal) -> Decimal:
    return value.quantize(Decimal(1), rounding=ROUND_HALF_UP)


def build(trips, on: date, nets=None, want: date | None = None) -> Card | None:
    """The card for his tradebook's latest week closed by ``on`` (or ``want``, when it is an
    earlier closed week with trades), or None when his file has no such week. ``nets`` are the
    printed nets of his whole record (``SM.trade_nets``), worked out here when not given."""
    trips = list(trips)
    weeks = closed_weeks(trips, on)
    if not weeks:
        return None
    monday = want if want in weeks else weeks[0]
    printed = nets if nets is not None else SM.trade_nets(trips)
    by_week: dict[date, list] = defaultdict(list)
    for t in mx.same_day_trips(trips):
        by_week[monday_of(day_of(t))].append(t)
    friday = monday + timedelta(days=4)
    week = by_week[monday]
    earlier = sorted((w for w in by_week if w < monday), reverse=True)[:WEEKS_BACK]
    counts = [len(by_week[w]) for w in earlier]
    week_nets = [SM.printed_sum(by_week[w], printed) for w in earlier]
    made = [_made(by_week[w]) for w in earlier]
    enough = len(earlier) >= USUAL_FROM
    held = [t for t in trips if not t.closed_same_day]
    return Card(
        monday=monday,
        friday=friday,
        trades=len(week),
        net=SM.printed_sum(week, printed),
        made_money=_made(week),
        earlier_weeks=len(earlier),
        usual_trades=statistics.median_low(counts) if enough else None,
        usual_net=_rupees(Decimal(statistics.median(week_nets))) if enough else None,
        usual_made=statistics.median_low(made) if enough else None,
        held=sum(1 for t in held if monday <= day_of(t) <= friday),
        held_after=sum(1 for t in held if day_of(t) > friday),
        same_day_after=sum(1 for t in mx.same_day_trips(trips) if day_of(t) > friday),
        latest=monday == weeks[0],
    )


def _made(week: list) -> int:
    """The trades the Winners list its link opens holds: ``mx.Trip.is_win``, the one rule every
    Winners link reads, so a +₹0.40 trade that prints ₹0 is counted here as it is listed there."""
    return sum(1 for t in week if t.is_win)
