"""Your week: the weekly review page. His week against his rules, and beside his earlier weeks.

One page for the week just closed, opened from Home's "Your week ›". Everything on it is read from
the module that counts it for its own page; nothing is worked out a second way:

- **The week and its figures** are the week card's (``week_card.build``): Monday to Friday by the
  day he closed each trade, the last such week that has ended, beside his usual week (the middle
  of his own last 8). A week still in progress is never shown.
- **His rules this week** are the Rules page's cards (``rules.your_rules`` over
  ``rules.adherence``), narrowed to the week's trading days: the days each rule was kept, broken or
  had no trades, and its trades after the line, each opening those trades on ``/rules/trades``.
- **The days he wrote in his Journal** that week (``journal.remember.written_days``), each opening
  its day.
- **Next week** is one choice: keep his rules (the same row a rule card's "Keep it" writes), change
  one (Set a rule on that rule's kind), or set another. Nothing is suggested or filled in.

No score, grade or streak, no comparison with any other trader, no "would have", and nothing is
sent to him: the page is there when he opens it.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from services.production.api import routes_rules as RR
from services.production.api import scope_map as SM
from services.production.api import week_card
from services.production.api.routes_consent import trader_today
from services.production.api.routes_identity import page, require_csrf
from services.production.db import models as m
from services.production.db.session import make_session
from services.production.journal import generate as gen
from services.production.journal import remember
from services.production.rules import adherence as A
from services.production.rules import your_rules as YR

router = APIRouter()

ROUTE = "/week"
TITLE = "Your week"


def week_days(monday: date) -> tuple[str, str]:
    """The week's first and last trading day as the Rules page keys them: Monday to Friday."""
    return monday.isoformat(), (monday + timedelta(days=4)).isoformat()


def week_cards(
    counts: Sequence[A.Count],
    monday: date,
    last_file_day: str | None,
    is_open: Callable[[date], bool | None],
    nets: Mapping[str, Decimal],
) -> list[YR.Card]:
    """Each rule that applied on a day of the week, as its Rules page card counts it, narrowed to
    the week: its days from Monday (or the day it was set) to Friday (or the day it ended, or his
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
        card = week_card.build(trips, today, rules=rules)
        monday = week_card.week_closed(today)
        view: dict = {
            "week": card,
            "monday": monday.isoformat(),
            "friday": (monday + timedelta(days=4)).isoformat(),
        }
        if card is not None:
            nets = SM.trade_nets(trips)
            last_file = max((t.trading_day for t in trips), default=None)
            cal = RR._calendar(sess, trader)
            view["rules"] = [
                {"card": c, "if_then": RR.if_then(c.rule)}
                for c in week_cards(counts, monday, last_file, cal.is_open, nets)
            ]
            view["journal_days"] = _journal_days(sess, trader, monday)
        current = _current(sess, trader)
        view["current"] = [{"if_then": RR.if_then(r), "kind": r.factor} for r in current]
    return page(request, "week.html", title=TITLE, **view)


@router.post(ROUTE + "/keep")
def keep_rules(request: Request, csrf_token: str = Form(None)):
    """Keep my rules: each rule in force keeps, as its card's "Keep it" does, on today's date."""
    if not require_csrf(request, csrf_token):
        return HTMLResponse(RR.EXPIRED, status_code=403)
    with make_session(request.app.state.engine) as sess:
        trader, away = RR._signed_in(request, sess)
        if away:
            return away
        on_day = trader_today().isoformat()
        for rule in _current(sess, trader):
            sess.add(
                m.RuleChoice(
                    trader_id=trader.id,
                    rule_id=rule.id,
                    choice=RR.KEEP,
                    on_day=on_day,
                    chosen_at=datetime.now(UTC),
                )
            )
        sess.commit()
    return RedirectResponse("/rules", status_code=303)
