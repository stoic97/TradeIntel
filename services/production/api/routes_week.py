"""Your week: the weekly review page. His week against his rules, and beside his earlier weeks.

One page for the latest closed week in his tradebook, opened from Home's "Your week ›".
Everything on it is read from the module that counts it for its own page; nothing is worked out a
second way:

- **The week and its figures** are the week card's (``week_card.build``): Monday to Friday, his
  same-day trades by trading day, the latest such week in his file that has ended, beside his
  usual week (the middle of his last 8 weeks with trades). Never today's calendar week; a week
  still in progress is never shown. ``?week=`` (a Monday) opens an earlier closed week with
  trades; any other value opens the latest.
- **His rules this week** are the Rules page's cards (``rules.your_rules`` over
  ``rules.adherence``), each by its one name, narrowed to the week's trading days, Monday to
  Sunday: the days each rule was kept, broken or
  had no trades, and its trades after the line, each opening those trades on ``/rules/trades``.
- **The days he wrote in his Journal** that week (``journal.remember.written_days``), each opening
  its day.
- **Next week**: beside each rule in force, the rule card's own "Keep it" (the same form and
  row) and "Change it" (Set a rule on that rule's kind), and "Set a rule" once. One choice
  per rule, never one for all (founder's ruling on the review of 22 Dec). Keep it comes back
  here, and a rule he kept after the week's Sunday reads "Kept for next week." in place of
  Keep it, so it is never offered twice. Nothing is suggested or filled in.

No score, grade or streak, no comparison with any other trader, no "would have", and nothing is
sent to him: the page is there when he opens it.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Callable, Mapping, Sequence
from datetime import date
from decimal import Decimal

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse

from services.production.api import routes_rules as RR
from services.production.api import scope_map as SM
from services.production.api import week_card
from services.production.api.routes_consent import trader_today
from services.production.api.routes_identity import page
from services.production.db.session import make_session
from services.production.journal import generate as gen
from services.production.journal import remember
from services.production.rules import adherence as A
from services.production.rules import your_rules as YR

router = APIRouter()

ROUTE = "/week"
TITLE = "Your week"


def week_days(monday: date) -> tuple[str, str]:
    """The week's first and last day as the Rules page keys them: Monday to Sunday."""
    return RR.week_of(monday.isoformat())


def week_cards(
    counts: Sequence[A.Count],
    monday: date,
    last_file_day: str | None,
    is_open: Callable[[date], bool | None],
    nets: Mapping[str, Decimal],
) -> list[YR.Card]:
    """Each rule that applied on a day of the week, as its Rules page card counts it, narrowed to
    the week: its days from Monday (or the day it was set) to Sunday (or the day it ended, or his
    file's last day), and only the trades it governed on those days."""
    first, last = week_days(monday)
    out = []
    for c in sorted(counts, key=lambda c: YR.order(c.rule)):
        end = RR._last_day(c.rule, c.replaced_at, last_file_day)
        start, stop = max(first, c.rule.applies_from), min(last, end) if end else None
        if stop is None or start > stop:
            continue
        mine = tuple(ch for ch in c.trades if start <= ch.trading_day <= stop)
        days = YR.trading_days(start, stop, is_open)
        out.append(YR.card(dataclasses.replace(c, trades=mine), days, nets))
    return out


def _journal_days(sess, trader, monday: date) -> list[dict]:
    """The days of the week he wrote something in his Journal, each with its day's Journal."""
    first, last = week_days(monday)
    written = remember.written_days(sess, trader)
    return [
        {"day": j.period_start, "href": f"/journals/{j.id}"}
        for j in sorted(gen.newest_first(sess, trader=trader), key=lambda j: j.period_start)
        if j.period_start == j.period_end
        and first <= j.period_start <= last
        and j.period_start in written
    ]


def kept_after(kept_on: Mapping[int, str], rule_id: int, sunday: str) -> bool:
    """Whether he chose to keep the rule on a day after the closed week's Sunday: a keep for next
    week. A keep on that Sunday or before was about an earlier week."""
    return kept_on.get(rule_id, "") > sunday


def wanted(value: str | None) -> date | None:
    """The Monday ``?week=`` asks for, or None when it is not a date."""
    try:
        return date.fromisoformat(value or "")
    except ValueError:
        return None


def _current(sess, trader) -> list[A.Rule]:
    """His rules in force now, as the Rules page's cards hold them: not ended, not replaced."""
    rules = RR._rules(sess, trader)
    return YR.in_force(rules, trader_today().isoformat())


@router.get(ROUTE, response_class=HTMLResponse)
def your_week(request: Request):
    with make_session(request.app.state.engine) as sess:
        trader, away = RR._signed_in(request, sess)
        if away:
            return away
        counts, trips, _imp, _fees = RR.counted(sess, trader)
        rules = [c.rule for c in counts]
        today = week_card.today()
        nets = SM.trade_nets(trips)
        want = wanted(request.query_params.get("week"))
        card = week_card.build(trips, today, rules=rules, nets=nets, want=want)
        view: dict = {"week": card}
        if card is not None:
            monday = card.monday
            weeks = week_card.closed_weeks(trips, today)
            at = weeks.index(monday)
            view |= {
                "monday": monday.isoformat(),
                "friday": card.friday.isoformat(),
                "sunday": week_days(monday)[1],
                # The weeks either side of it in his file, for stepping (``?week=``).
                "earlier": weeks[at + 1] if at + 1 < len(weeks) else None,
                "later": weeks[at - 1] if at > 0 else None,
            }
            last_file = max((t.trading_day for t in trips), default=None)
            cal = RR._calendar(sess, trader)
            view["rules"] = [
                {"card": c, "name": c.rule.text}
                for c in week_cards(counts, monday, last_file, cal.is_open, nets)
            ]
            view["journal_days"] = _journal_days(sess, trader, monday)
        current = _current(sess, trader)
        closed_sunday = week_days(week_card.week_closed(today))[1]
        kept_on = RR._kept_on(sess, trader)
        view["current"] = [
            {
                "id": r.id,
                "name": r.text,
                "kind": r.factor,
                # "Next week" is the calendar's coming week whichever week of his file is
                # shown: a keep counts for it once chosen after the last closed Sunday.
                "kept": kept_after(kept_on, r.id, closed_sunday),
            }
            for r in current
        ]
    return page(request, "week.html", title=TITLE, **view)
