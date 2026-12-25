"""Your week: the weekly review page. His week against his rules, and beside his earlier weeks.

One page for the latest closed week in his tradebook, opened from the Journal's "Your week" card
(the founder's ruling of 25 Dec 2026: the week left Home). It wears the Journal's look: a navy hero,
"Your days" strip and cards.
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
- **His days this week**, as the Journal's "Your days" strip draws them: each weekday's same-day
  result as printed, opening its day Journal, ticked once looked back at (an answered trade, as
  the Journal tab counts it), and "Look back at" the first one he hasn't.
- **The days he wrote in his Journal** that week (``journal.remember.written_days``), each opening
  its day.
- **Earlier and later weeks** of his file (``week_card.closed_weeks``), one step each way.
- **Next week**: beside each rule in force, the rule card's own "Keep it" (the same form and
  row) and "Change it" (Set a rule on that rule's kind), and "Set a rule" once. One choice
  per rule, never one for all (founder's ruling on the review of 22 Dec). Keep it comes back
  here, and a rule he kept after the last closed week's Sunday reads "Kept for next week." in
  place of Keep it, so it is never offered twice. With no rule in force, the Rules page's first
  offer from his own trades (``routes_rules._offers``, one tap to start its 10 days) and "Or set
  your own rule".

No score, grade or streak, no comparison with any other trader, no "would have", and nothing is
sent to him: the page is there when he opens it.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Callable, Mapping, Sequence
from datetime import date, timedelta
from decimal import Decimal

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse

from services.production.api import broker_chip, week_card
from services.production.api import routes_rules as RR
from services.production.api import scope_map as SM
from services.production.api.routes_consent import trader_today
from services.production.api.routes_identity import page
from services.production.db import models as m
from services.production.db.session import make_session
from services.production.journal import fields, remember
from services.production.journal import generate as gen
from services.production.mirror import metrics as mx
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


def _day_journals(sess, trader) -> dict[str, m.Journal]:
    """His day Journals, by their day."""
    return {
        j.period_start: j
        for j in gen.newest_first(sess, trader=trader)
        if j.period_start == j.period_end
    }


def _journal_days(sess, trader, monday: date, journals: Mapping[str, m.Journal]) -> list[dict]:
    """The days of the week he wrote something in his Journal, each with its day's Journal."""
    first, last = week_days(monday)
    written = remember.written_days(sess, trader)
    return [
        {"day": day, "href": f"/journals/{journals[day].id}"}
        for day in sorted(journals)
        if first <= day <= last and day in written
    ]


def days(
    trips, monday: date, nets: dict[str, Decimal], journals: Mapping[str, m.Journal], looked
) -> list[dict]:
    """Monday to Friday as the Journal's "Your days" strip draws them: each day's same-day result
    as printed (None with no trades), its day Journal, and whether he looked back at it."""
    out = []
    for k in range(5):
        day = monday + timedelta(days=k)
        iso = day.isoformat()
        mine = [t for t in mx.same_day_trips(trips) if t.trading_day == iso]
        journal = journals.get(iso)
        out.append(
            {
                "iso": iso,
                "wd": day.strftime("%a"),
                "date": day.day,
                "net": SM.printed_sum(mine, nets) if mine else None,
                "n": len(mine),
                "href": f"/journals/{journal.id}" if journal else None,
                "looked": iso in looked,
            }
        )
    return out


def look_back(strip: list[dict]) -> dict | None:
    """The first day of the week with trades he hasn't looked back at, that has its Journal:
    its link and its button's words."""
    day = next((d for d in strip if d["n"] and not d["looked"] and d["href"]), None)
    return (
        {"href": day["href"], "label": week_card.look_back(day["wd"], day["iso"])} if day else None
    )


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
        counts, trips, imp, _fees = RR.counted(sess, trader)
        today = week_card.today()
        nets = SM.trade_nets(trips)
        want = wanted(request.query_params.get("week"))
        card = week_card.build(trips, today, nets=nets, want=want)
        current = _current(sess, trader)
        chip = broker_chip.chip_for(sess, trader)
        view: dict = {"week": card, "WW": week_card, "chip": chip.shown if chip else None}
        if card is not None:
            monday = card.monday
            weeks = week_card.closed_weeks(trips, today)
            at = weeks.index(monday)
            journals = _day_journals(sess, trader)
            given = fields.answers_by_trip(sess, trader)
            # A day looked back at: one with an answered trade on it, as the Journal tab counts.
            looked = {t.trading_day for t in trips if t.trip_id in given}
            strip = days(trips, monday, nets, journals, looked)
            last_file = max((t.trading_day for t in trips), default=None)
            cal = RR._calendar(sess, trader)
            offers = [] if current else RR._offers(request, sess, trader, trips, imp)
            view |= {
                "monday": monday.isoformat(),
                "sunday": week_days(monday)[1],
                # The weeks either side of it in his file, one step each (``?week=``).
                "earlier": week_card.step(week_card.EARLIER, weeks[at + 1])
                if at + 1 < len(weeks)
                else None,
                "later": week_card.step(week_card.LATER, weeks[at - 1]) if at > 0 else None,
                "days": strip,
                "look_back": look_back(strip),
                "rules": [
                    {"card": c, "name": c.rule.text}
                    for c in week_cards(counts, monday, last_file, cal.is_open, nets)
                ],
                "journal_days": _journal_days(sess, trader, monday, journals),
                # The Rules page's first offer that one tap starts, only with no rule in force.
                "offer": next((o for o in offers if o.get("chip") is not None), None),
            }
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
    return page(
        request,
        "week.html",
        title=TITLE,
        body_class="hs-body",
        account_chip=None,  # the broker is one line at the top, as the Journal draws it
        **view,
    )
