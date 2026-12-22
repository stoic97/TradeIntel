"""The front door and the signed-in home (handoff 5: screens 0 and 20).

Signed out, "/" is the navy door: one sentence, a button to sign up and one to the
sample, and the way back in. Signed in with a record, it is home: one story, starting with
Account progress (who he is, his three KPIs, his edge and his P&L candles), with Open Scope
and Upload new trades in its top row. Signed in without a record yet, it sends the trader
where landing_for says he belongs, because a home with nothing on it is not a destination.
"""

from __future__ import annotations

from datetime import date, timedelta

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from services.production.api import (
    broker_chip,
    broker_fetch,
    connect_sync,
    door,
    formatting,
    fyers_fetch,
    groww_fetch,
    home_numbers,
    home_recent,
    process,
    routes_challenge,
    routes_rules,
    upstox_fetch,
    week_card,
    zerodha_fetch,
)
from services.production.api import days_worth_a_look as worth
from services.production.api import home_progress as HP
from services.production.api import scope_map as SM
from services.production.api import year_view as YV
from services.production.api.routes_consent import has_diagnosis_consent
from services.production.api.routes_identity import current_trader, landing_for, page, require_csrf
from services.production.api.routes_journal import trades_of, trips_of
from services.production.api.routes_mirror import start_here
from services.production.api.routes_upload import sent_again_note
from services.production.charges import record as charge_record
from services.production.ctr.intake import outcomes
from services.production.db.session import make_session
from services.production.journal import generate as gen
from services.production.mirror import loader

router = APIRouter()

# The landing page's browser tab says what the product does, as trading products' landing tabs
# do; every other page keeps "<page> · PlusEV Scope" (layout.html).
DOOR_TAB_TITLE = "PlusEV Scope · See what your tradebook has been hiding"

DAYS_ON_HOME = 3
"""Journal rows on home; the Journal tab has the rest."""


def _period(journal) -> str:
    start, end = formatting.day(journal.period_start), formatting.day(journal.period_end)
    return start if start == end else f"{start} – {end}"


@router.get("/", response_class=HTMLResponse)
def home(request: Request):
    with make_session(request.app.state.engine) as sess:
        trader = current_trader(request, sess)
        if trader is None:
            # Any ?said= an old link carries lands here as the door (TICKET-914's answers).
            return page(
                request,
                "home.html",
                title="Scope",
                tab_title=DOOR_TAB_TITLE,
                link_card=door.card(request),
            )
        # A kept broker key: fetch his trades since the last fetch first, or ask him to
        # connect again when the broker's key has expired.
        told: dict = {}
        again = broker_fetch.on_visit(request, sess, trader, told=told)
        # Each broker connected with his own app fetches next, one per line, until one asks
        # him to sign in again.
        for app_fetch in (
            zerodha_fetch.on_visit,
            fyers_fetch.on_visit,
            groww_fetch.on_visit,
            upstox_fetch.on_visit,
        ):
            again = again or app_fetch(request, sess, trader)
        if again is not None:
            return RedirectResponse(again, status_code=303)
        connected = request.query_params.get("connected")
        if connected in connect_sync.FLOWS:
            # Step 3 ends here: home says what the sync he watched brought (this visit's own
            # fetch is too soon after it to call the broker again).
            if "fetched" not in told or connected != broker_fetch.BROKER:
                told = connect_sync.told(request, trader, connected)
            request.state.connected_note = broker_chip.landed(connected, told)
        trips, imp = loader.load_for(sess, trader)
        if not trips:
            return RedirectResponse(landing_for(sess, trader), status_code=303)
        assert imp is not None  # load_for gives trips only with the import they came from
        # Sent a file again: the note under the chip names the file his record now reads.
        note = sent_again_note(sess, trader, imp, request.query_params.get("again"))
        if note is not None:
            request.state.connected_note = note
        if not has_diagnosis_consent(sess, trader):
            return RedirectResponse("/consent", status_code=303)
        # The first of the same list the Journal tab leads with, so the two can't disagree.
        flags = worth.flags_by_day(trips, outcomes.unit_of(imp))
        named = worth.to_start_with(gen.newest_first(sess, trader=trader), flags)[:DAYS_ON_HOME]
        shown = named or gen.surface(sess, trader=trader).latest[:DAYS_ON_HOME]
        latest = []
        for journal in shown:
            covered = trips_of(sess, trader, journal)
            latest.append(
                {
                    "id": journal.id,
                    "period": _period(journal),
                    "trades": len(trades_of(covered)),
                    "net": sum(t.net for t in covered),
                    "why": " · ".join(f.label for f in flags[journal.period_start])
                    if named
                    else None,
                }
            )
        # Account progress (the new Home's top): his ID strip, the three KPIs, Your edge (the
        # Start here finding) and the P&L candles. Home is the whole record: the card reads every
        # trade, not the report's filter, and its own chips choose a book and a timeframe.
        card = start_here(request)
        nets = SM.trade_nets(trips)
        chip = broker_chip.chip_for(sess, trader)
        imported = formatting.local_day(imp.created_at)
        calculated = charge_record.known(sess, imp)
        return page(
            request,
            "home_signed_in.html",
            title="Home",
            body_class="hs-body",
            account_chip=None,  # the broker is one line in Home's own top row
            trader_name=trader.display_name,
            imp=imp,
            imported=imported,
            chip=chip.shown if chip else None,
            tid=HP.trader_id(trips),
            kpis=HP.kpis(trips, nets),
            finding=HP.finding(card),
            how=HP.candles(
                trips,
                imp,
                request.query_params.get("book"),
                request.query_params.get("tf"),
                calculated=calculated,
            ),
            gross_only=not (imp.fees_available or calculated),
            latest=latest,
            days_heading="Days worth a look" if named else "Latest Journals",
            process_preview=process.home_preview(trips),
            challenge=routes_challenge.home_card(sess, trader, trips),
            # One line after each session's trades arrive: his latest complete day against his
            # rules, opening that day on Your rules.
            rules_home=routes_rules.home_line(sess, trader, trips, imp),
            # His year in review, the first fourteen days of January.
            year_link=YV.home_link_year(trips, YV.today()),
            # Recently (with "Your week ›", the week card's way in) and Know your numbers.
            **_recently_and_numbers(
                request, sess, trader, trips, imp, nets, not (imp.fees_available or calculated)
            ),
            # Guide me: how Scope works, opened only from its button (scope_map.home_tour).
            tour=SM.home_tour(),
            tour_key="home",
            tour_auto=False,
        )


def _week(request: Request, sess, trader, trips):
    """Your week: None when his record does not reach the week just closed, or he
    hid this week's card."""
    from services.production.api.routes_rules import _rules

    card = week_card.build(trips, week_card.today(), rules=_rules(sess, trader))
    if card is None or request.cookies.get(week_card.COOKIE) == card.monday.isoformat():
        return None
    return card


def _recently_and_numbers(request: Request, sess, trader, trips, imp, nets, gross_only) -> dict:
    """Home's Recently row and Know your numbers, on every trade as printed (``nets``, the same
    printed nets Account progress reads)."""
    from services.production.charges import waterfall

    week = _week(request, sess, trader, trips)
    if not outcomes.unit_of(imp).single_trades:
        # A record counted in contract-days has no single trades to say a session, a batting
        # average or a best trade of: both sections wait for words of their own.
        return {
            "session": None,
            "lately": None,
            "nums": None,
            "week_href": home_recent.week_href(week),
        }
    entries = waterfall.load(sess, trader, imp)
    return home_recent.context(sess, trader, trips, nets, week) | home_numbers.context(
        trips, nets, waterfall.build(entries, trips), entries, gross_only
    )


@router.post("/home/week/hide")
def hide_week(request: Request, week: str = Form(""), csrf_token: str = Form(None)):
    """Hide this week's card until the next week closes. A cookie holds the week's Monday; no
    table, nothing kept about him."""
    from services.production.api.routes_rules import EXPIRED

    if not require_csrf(request, csrf_token):
        return HTMLResponse(EXPIRED, status_code=403)
    response = RedirectResponse("/", status_code=303)
    try:
        monday = date.fromisoformat(week)
    except ValueError:
        return response
    response.set_cookie(
        week_card.COOKIE,
        monday.isoformat(),
        max_age=int(timedelta(days=8).total_seconds()),
        httponly=True,
        samesite="lax",
        secure=request.url.scheme == "https",
    )
    return response
