"""The front door and the signed-in home (handoff 5: screens 0 and 20).

Signed out, "/" is the navy door: one sentence, a button to sign up and one to the
sample, and the way back in. Signed in with a record, it is home: one story, starting with
Account progress (who he is, his three KPIs, his edge and his P&L candles), with Open Scope
and Upload new trades in its top row; then Recently, Know your numbers, Your process, What's
working, Net P&L by day of week, Your focus and What Scope found. Signed in without a record
yet, it sends the trader where landing_for says he belongs, because a home with nothing on it is
not a destination.
"""

from __future__ import annotations

from datetime import date, timedelta

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from services.production.api import (
    broker_chip,
    broker_fetch,
    charges_line,
    connect_sync,
    dhan_reach,
    door,
    formatting,
    fyers_fetch,
    groww_fetch,
    home_habits,
    home_numbers,
    home_recent,
    routes_rules,
    upstox_fetch,
    visits,
    week_card,
    zerodha_fetch,
)
from services.production.api import home_progress as HP
from services.production.api import scope_map as SM
from services.production.api.routes_consent import has_diagnosis_consent
from services.production.api.routes_identity import current_trader, landing_for, page, require_csrf
from services.production.api.routes_upload import sent_again_note
from services.production.charges import record as charge_record
from services.production.db.session import make_session
from services.production.mirror import loader
from services.production.mirror import metrics as mx

router = APIRouter()

# The landing page's browser tab says what the product does, as trading products' landing tabs
# do; every other page keeps "<page> · PlusEV Scope" (layout.html).
DOOR_TAB_TITLE = "PlusEV Scope · See what your tradebook has been hiding"


@router.get("/", response_class=HTMLResponse)
def home(request: Request):
    with make_session(request.app.state.engine) as sess:
        trader = current_trader(request, sess)
        if trader is None:
            visits.count(request, visits.DOOR, signed_out=True)
            # Any ?said= an old link carries lands here as the door (TICKET-914's answers).
            return page(
                request,
                "home.html",
                title="Scope",
                tab_title=DOOR_TAB_TITLE,
                link_card=door.card(request),
            )
        # A sync he started is still pulling his trades: Home is its Syncing page until it ends.
        watching = connect_sync.running(request, trader)
        if watching is not None:
            return RedirectResponse(connect_sync.sync_url(watching), status_code=303)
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
            note = broker_chip.landed(connected, told)
            if note is not None and connected == dhan_reach.BROKER:
                note["reach"] = dhan_reach.for_trader(sess, trader)
            request.state.connected_note = note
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
        # Your process, What's working, day of week, Your focus, What Scope found; and the Start
        # here group Your edge reads, off the same hero groups so the record is built once.
        hm = home_habits.home_context(request, sess, trader, trips, imp)
        card = hm.pop("card")
        # Account progress (the new Home's top): his ID strip, the three KPIs, Your edge (the
        # Start here finding) and the P&L candles. Home is the whole record: the card reads every
        # trade, not the report's filter, and its own chips choose a book and a timeframe.
        nets = SM.trade_nets(trips)
        chip = broker_chip.chip_for(sess, trader)
        imported = formatting.local_day(imp.created_at)
        calculated = charge_record.known(sess, imp)
        edge = HP.finding(card)
        recent = _recently_and_numbers(
            request, sess, trader, trips, imp, nets, not (imp.fees_available or calculated)
        )
        # Said once: his figures were before charges and now take off calculated ones.
        tell = charge_record.changed_by_charges(sess, trader, imp)
        response = page(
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
            missing_fields=SM.fields_missing(trips),  # TICKET-1464: its fix lines
            kpis=HP.kpis(trips),
            calc=charges_line.of(sess, imp, trips),
            charges_told=tell,
            finding=edge,
            how=HP.candles(
                trips,
                imp,
                request.query_params.get("book"),
                request.query_params.get("tf"),
                calculated=calculated,
            ),
            gross_only=not (imp.fees_available or calculated),
            # One line after each session's trades arrive: his latest complete day against his
            # rules, opening that day on Your rules.
            rules_home=routes_rules.home_line(sess, trader, trips, imp),
            # Recently (with "Your week ›", the week card's way in) and Know your numbers.
            **recent,
            hm=hm,
            # Guide me: how Scope works, opened only from its button (scope_map.home_tour).
            # Each step lights its place, or the place that holds it when that is not shown.
            tour=SM.home_tour(
                edge=edge is not None,
                focus=bool(hm["focus"] or hm["focus_opts"]),
                week=bool(recent["week_href"]),
            ),
            tour_key="home",
            tour_auto=False,
        )
        if tell:  # kept only once the page that says it is made
            charge_record.told(trader)
            sess.commit()
        return response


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
    printed nets the Recently row and the tiles read).

    Both count single trades: on a record whose days mix day-level lines (no times) with single
    trades, they count the trades with times and say how many contract-days they leave out; the
    money figures still read every closed trade."""
    from services.production.charges import waterfall

    week = _week(request, sess, trader, trips)
    entries = waterfall.load(sess, trader, imp)
    wf = waterfall.build(entries, trips)
    timed = mx.timed_trips(trips)
    if not timed:
        # A record counted in contract-days has no single trades to say a session, a batting
        # average or a best trade of: both sections wait for words of their own. Its charges
        # need none, so Home still says the one line that opens Scope's money story.
        return {
            "session": None,
            "lately": None,
            "nums": None,
            "money_line": home_numbers.money_line(trips, wf),
            "week_href": home_recent.week_href(week),
        }
    left_out = len(trips) - len(timed)
    return (
        home_recent.context(sess, trader, timed, nets, week)
        | home_numbers.context(trips, nets, wf, entries, gross_only, timed=timed)
        | {"untimed": left_out, "untimed_words": mx.untimed_words(left_out)}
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
