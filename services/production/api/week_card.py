"""Your week: the week just closed, beside his own usual week.

One card on home from Monday. Its figures are his own: the week's trades, its result after
charges and how many of them made money, each set beside his usual week, the middle of his own
last 8 weeks. Never another trader's, no cause, no advice, and nothing is sent to him.

Decided here:

* **A week** is Monday to Friday. A trade counts in the week of the day he closed it, in the
  instrument's zone, as the calendar and the trade list's "Date closed" count it.
* **The week just closed** is the last Monday-to-Friday that has ended: on Saturday and Sunday
  it is this week, on any weekday it is last week.
* **The card shows only when his record reaches that week** (his last trade closed on or after
  its Monday). A record that stops earlier is an old file, and "no trades" would not be true of
  a week the file never covered.
* **His usual week:** the earlier weeks are the 8 before it, counted only from the week of his
  first trade, a week inside his record with no trades counting as 0. Usual trades is their
  lower middle (a count he did trade); usual result is their middle (the mean of the two middle
  ones when the count is even), in rupees. Fewer than 4 earlier weeks give no usual week.
* **Made money** is a count, "{w} of {n} trades": a week is too few trades for a rate.

Two rows come from their own modules: "Kept your rules" (rule adherence,
``rules.rule_adherence``) and the hour labelled the largest detractor (``mirror.hour_labels``,
which holds the label's words).
"""

from __future__ import annotations

import importlib
import statistics
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal

from services.production.api import formatting
from services.production.api import scope_map as SM
from services.production.mirror import hour_labels

EVERY_TRADE = "risk"
WEEKS_BACK = 8
USUAL_FROM = 4
COOKIE = "week_card_hidden"
"""Holds the Monday of the week he hid; a later week's card shows again."""

TITLE = "Your week"
UNDER = "{monday} to {friday}, beside your usual week: the middle of your last 8."
TRADES = "Trades"
RESULT = "Result after charges"
MADE = "Made money"
MADE_VALUE = "{w} of {n} trades"
USUAL = "Usual week:"
TOO_FEW = "Fewer than 4 earlier weeks, so no usual week yet."
NO_TRADES = "No trades this week."
HIDE = "Hide until next week"
KEPT_ROW = "Kept your rules"
KEPT_VALUE = "{kept} of {governed} trades"
DETRACTOR_ROW = hour_labels.LARGEST_DETRACTOR


def today() -> date:
    """The trader's day, in India."""
    return datetime.now(formatting.TRADER_ZONE).date()


def monday_of(day: date) -> date:
    return day - timedelta(days=day.weekday())


def week_closed(on: date) -> date:
    """The Monday of the last Monday-to-Friday that has ended by ``on``."""
    this = monday_of(on)
    return this if on.weekday() >= 5 else this - timedelta(days=7)


def closed_on(t) -> date:
    return t.exit_ts.date()


def week_href(monday: date, **more) -> str:
    return SM.see_all_href(EVERY_TRADE, week=monday.isoformat(), **more)


@dataclass(frozen=True)
class Extra:
    label: str
    value: str
    href: str | None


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
    extras: tuple[Extra, ...] = ()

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
    def under(self) -> str:
        return UNDER.format(
            monday=formatting.day(self.monday.isoformat()),
            friday=formatting.day(self.friday.isoformat()),
        )


def _rupees(value: Decimal) -> Decimal:
    return value.quantize(Decimal(1), rounding=ROUND_HALF_UP)


def build(trips, on: date, rules=None) -> Card | None:
    """The card for the week closed by ``on``, or None when his record does not reach it."""
    trips = list(trips)
    if not trips:
        return None
    monday = week_closed(on)
    if max(closed_on(t) for t in trips) < monday:
        return None
    by_week: dict[date, list] = defaultdict(list)
    for t in trips:
        by_week[monday_of(closed_on(t))].append(t)
    first = min(by_week)
    week = by_week.get(monday, [])
    earlier = [
        monday - timedelta(days=7 * k)
        for k in range(1, WEEKS_BACK + 1)
        if monday - timedelta(days=7 * k) >= first
    ]
    counts = [len(by_week.get(w, [])) for w in earlier]
    nets = [sum((t.net for t in by_week.get(w, [])), Decimal(0)) for w in earlier]
    enough = len(earlier) >= USUAL_FROM
    return Card(
        monday=monday,
        friday=monday + timedelta(days=4),
        trades=len(week),
        net=sum((t.net for t in week), Decimal(0)),
        made_money=sum(1 for t in week if t.net > 0),
        earlier_weeks=len(earlier),
        usual_trades=statistics.median_low(counts) if enough else None,
        usual_net=_rupees(Decimal(statistics.median(nets))) if enough else None,
        extras=tuple(_extras(week, monday, rules)),
    )


def _optional(module: str):
    """A module that joins the card once it is on main; None until then."""
    try:
        return importlib.import_module(module)
    except ImportError:
        return None


def _extras(week: list, monday: date, rules) -> list[Extra]:
    rows: list[Extra] = []
    adherence = _optional("services.production.rules.rule_adherence")
    if adherence is not None and rules and week:
        # The net each trade prints everywhere (whole days, so the week's own days suffice).
        reckoned = adherence.reckon(rules, week, SM.trade_nets(week))
        if reckoned.governed:
            rows.append(
                Extra(
                    KEPT_ROW,
                    KEPT_VALUE.format(kept=reckoned.kept, governed=reckoned.governed),
                    "/rules/kept",
                )
            )
    labels = _optional("services.production.mirror.hour_labels")
    if labels is not None and week:
        from services.production.mirror import metrics as mx

        worst = None
        for clock in mx.clocks_by_book(week):
            for hour, label in labels.hour_labels(clock.hours).items():
                if label != labels.LARGEST_DETRACTOR:
                    continue
                h = next(x for x in clock.hours if x.hour == hour)
                if worst is None or h.net < worst[1].net:
                    worst = (clock.book, h)
        if worst is not None:
            book, h = worst
            rows.append(
                Extra(
                    DETRACTOR_ROW,
                    f"{book} {h.hour:02d}:00–{h.hour + 1:02d}:00",
                    week_href(monday, book=book, hour=str(h.hour)),
                )
            )
    return rows
