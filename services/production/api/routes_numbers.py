"""Your numbers (TICKET-988), at /numbers: his scoreboard, and his trades by the day he closed
them, by days left to expiry and by book. Read from the report's own record, under the report's
year and book filter, so it says what the report says. Nothing is computed here (numbers.build)."""

from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse

from services.production.api import numbers as N
from services.production.api.routes_budget import _history, _latest_capital
from services.production.api.routes_identity import page
from services.production.api.routes_mirror import load_record
from services.production.charges import record as charge_record
from services.production.db import models as m
from services.production.db.session import make_session
from services.production.mirror import loader

router = APIRouter()


@router.get("/numbers", response_class=HTMLResponse)
def your_numbers(request: Request):
    early, record = load_record(request)
    if early is not None:
        return early
    trips, imp, _context = record
    with make_session(request.app.state.engine) as sess:
        expiries = loader.expiries_for(sess, imp)
        known = charge_record.known(sess, imp)
        # The capital the record's owner declared last on /budget (TICKET-907), read as /budget
        # reads it: the latest declaration with a capital amount (TICKET-1159).
        owner = sess.get(m.Trader, imp.trader_id)
        capital = _latest_capital(_history(sess, owner)) if owner is not None else None
    view = N.build(trips, expiries, gross=not known, capital=capital)
    chosen = getattr(request.state, "report_filter", None) or {}
    year_chosen = any(p["current"] and p["label"].isdigit() for p in chosen.get("periods", []))
    view["calendar"] = N.calendar(
        trips,
        show_all=request.query_params.get("months") == "all",
        year_chosen=year_chosen,
        expiries=expiries,
    )
    view["when"] = N.when(
        trips, expiries, days=request.query_params.get("days", "all"), has_expiry=view["has_expiry"]
    )
    # The last 20 trading days beside the days before, read from the whole file (the sample is
    # never filtered and has no history set): the card is the same whatever period is chosen.
    chosen_report = getattr(request.state, "report_chosen", None)
    view["window_card"] = N.window_card(
        getattr(request.state, "history", None) or [],
        chosen_report.book if chosen_report is not None else None,
    )
    view["worst_books"] = N.worst_books(trips)
    view["day_trades"] = N.day_trades(trips)
    view["first_half_hour"] = N.first_half_hour(trips)
    view["overnight"] = N.overnight(trips)
    return page(request, "numbers.html", title="Your numbers", imp=imp, **view)
