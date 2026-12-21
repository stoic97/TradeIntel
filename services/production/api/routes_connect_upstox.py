"""Connect Upstox: his own Upstox developer app, a sign-in on Upstox's page, and Scope syncs.

How Upstox connects is the founder's ruling of 18 Dec 2026 on the broker-connect epic: he makes a
free app on Upstox's developer site, gives Scope its key and secret once with his Upstox user id
(UCC), and signs in on Upstox's page each morning. Scope keeps the app's key and secret, encrypted
and never shown, until he disconnects or deletes his account, so signing in again is one button.

The tab is the one Connect frame (``connect_tab``, ``connect/broker.html``), drawn from Upstox's
entry in ``connect_guides``. Pressing "Continue to Upstox" is his agreement (the founder's ruling
of 20 Dec 2026 on the epic): there is no tick, and the grant is recorded once for Upstox.

Connecting is closed while Scope can't read Upstox's trades (its file map unverified,
``upstox_fetch.open_to_traders``): the tab says so in place of the frame, a press is refused
before anything is kept, and no sign-in starts (``connect_sign_in``). It opens by itself once the
map is verified.

What a connect does, in order: a real account is refused while the broker consent is an
unreviewed draft; the user id is checked by the registry's rule; the same account already
connected is said so; the key and secret are checked for shape; only then is his agreement
recorded and his app kept, and he goes to step 2's Authorize card (``connect_sync``), which sends
him on to Upstox's sign-in. Upstox sends him back to the callback with a code, which is exchanged
(``upstox_client``) for the day's token; the account Upstox says he signed in with must be the
user id he typed, or nothing is kept and the page says which account it was; and only then is the
day's token kept through ``store_key``, ending at 03:30 IST as Upstox's does, and step 3's Syncing
page runs the first fetch. Sync now and the page that asks before Disconnect are the shared ones
(``routes_broker_account``); Disconnect removes Upstox alone.

The key and secret are credentials he copies from Upstox, not answers about his trading, so they
are pasted fields; every answer Scope asks of him stays a tap. None of them, nor the day's token,
is ever written into a page, a log line or an error; his user id is shown by its last four only.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from services.production.accounts import broker_connection as bc
from services.production.accounts import upstox_client as uc
from services.production.api import (
    connect_guides,
    connect_sign_in,
    connect_sync,
    connect_tab,
    fetch_gaps,
)
from services.production.api import upstox_fetch as uf
from services.production.api.routes_identity import require_csrf
from services.production.api.upstox_fetch import BROKER
from services.production.db import models as m
from services.production.db.session import make_session

router = APIRouter()

_LONGEST = 256
"""The longest key, secret or sign-in code taken from the form; anything longer is not one."""
APP_VALUE = re.compile(rf"[A-Za-z0-9-]{{6,{_LONGEST}}}")
CODE = re.compile(rf"[A-Za-z0-9_-]{{4,{_LONGEST}}}")
CALLBACK = connect_guides.BY_BROKER[BROKER].redirect_path

TODAY_ONLY = (
    "Upstox gives an app today's trades with their times, and earlier trades without them. So "
    "connecting fills your record from today on, and your Upstox trade report fills the days "
    "before: upload it once."
)
FOOTER = (
    "Upstox ends this access each night around 3:30am. Upstox gives Scope only the trades of the "
    "day you sign in. Sign in on each day you trade, or upload your Upstox trade report for the "
    "days you missed."
)
"""What Upstox gives the connection: Get Trades is the day's trades only, and the day's token ends
at 03:30 IST. Trade History reaches further back but has no time of day, so it is not called."""
MISSED = "Scope has no fetch for {days}. Upload your Upstox trade report to fill {them}."
"""Named only for trading days between two fetches with no fetch and no trade (``fetch_gaps``)."""
NOT_READABLE = (
    "Connecting Upstox isn't open yet: Scope can't read Upstox's trades today. It opens here once "
    "it can."
)
"""Said in place of the tab while Upstox's file map is unverified (``open_to_traders``)."""
AGAIN = "Sign in on Upstox again to fetch your latest trades."
CONNECTED_LINE = "Scope fetches today's trades each time you open it."
NOT_OPEN = "Connecting Upstox isn't open yet. Upload your trade report in the meantime."
NO_KEYS = "Paste your app's API key and API secret."
OTHER_ACCOUNT = (
    "You signed in to Upstox with the account ending {signed}, not the one ending {typed}. "
    "Nothing was kept. Sign in with that account, or change the user ID here."
)
REJECTED = "Upstox did not accept that sign-in. Check the API key and secret, then try again."
UNREACHABLE = "We couldn't reach Upstox just now, so nothing was kept. Try again in a minute."
NOT_FINISHED = "Upstox didn't finish the sign-in, so nothing was kept. Try again."
DISCONNECTED = (
    "Disconnected. Scope deleted its copy of your Upstox key and your app's key and secret, and "
    "will fetch nothing more. Your record and reports stay as they are."
)


def _last4(user_id: str) -> str:
    return user_id[-4:]


def _render(request: Request, sess, trader: m.Trader, *, status_code: int = 200, **extra):
    if not uf.open_to_traders():
        return connect_tab.render(
            request, sess, trader, BROKER, status_code=status_code, closed=NOT_READABLE, **extra
        )
    has_app = bc.app_for(sess, trader, BROKER, request.app.state.settings.file_key) is not None
    return connect_tab.render(
        request,
        sess,
        trader,
        BROKER,
        status_code=status_code,
        lead=TODAY_ONLY,
        note=FOOTER,
        missed=fetch_gaps.sentence(MISSED, fetch_gaps.missed(sess, trader, BROKER))
        if has_app
        else "",
        again_sentence=AGAIN,
        connected_line=CONNECTED_LINE,
        not_open=NOT_OPEN,
        **extra,
    )


@router.get("/connect/upstox", response_class=HTMLResponse)
def connect_page(request: Request):
    """The tab, or, while Upstox's file map is unverified, the line that says it is closed."""
    with make_session(request.app.state.engine) as sess:
        trader, away = connect_tab.gate(request, sess)
        if away is not None:
            return away
        assert trader is not None
        return _render(request, sess, trader)


@router.post("/connect/upstox", response_class=HTMLResponse)
def connect(
    request: Request,
    csrf_token: str = Form(None),
    user_id: str = Form(""),
    api_key: str = Form(""),
    api_secret: str = Form(""),
):
    if not require_csrf(request, csrf_token):
        return HTMLResponse("Form expired. Reload the page and try again.", status_code=403)
    with make_session(request.app.state.engine) as sess:
        trader, away = connect_tab.gate(request, sess)
        if away is not None:
            return away
        assert trader is not None

        def refuse(sentence: str, status_code: int = 400):
            error = connect_guides.refusal(BROKER, sentence)
            return _render(request, sess, trader, status_code=status_code, error=error)

        if not uf.open_to_traders():
            return _render(request, sess, trader, status_code=403)
        agreeing = connect_tab.agreeing(sess, trader, BROKER)
        if agreeing and not connect_tab.open_to(trader):
            return refuse(NOT_OPEN, status_code=403)
        try:  # the registry's check, before anything is kept or sent to Upstox
            user_id = connect_guides.check_client_id(BROKER, user_id)
        except connect_guides.ClientIdRefused as why:
            return refuse(why.sentence)
        if bc.live_account(sess, trader, BROKER) == user_id:
            return refuse(connect_guides.already_connected(BROKER, user_id), status_code=409)
        api_key, api_secret = api_key.strip(), api_secret.strip()
        if not (APP_VALUE.fullmatch(api_key) and APP_VALUE.fullmatch(api_secret)):
            return refuse(NO_KEYS)
        if agreeing:
            bc.grant(sess, trader)  # his press of Continue, recorded on the version in force
        bc.store_app(
            sess,
            trader,
            BROKER,
            user_id,
            api_key,
            api_secret,
            request.app.state.settings.file_key,
        )
        sess.commit()
    return RedirectResponse(connect_sync.authorize_url(BROKER), status_code=303)


@router.post("/connect/upstox/sign-in", response_class=HTMLResponse)
def sign_in(request: Request, csrf_token: str = Form(None)):
    """Sign in again with the kept app: one button, through step 2's Authorize card."""
    if not require_csrf(request, csrf_token):
        return HTMLResponse("Form expired. Reload the page and try again.", status_code=403)
    with make_session(request.app.state.engine) as sess:
        trader, away = connect_tab.gate(request, sess)
        if away is not None:
            return away
        assert trader is not None
        if not uf.open_to_traders():
            return _render(request, sess, trader, status_code=403)
        app = bc.app_for(sess, trader, BROKER, request.app.state.settings.file_key)
        if app is None:
            return RedirectResponse("/connect/upstox", status_code=303)
    return RedirectResponse(connect_sync.authorize_url(BROKER), status_code=303)


@router.get(CALLBACK, response_class=HTMLResponse)
def callback(request: Request):
    """Back from Upstox's sign-in: exchange the code, check the account, keep the day's token,
    and go on to step 3's Syncing page."""
    with make_session(request.app.state.engine) as sess:
        trader, away = connect_tab.gate(request, sess)
        if away is not None:
            return away
        assert trader is not None

        def refuse(sentence: str, status_code: int = 400):
            return _render(request, sess, trader, status_code=status_code, error=sentence)

        params = request.query_params
        if "state" not in params and "code" not in params:
            # Not a sign-in coming back (a bookmark, a link walked): the tab itself, which says
            # whether connecting is open.
            return RedirectResponse("/connect/upstox", status_code=303)
        if not uf.open_to_traders():
            return _render(request, sess, trader, status_code=403)  # no token is asked or kept
        if not connect_sign_in.matches(request, BROKER, params.get("state", "")):
            return connect_sync.sign_in_lost(request, BROKER)
        code = params.get("code", "")
        if not CODE.fullmatch(code):
            return refuse(NOT_FINISHED)
        file_key = request.app.state.settings.file_key
        app = bc.app_for(sess, trader, BROKER, file_key)
        if app is None:
            return connect_sync.sign_in_lost(request, BROKER)
        transport = getattr(request.app.state, "upstox_transport", None)
        try:
            answer = uc.UpstoxClient(transport=transport).exchange(
                code, app.api_key, app.api_secret, connect_sign_in.redirect_url(request, BROKER)
            )
        except uc.TokenRejected:
            return refuse(REJECTED)
        except uc.UpstoxError:
            return refuse(UNREACHABLE, status_code=503)
        signed = str(answer.get("user_id") or "").upper()
        if signed != app.client_id:
            bc.forget_app(sess, trader, BROKER)
            sess.commit()
            return refuse(OTHER_ACCOUNT.format(signed=_last4(signed), typed=_last4(app.client_id)))
        try:
            bc.store_key(
                sess,
                trader,
                BROKER,
                str(answer["access_token"]),
                file_key,
                expires_at=uc.next_half_past_three(datetime.now(UTC)),
                account=app.client_id,
            )
        except bc.NoConsentInForce:
            sess.rollback()
            return refuse(NOT_FINISHED)
        sess.commit()
        # Step 3: the Syncing page runs the first fetch and says what it brought.
        return connect_sync.signed_in(request, trader, BROKER)


@router.post("/connect/upstox/disconnect", response_class=HTMLResponse)
def disconnect(request: Request, csrf_token: str = Form(None)):
    if not require_csrf(request, csrf_token):
        return HTMLResponse("Form expired. Reload the page and try again.", status_code=403)
    with make_session(request.app.state.engine) as sess:
        trader, away = connect_tab.gate(request, sess)
        if away is not None:
            return away
        assert trader is not None
        # Upstox only: its day's token and its app go, and the withdrawal is for Upstox alone;
        # another broker's connection and his agreement for it stay.
        bc.disconnect(sess, trader, BROKER)
        sess.commit()
        return _render(request, sess, trader, notice=DISCONNECTED)
