"""Step 3, Sync & review: after a connect, Scope syncs his trades while a checklist ticks, then
shows his review. And step 2's Authorize card, for a broker he signs in to on its own site.

**The registry.** ``FLOWS`` holds, per broker that connects, the run that syncs it and, for a
broker he signs in to on its own site (OAuth), where that sign-in starts (``connect_sign_in``).
Every broker that connects is here: Dhan and Groww by token; Zerodha, Upstox and Fyers by their
sign-in, each of whose routes calls three helpers:

* its connect button (and "sign in again") sends him to ``authorize_url(key)``: the Authorize
  card, which takes him on to the broker's sign-in page (``Flow.login_url``);
* its callback answers a refusal with ``said_no(request, key, status)``, a sign-in it can't match
  to this session with ``sign_in_lost(request, key)``, and a kept key with
  ``signed_in(request, trader, key)``, which starts the sync and goes to the Syncing page.

A token broker's connect calls ``signed_in`` once the key is kept, as Dhan's does.

**How the sync runs.** The Syncing page starts the broker's run as a background task of its own
response, so no request waits on the broker: the page is drawn at once, the run carries on after
it is sent (for as long as the broker's own budget lets it), and the page asks how far it has
got. One run at a time per connection, as for every fetch (``broker_connection.claim_fetch``).
How far it has got is kept in the app's memory, per trader and broker, because Scope runs as one
process (deploy/scope.service): after a restart nothing is in memory, and the page sends him to
the Connect tab, where the connection says what it has; his next visit fetches as usual.

With a script, htmx asks ``/sync/status`` every second and swaps the card; without one, the page
reloads itself. Either way the page that finds the run over decides where he goes: his review
(``landing_for``: home, or "What we read" when the record needs him), after a one-time prompt for
his tradebook where the broker gives an app only the day's trades (``ConnectGuide.today_only``);
or one of the four error cards, each with what to do next.

Every sentence here is new, D9-requested on the ticket that brought step 3.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from dataclasses import dataclass, field

from fastapi import APIRouter, BackgroundTasks, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from services.production.api import broker_fetch as bf
from services.production.api import (
    connect_guides,
    connect_sign_in,
    fyers_fetch,
    groww_fetch,
    upstox_fetch,
    zerodha_fetch,
)
from services.production.api.brokers import BY_KEY
from services.production.api.routes_consent import has_diagnosis_consent
from services.production.api.routes_identity import (
    current_trader,
    landing_for,
    page,
    require_csrf,
)
from services.production.db import models as m
from services.production.db.session import make_session

logger = logging.getLogger(__name__)

router = APIRouter()

Run = Callable[[Request, Session, m.Trader, bf.Progress], tuple[str, bf.Came | None]]
"""A broker's sync: the run's word (``broker_fetch.DONE`` and the rest) and what it brought."""
LoginUrl = Callable[[Request, Session, m.Trader], str | None]
"""An OAuth broker's sign-in page for him, with the state only his session makes; None when
Scope no longer holds what the sign-in needs (his app was forgotten)."""


@dataclass(frozen=True)
class Flow:
    key: str
    run: Run
    reconnect: str
    """Where a key the broker turned down sends him: the Connect tab, to connect again."""
    login_url: LoginUrl | None = None


FLOWS: dict[str, Flow] = {
    bf.BROKER: Flow(bf.BROKER, bf.sync, reconnect=bf.RECONNECT),
    groww_fetch.BROKER: Flow(groww_fetch.BROKER, groww_fetch.sync, reconnect=groww_fetch.RECONNECT),
    **{
        f.BROKER: Flow(
            f.BROKER, f.sync, reconnect=f.RECONNECT, login_url=connect_sign_in.login_url(f.BROKER)
        )
        for f in (zerodha_fetch, upstox_fetch, fyers_fetch)
    },
}

STEP_AUTHORIZE, STEP_SYNC = 2, 3
POLL_SECONDS = 1
REFRESH_SECONDS = 2
"""Without a script the Syncing page reloads itself this often."""
ASKED_COOKIE = "scope_tradebook_asked"
"""The brokers whose tradebook prompt he has seen, so it is shown once."""

# ---------- words (new, D9 requested on the ticket) ----------

BADGE_AUTHORIZE = "Authorize"
BADGE_SYNC = "Syncing"
BADGE_DONE = "Review"
BADGE_STOPPED = "Stopped"

AUTH_TITLE = "Sending you to {name}"
AUTH_LEAD = (
    "On {whose} own site you give Scope read-only access, and {name} sends you straight back here."
)
AUTH_PILL = "You sign in on {whose} own site. Scope never sees your password."
AUTH_WAIT = "Waiting for {name}…"
AUTH_RETRY = "Taking a while? Open {name} again"
OTHER_BROKER = "Use another broker"

SYNC_TITLE = "Syncing from {name}"
SYNC_LEAD = (
    "{name} sends each fill on its own. Scope pairs them into whole trades, entry to exit, and "
    "builds your review from those."
)
CHECKLIST = (
    (bf.OPENED, "Checking read-only access", "{name}, your trades only"),
    (bf.PULLED, "Pulling your trades", ""),
    (bf.PAIRED, "Pairing fills into trades", ""),
    (bf.BUILT, "Building your review", ""),
)
SAID = {"done": "done", "now": "in progress", "waiting": "waiting"}
SO_FAR = "{n} fills so far"
"""Under "Pulling your trades" while it is in progress, after each page the broker sends."""
LEAVE = "You can leave this page. The sync carries on, and your review is on Home when it's done."

PROMPT_TITLE = "Add your earlier {name} trades"
PROMPT_LEAD = (
    "{name} gives apps only the current day's trades. Your earlier days come from your {name} "
    "tradebook, and one upload is enough."
)
UPLOAD = "Upload tradebook"
NOT_NOW = "Not now"

SAID_NO_TITLE = "{name} said no"
SAID_NO = (
    '{name} turned down the sign-in and answered "{status}", so Scope has no access. Connect '
    "again; if {name} says no again, check your app's key and secret."
)
LOST_TITLE = "This sign-in was lost"
LOST = (
    "Scope couldn't match {name}'s answer to a sign-in started here, so it kept no access. Open "
    "the Connect tab and connect again."
)
NO_TRADES_TITLE = "{name} sent no trades"
NO_TRADES = (
    "{name} answered, but it had no trades for the days Scope asked about. If you have traded "
    "there, upload your {name} tradebook instead."
)
NOT_PULLED_TITLE = "The sync couldn't pull your trades"
NOT_PULLED = (
    "Scope couldn't bring in your trades from {name} just now. Your connection and your record "
    "are as they were. Try again in a minute."
)
CONNECT_AGAIN = "Connect {name} again"
TRY_AGAIN = "Try again"
MAX_STATUS = 40
"""A broker's status word is shown as it came, cut to this length."""


# ---------- where things are ----------


def authorize_url(key: str) -> str:
    return f"/connect/{key}/authorize"


def sync_url(key: str) -> str:
    return f"/connect/{key}/sync"


def _upload_url(key: str) -> str:
    return f"/upload?broker={key}&mode=upload"


def _name(key: str) -> str:
    return BY_KEY[key].name


# ---------- the run, and how far it has got ----------


@dataclass
class Sync:
    parts: list[str] = field(default_factory=list)
    fills: int = 0
    """How many fills have come so far, page by page (``broker_fetch.pulling``)."""
    started: bool = False
    outcome: str | None = None
    came: bf.Came | None = None


_LOCK = threading.Lock()
"""Guards every sync's state: the page's request and the run's task read and write it."""


def _syncs(request: Request) -> dict[tuple[int, str], Sync]:
    state = request.app.state
    with _LOCK:
        if not hasattr(state, "connect_syncs"):
            state.connect_syncs = {}
        return state.connect_syncs


def begin(request: Request, trader: m.Trader, key: str) -> None:
    """A connect or reconnect has kept his key: the Syncing page runs a fresh sync."""
    syncs = _syncs(request)
    with _LOCK:
        syncs[(trader.id, key)] = Sync()


def told(request: Request, trader: m.Trader, key: str) -> dict:
    """What the last sync brought, in the shape home's connected note reads; {} when none."""
    syncs = _syncs(request)
    with _LOCK:
        state = syncs.get((trader.id, key))
        came = state.came if state is not None and state.outcome == bf.DONE else None
    return {"fetched": came} if came is not None else {}


def running(request: Request, trader: m.Trader) -> str | None:
    """The broker whose sync for him has started and is not over, if one is: Home shows its
    Syncing page rather than a record still being written."""
    syncs = _syncs(request)
    with _LOCK:
        for (trader_id, key), state in syncs.items():
            if trader_id == trader.id and state.started and state.outcome is None:
                return key
    return None


def _work(request: Request, trader_id: int, key: str) -> None:
    """The run itself, after the page's response is sent. It never raises: whatever goes wrong
    is the run's FAILED word, logged by its kind only."""
    state = _syncs(request)[(trader_id, key)]

    def tell(part: str) -> None:
        n = bf.so_far(part)
        with _LOCK:
            if n is not None:
                state.fills = n
            elif part not in state.parts:
                state.parts.append(part)

    outcome: str
    came: bf.Came | None = None
    try:
        with make_session(request.app.state.engine) as sess:
            trader = sess.get(m.Trader, trader_id)
            if trader is None:
                outcome = bf.NONE
            else:
                outcome, came = FLOWS[key].run(request, sess, trader, tell)
    except Exception as failed:  # noqa: BLE001 - the page says the sync stopped; nothing raises
        logger.warning(
            "trader %s: the %s sync did not finish (%s)", trader_id, key, type(failed).__name__
        )
        outcome = bf.FAILED
    with _LOCK:
        if outcome == bf.BUSY:
            # Another fetch of his holds the connection (a visit's): start again once it ends.
            state.started = False
            return
        state.outcome, state.came = outcome, came


def _advance(request: Request, trader: m.Trader, key: str, tasks: BackgroundTasks) -> Sync | None:
    """The sync he is watching, started if it has not been; None when none was begun."""
    syncs = _syncs(request)
    with _LOCK:
        state = syncs.get((trader.id, key))
        if state is None:
            return None
        if not state.started and state.outcome is None:
            state.started = True
            tasks.add_task(_work, request, trader.id, key)
        return state


# ---------- what the cards say ----------


def _checklist(key: str, state: Sync) -> list[dict]:
    name = _name(key)
    finished = state.outcome == bf.DONE
    items, now_shown = [], False
    for part, label, detail in CHECKLIST:
        if finished or part in state.parts:
            where = "done"
        elif not now_shown:
            where, now_shown = "now", True
        else:
            where = "waiting"
        if part == bf.PULLED and where == "now" and state.fills:
            detail = SO_FAR.format(n=state.fills)
        items.append(
            {
                "label": label,
                "detail": detail.format(name=name),
                "state": where,
                "said": SAID[where],
            }
        )
    return items


def _card(key: str, **words) -> dict:
    card = {
        "key": key,
        "name": _name(key),
        "step": STEP_SYNC,
        "badge": BADGE_SYNC,
        "lead": "",
        "pill": "",
        "wait": "",
        "items": [],
        "note": "",
        "actions": [],
        "poll": "",
        "refresh": "",
        "go": "",
    }
    card.update(words)
    return card


def _syncing_card(key: str, state: Sync) -> dict:
    name = _name(key)
    return _card(
        key,
        title=SYNC_TITLE.format(name=name),
        lead=SYNC_LEAD.format(name=name),
        items=_checklist(key, state),
        note=LEAVE,
        poll=f"{sync_url(key)}/status",
        refresh=str(REFRESH_SECONDS),
    )


def _action(label: str, href: str, kind: str = "primary", post: bool = False) -> dict:
    return {"label": label, "href": href, "kind": kind, "post": post}


def _stopped(key: str, title: str, body: str, actions: list[dict]) -> dict:
    name = _name(key)
    return _card(
        key, badge=BADGE_STOPPED, title=title.format(name=name), lead=body, actions=actions
    )


def _connect_again(key: str) -> list[dict]:
    return [
        _action(CONNECT_AGAIN.format(name=_name(key)), f"/connect/{key}"),
        _action(OTHER_BROKER, "/connect", kind="secondary"),
    ]


def _render(request: Request, card: dict, *, status_code: int = 200) -> HTMLResponse:
    return page(
        request,
        "connect/sync.html",
        status_code=status_code,
        title=card["title"],
        s=card,
    )


def said_no(request: Request, key: str, status: str) -> HTMLResponse:
    """The broker refused the sign-in: its status word, as it came, and what to do next."""
    name = _name(key)
    shown = " ".join(str(status).split())[:MAX_STATUS] or "no"
    body = SAID_NO.format(name=name, status=shown)
    return _render(
        request, _stopped(key, SAID_NO_TITLE, body, _connect_again(key)), status_code=400
    )


def sign_in_lost(request: Request, key: str) -> HTMLResponse:
    """The broker's answer matches no sign-in started from this session (or what it needs is
    gone): nothing is kept, and he starts again on the Connect tab."""
    body = LOST.format(name=_name(key))
    return _render(request, _stopped(key, LOST_TITLE, body, _connect_again(key)), status_code=400)


def signed_in(request: Request, trader: m.Trader, key: str) -> RedirectResponse:
    """His key is kept: start a fresh sync and show it."""
    begin(request, trader, key)
    return RedirectResponse(sync_url(key), status_code=303)


def _has_record(sess: Session, trader: m.Trader) -> bool:
    return (
        sess.scalars(
            select(m.Trip.id)
            .join(m.Import, m.Trip.import_id == m.Import.id)
            .where(m.Import.trader_id == trader.id)
            .limit(1)
        ).first()
        is not None
    )


def _review(sess: Session, trader: m.Trader, key: str) -> str:
    """His review: home, saying what the sync brought, or "What we read" when the record needs
    him (``landing_for``, the one rule)."""
    to = landing_for(sess, trader)
    return f"/?connected={key}" if to == "/" else to


def _asked(request: Request) -> set[str]:
    return set(filter(None, request.cookies.get(ASKED_COOKIE, "").split(".")))


def _after(request: Request, sess: Session, trader: m.Trader, key: str, state: Sync):
    """The run is over: where he goes, or the card that says why it stopped."""
    name = _name(key)
    if state.outcome == bf.AGAIN:
        return RedirectResponse(FLOWS[key].reconnect, status_code=303)
    if state.outcome == bf.NONE:
        return RedirectResponse(f"/connect/{key}", status_code=303)
    if state.outcome == bf.DONE:
        brought = state.came[0] if state.came is not None else 0
        if brought == 0 and not _has_record(sess, trader):
            body = NO_TRADES.format(name=name)
            actions = [
                _action(UPLOAD, _upload_url(key)),
                _action(OTHER_BROKER, "/connect", "secondary"),
            ]
            return _render(request, _stopped(key, NO_TRADES_TITLE, body, actions))
        guide = connect_guides.BY_BROKER.get(key)
        if guide is not None and guide.today_only and key not in _asked(request):
            return RedirectResponse(f"/connect/{key}/synced", status_code=303)
        return RedirectResponse(_review(sess, trader, key), status_code=303)
    body = NOT_PULLED.format(name=name)
    actions = [
        _action(TRY_AGAIN, sync_url(key), post=True),
        _action(UPLOAD, _upload_url(key), "secondary"),
    ]
    return _render(request, _stopped(key, NOT_PULLED_TITLE, body, actions))


# ---------- routes ----------


def _flow(key: str) -> Flow:
    flow = FLOWS.get(key)
    if flow is None:
        raise HTTPException(status_code=404)
    return flow


def _gate(request: Request, sess: Session):
    trader = current_trader(request, sess)
    if trader is None:
        return None, RedirectResponse("/login", status_code=303)
    if not has_diagnosis_consent(sess, trader):
        return None, RedirectResponse("/consent", status_code=303)
    return trader, None


@router.get("/connect/{key}/authorize", response_class=HTMLResponse)
def authorize(request: Request, key: str):
    """Step 2 · Authorize: the card he sees while the broker's sign-in page opens."""
    flow = _flow(key)
    if flow.login_url is None:
        raise HTTPException(status_code=404)
    with make_session(request.app.state.engine) as sess:
        trader, away = _gate(request, sess)
        if away is not None:
            return away
        assert trader is not None
        login = flow.login_url(request, sess, trader)
        if login is None:
            return sign_in_lost(request, key)
        name = _name(key)
        card = _card(
            key,
            step=STEP_AUTHORIZE,
            badge=BADGE_AUTHORIZE,
            title=AUTH_TITLE.format(name=name),
            lead=AUTH_LEAD.format(name=name, whose=connect_guides.possessive(name)),
            pill=AUTH_PILL.format(whose=connect_guides.possessive(name)),
            wait=AUTH_WAIT.format(name=name),
            actions=[
                _action(AUTH_RETRY.format(name=name), login, kind="secondary"),
                _action(OTHER_BROKER, "/connect", kind="secondary"),
            ],
            go=login,
        )
        return _render(request, card)


@router.get("/connect/{key}/sync", response_class=HTMLResponse)
def syncing(request: Request, key: str, tasks: BackgroundTasks):
    """Step 3 · Syncing: the checklist while the run goes on, or where he goes once it's over."""
    _flow(key)
    with make_session(request.app.state.engine) as sess:
        trader, away = _gate(request, sess)
        if away is not None:
            return away
        assert trader is not None
        state = _advance(request, trader, key, tasks)
        if state is None:
            return RedirectResponse(f"/connect/{key}", status_code=303)
        if state.outcome is None:
            return _render(request, _syncing_card(key, state))
        return _after(request, sess, trader, key, state)


@router.get("/connect/{key}/sync/status", response_class=HTMLResponse)
def sync_status(request: Request, key: str, tasks: BackgroundTasks):
    """What htmx asks every second: the card as it stands, or, once the run is over, a word to
    load the Syncing page again, which says where he goes."""
    _flow(key)
    with make_session(request.app.state.engine) as sess:
        trader, away = _gate(request, sess)
        if away is not None:
            return Response(status_code=200, headers={"HX-Redirect": away.headers["location"]})
        assert trader is not None
        state = _advance(request, trader, key, tasks)
        if state is None or state.outcome is not None:
            return Response(status_code=200, headers={"HX-Redirect": sync_url(key)})
        return page(request, "connect/_sync_status.html", s=_syncing_card(key, state))


@router.post("/connect/{key}/sync", response_class=HTMLResponse)
def sync_again(request: Request, key: str, csrf_token: str = Form(None)):
    """Try again, from the card that says the sync couldn't pull his trades."""
    _flow(key)
    if not require_csrf(request, csrf_token):
        return HTMLResponse("Form expired. Reload the page and try again.", status_code=403)
    with make_session(request.app.state.engine) as sess:
        trader, away = _gate(request, sess)
        if away is not None:
            return away
        assert trader is not None
        return signed_in(request, trader, key)


@router.get("/connect/{key}/synced", response_class=HTMLResponse)
def tradebook_prompt(request: Request, key: str):
    """After the first sync of a broker that gives only the day's trades: his earlier days come
    from his tradebook. Shown once; "Not now" goes on to his review."""
    _flow(key)
    with make_session(request.app.state.engine) as sess:
        trader, away = _gate(request, sess)
        if away is not None:
            return away
        assert trader is not None
        review = _review(sess, trader, key)
        guide = connect_guides.BY_BROKER.get(key)
        if guide is None or not guide.today_only:
            return RedirectResponse(review, status_code=303)
        name = _name(key)
        card = _card(
            key,
            badge=BADGE_DONE,
            title=PROMPT_TITLE.format(name=name),
            lead=PROMPT_LEAD.format(name=name),
            actions=[_action(UPLOAD, _upload_url(key)), _action(NOT_NOW, review, "secondary")],
        )
        answer = _render(request, card)
        answer.set_cookie(
            ASKED_COOKIE,
            ".".join(sorted(_asked(request) | {key})),
            max_age=10 * 365 * 24 * 60 * 60,
            httponly=True,
            samesite="lax",
            secure=request.url.scheme == "https",
        )
        return answer
