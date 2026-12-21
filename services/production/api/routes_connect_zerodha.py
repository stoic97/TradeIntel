"""Connect Zerodha: his own Kite Connect app, a sign-in on Zerodha's page, and Scope syncs.

How Zerodha connects is the founder's ruling of 18 Dec 2026 on the broker-connect epic: he makes a
free Kite Connect Personal app, gives Scope its key and secret once with his client id, and signs in
on Zerodha's page each morning. Scope keeps the app's key and secret, encrypted and never shown,
until he disconnects or deletes his account, so signing in again is one button.

The tab is the one Connect frame (``connect_tab``, ``connect/broker.html``), drawn from Zerodha's
entry in ``connect_guides``: the redirect URL box, the fields, the steps and the client-ID check
are the registry's. Pressing "Continue to Zerodha" is his agreement (the founder's ruling of 20
Dec 2026 on the epic): there is no tick, and the grant is recorded once for Zerodha.

What a connect does, in order: a real account is refused while the broker consent is an
unreviewed draft; the client id is checked by the registry's rule; the same account already
connected is said so and left as it is; the key and secret are checked for shape; only then is
his agreement recorded and his app kept (``broker_connection.store_app``), and he goes to step 2's
Authorize card (``connect_sync``), which sends him on to Kite's login with a ``state`` only his
session can make (``connect_sign_in``). Kite sends him back to the callback with a request token,
which is exchanged (``kite_client``) for the day's key; the account Kite says he signed in with
must be the client id he typed, or nothing is kept and the page says which account it was; and
only then is the day's key kept through ``store_key``, ending at 06:00 IST as Kite's does, and
step 3's Syncing page runs the first fetch.

The key and secret are credentials he copies from Zerodha, not answers about his trading, so they
are pasted fields; every answer Scope asks of him stays a tap. None of them, nor the day's key, is
ever written into a page, a log line or an error; his client id is shown by its last four only.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from services.production.accounts import broker_connection as bc
from services.production.accounts import kite_client as kc
from services.production.api import (
    connect_guides,
    connect_sign_in,
    connect_sync,
    connect_tab,
    fetch_gaps,
)
from services.production.api.routes_identity import require_csrf
from services.production.api.zerodha_fetch import BROKER
from services.production.db import models as m
from services.production.db.session import make_session

router = APIRouter()

IST = ZoneInfo("Asia/Kolkata")
APP_VALUE = re.compile(r"[A-Za-z0-9]{6,64}")
"""An app key, secret or request token: Kite's are letters and digits, 16 to 32 long."""
CALLBACK = connect_guides.BY_BROKER[BROKER].redirect_path

TODAY_ONLY = (
    "Zerodha lets an app read only today's trades. So connecting fills your record from today "
    "on, and your Console tradebook fills the days before: upload it once."
)
FOOTER = (
    "Zerodha ends this access each morning around 6am. Kite gives Scope only the trades of the day "
    "you sign in. Sign in on each day you trade, or upload your Zerodha tradebook for the days you "
    "missed."
)
"""What Kite gives an app: ``GET /trades`` is the day's trades, and the day's key ends at 6am."""
MISSED = "Scope has no fetch for {days}. Upload your Zerodha tradebook to fill {them}."
"""Named only for trading days between two fetches with no fetch and no trade (``fetch_gaps``)."""
AGAIN = "Sign in on Zerodha again to fetch your latest trades."
CONNECTED_LINE = "Scope fetches today's trades each time you open it."
NOT_OPEN = "Connecting Zerodha isn't open yet. Upload your tradebook in the meantime."
NO_KEYS = "Paste your app's API key and API secret."
OTHER_ACCOUNT = (
    "You signed in to Zerodha with the account ending {signed}, not the one ending {typed}. "
    "Nothing was kept. Sign in with that account, or change the client ID here."
)
REJECTED = "Zerodha did not accept that sign-in. Check the API key and secret, then try again."
UNREACHABLE = "We couldn't reach Zerodha just now, so nothing was kept. Try again in a minute."
NOT_FINISHED = "Zerodha didn't finish the sign-in, so nothing was kept. Try again."
DISCONNECTED = (
    "Disconnected. Scope deleted its copy of your Zerodha key and your app's key and secret, and "
    "will fetch nothing more. Your record and reports stay as they are."
)


def _last4(client_id: str) -> str:
    return client_id[-4:]


def _render(request: Request, sess, trader: m.Trader, *, status_code: int = 200, **extra):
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


@router.get("/connect/zerodha", response_class=HTMLResponse)
def connect_page(request: Request):
    with make_session(request.app.state.engine) as sess:
        trader, away = connect_tab.gate(request, sess)
        if away is not None:
            return away
        assert trader is not None
        return _render(request, sess, trader)


@router.post("/connect/zerodha", response_class=HTMLResponse)
def connect(
    request: Request,
    csrf_token: str = Form(None),
    client_id: str = Form(""),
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

        agreeing = connect_tab.agreeing(sess, trader, BROKER)
        if agreeing and not connect_tab.open_to(trader):
            return refuse(NOT_OPEN, status_code=403)
        try:  # the registry's check, before anything is kept or sent to Zerodha
            client_id = connect_guides.check_client_id(BROKER, client_id)
        except connect_guides.ClientIdRefused as why:
            return refuse(why.sentence)
        if bc.live_account(sess, trader, BROKER) == client_id:
            return refuse(connect_guides.already_connected(BROKER, client_id), status_code=409)
        api_key, api_secret = api_key.strip(), api_secret.strip()
        if not (APP_VALUE.fullmatch(api_key) and APP_VALUE.fullmatch(api_secret)):
            return refuse(NO_KEYS)
        if agreeing:
            bc.grant(sess, trader)  # his press of Continue, recorded on the version in force
        bc.store_app(
            sess,
            trader,
            BROKER,
            client_id,
            api_key,
            api_secret,
            request.app.state.settings.file_key,
        )
        sess.commit()
    return RedirectResponse(connect_sync.authorize_url(BROKER), status_code=303)


@router.post("/connect/zerodha/sign-in", response_class=HTMLResponse)
def sign_in(request: Request, csrf_token: str = Form(None)):
    """Sign in again with the kept app: one button, through step 2's Authorize card."""
    if not require_csrf(request, csrf_token):
        return HTMLResponse("Form expired. Reload the page and try again.", status_code=403)
    with make_session(request.app.state.engine) as sess:
        trader, away = connect_tab.gate(request, sess)
        if away is not None:
            return away
        assert trader is not None
        app = bc.app_for(sess, trader, BROKER, request.app.state.settings.file_key)
        if app is None:
            return RedirectResponse("/connect/zerodha", status_code=303)
    return RedirectResponse(connect_sync.authorize_url(BROKER), status_code=303)


@router.get(CALLBACK, response_class=HTMLResponse)
def callback(request: Request):
    """Back from Kite's login: exchange the request token, check the account, keep the day's key,
    and go on to step 3's Syncing page."""
    with make_session(request.app.state.engine) as sess:
        trader, away = connect_tab.gate(request, sess)
        if away is not None:
            return away
        assert trader is not None

        def refuse(sentence: str, status_code: int = 400):
            return _render(request, sess, trader, status_code=status_code, error=sentence)

        params = request.query_params
        if "state" not in params and "request_token" not in params:
            # Opened by hand, not on the way back from Kite: the tab is where to go.
            return RedirectResponse("/connect/zerodha", status_code=303)
        if not connect_sign_in.matches(request, BROKER, params.get("state", "")):
            return connect_sync.sign_in_lost(request, BROKER)
        if params.get("status") != "success":
            return connect_sync.said_no(request, BROKER, params.get("status", ""))
        request_token = params.get("request_token", "")
        if not APP_VALUE.fullmatch(request_token):
            return refuse(NOT_FINISHED)
        file_key = request.app.state.settings.file_key
        app = bc.app_for(sess, trader, BROKER, file_key)
        if app is None:
            return connect_sync.sign_in_lost(request, BROKER)
        transport = getattr(request.app.state, "kite_transport", None)
        try:
            session = kc.KiteClient(app.api_key, transport=transport).exchange(
                request_token, app.api_secret
            )
        except kc.TokenRejected:
            return refuse(REJECTED)
        except kc.KiteError:
            return refuse(UNREACHABLE, status_code=503)
        signed = str(session.get("user_id") or "").upper()
        if signed != app.client_id:
            bc.forget_app(sess, trader, BROKER)
            sess.commit()
            return refuse(OTHER_ACCOUNT.format(signed=_last4(signed), typed=_last4(app.client_id)))
        try:
            bc.store_key(
                sess,
                trader,
                BROKER,
                str(session["access_token"]),
                file_key,
                expires_at=kc.next_six_am(datetime.now(UTC)),
                account=app.client_id,
            )
        except bc.NoConsentInForce:
            sess.rollback()
            return refuse(NOT_FINISHED)
        sess.commit()
        # Step 3: the Syncing page runs the first fetch and says what it brought.
        return connect_sync.signed_in(request, trader, BROKER)


@router.post("/connect/zerodha/disconnect", response_class=HTMLResponse)
def disconnect(request: Request, csrf_token: str = Form(None)):
    if not require_csrf(request, csrf_token):
        return HTMLResponse("Form expired. Reload the page and try again.", status_code=403)
    with make_session(request.app.state.engine) as sess:
        trader, away = connect_tab.gate(request, sess)
        if away is not None:
            return away
        assert trader is not None
        # Zerodha only: its day's key and its app go, and the withdrawal is for Zerodha alone;
        # another broker's connection and his agreement for it stay, so it keeps fetching.
        bc.disconnect(sess, trader, BROKER)
        sess.commit()
        return _render(request, sess, trader, notice=DISCONNECTED)
