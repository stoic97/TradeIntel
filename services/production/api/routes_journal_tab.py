"""/journals: the Journal tab, one story (rikk's preview rounds of 22 Dec 2026).

Traders journal after the trade, by tap. The tab turns those taps into what only they can show,
and never repeats Home or Scope:

1. The hero, in Home's blue: his tracker (journal/tracker.py: "Ended at your stop or target",
   "Remembered why"), and beside it the next day he hasn't looked back at, its first question
   right here.
   A tap posts to the day page's own routes (/field, /day-answer, /wtp), which land on that day
   with its next question; it is a plain form, so it works with JavaScript off.
2. "Your week" (the latest closed week in his file beside his usual week, ``week_card.build``,
   opening /week) beside "Your days" (his last five day Journals).
3. "Days worth a look" as its own card; beside it, once the tracker shows, "How your trades
   ended" (the tracker's split and what he called his trades). While it is locked the hero above
   already says what it waits for, so the card is not drawn twice.

Every figure is read through the module that already decides it: the tracker from
``tracker.count``, a day's net from ``mx.daily_series``, the days worth a look from
``days_worth_a_look.to_start_with``, the question from the day page's own context
(``routes_journal.day_context``). Nothing here is stored but the leaving card's shown mark.
"""

from __future__ import annotations

import logging
from datetime import date

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse

from services.production.api import broker_chip, week_card
from services.production.api import days_worth_a_look as worth
from services.production.api import routes_journal as RJ
from services.production.api.routes_identity import page
from services.production.db.session import make_session
from services.production.journal import fields, leaving, tracker
from services.production.journal import generate as gen
from services.production.mirror import metrics as mx

router = APIRouter()
log = logging.getLogger(__name__)

DAYS_SHOWN = 5
"""His last day Journals under "Your days"."""

LOOKED_AT_FOR_A_QUESTION = 5
"""Days not looked back at, newest first, read for one with a question still open."""


def steps(context: dict) -> list[dict]:
    """A day's taps in the day page's own order (the pay question, the day question, then the
    cards), read from the day page's context. ``done``: answered already."""
    out: list[dict] = []
    if context["ask_wtp"]:
        out.append({"kind": "wtp", "text": context["wtp_question"], "done": False})
    for q in context["day_questions"]:
        out.append(
            {"kind": "day", "key": q.key, "text": q.text, "done": q.key in context["day_latest"]}
        )
    for row in [*context["rows"], *context["rest_rows"]]:
        for name in context["cards"][row["trip_id"]]["asks"]:
            question, choices = context["choice_prompts"][name]
            out.append(
                {
                    "kind": "card",
                    "name": name,
                    "trip_id": row["trip_id"],
                    "text": question,
                    "choices": choices,
                    "trade": row["trade"],
                    "done": context["answers"][row["trip_id"]][name] is not None,
                }
            )
    return out


def _next_question(request: Request, due: list) -> dict | None:
    """The first open question on the newest day he hasn't looked back at that has one."""
    for journal in due[:LOOKED_AT_FOR_A_QUESTION]:
        try:
            context = RJ.day_context(request, journal.id)
        except Exception:  # one day his page can't read must not take the tab down
            log.exception("journal tab: day %s could not be read for its question", journal.id)
            continue
        if context.get("template") not in ("journal.html", "journal_day.html"):
            continue
        day_steps = steps(context)
        at = next((i for i, step in enumerate(day_steps) if not step["done"]), None)
        if at is not None:
            return {"step": day_steps[at], "n": at + 1, "of": len(day_steps), "j": journal}
    return None


@router.get("/journals", response_class=HTMLResponse)
def journal_tab(request: Request):
    with make_session(request.app.state.engine) as sess:
        trader, elsewhere = RJ._gate(request, sess)
        if elsewhere is not None:
            return elsewhere
        record = RJ._record(sess, trader)
        given = fields.answers_by_trip(sess, trader)
        newest = gen.newest_first(sess, trader=trader)
        flags = worth.flags_by_day(record, RJ._unit(sess, trader))
        chip = broker_chip.chip_for(sess, trader)
        # The leaving card (B7): once, ever. Drawing it is what marks it shown.
        card = leaving.due(sess, trader, production=request.app.state.settings.production)
        if card:
            leaving.mark_shown(sess, trader)
            sess.commit()

    day_journals = [j for j in newest if j.period_start == j.period_end]
    # A day looked back at: one with an answered trade on it (as tracker.count reads it).
    looked = {t.trading_day for t in record if t.trip_id in given}
    due = [j for j in day_journals if j.period_start not in looked]
    tonight = _next_question(request, due)
    next_day = tonight["j"] if tonight else (due[0] if due else None)

    nets = {d.trading_day: d.net for d in mx.daily_series(record)}
    week = [
        {
            "j": j,
            "wd": date.fromisoformat(j.period_start).strftime("%a"),
            "date": date.fromisoformat(j.period_start).day,
            "net": nets.get(j.period_start),
            "looked": j.period_start in looked,
            "due": next_day is not None and j.id == next_day.id,
        }
        for j in sorted(day_journals[:DAYS_SHOWN], key=lambda j: j.period_start)
    ]
    worth_rows = [
        {
            "j": j,
            "why": " · ".join(f.label for f in flags.get(j.period_start, [])),
            "net": nets.get(j.period_start),
            "looked": j.period_start in looked,
        }
        for j in worth.to_start_with(newest, flags)
    ]
    counted = tracker.count(record, given)
    # Your week: the latest closed week in his file, opening /week (it left Home, 25 Dec 2026).
    your_week = week_card.build(record, week_card.today())
    return page(
        request,
        "journals.html",
        title="Your Journal",
        body_class="hs-body",
        account_chip=None,  # the broker is one line at the top, as Home's top row draws it
        chip=chip.shown if chip else None,
        T=counted,
        unlock={
            "answered": tracker.SHOWS_FROM - counted.plan.need,
            "of": tracker.SHOWS_FROM,
            "width": (tracker.SHOWS_FROM - counted.plan.need) * 100 // tracker.SHOWS_FROM,
        },
        TW=tracker,
        tonight=tonight,
        week=week,
        your_week=your_week,
        WW=week_card,
        worth_rows=worth_rows,
        looked_worth=sum(1 for r in worth_rows if r["looked"]),
        has_journals=bool(newest),
        leaving_card=leaving if card else None,
    )
