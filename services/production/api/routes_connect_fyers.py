"""Connect Fyers: his own free Fyers API app, a sign-in on Fyers' page, and Scope syncs.

Fyers connects as Zerodha does (``routes_connect_zerodha``): he makes a free non-trading app on
Fyers' API dashboard, gives Scope its App ID and Secret ID once with his Fyers client ID, and signs
in on Fyers' page each morning. Scope keeps the app's ID and secret, encrypted and never shown,
until he disconnects or deletes his account, so signing in again is one button.

This is the trader's own connection. It shares nothing with the server's market-data login
(``services/production/market``, ``/admin/fyers``): its own app, its own day's key in
``broker_connection``, its own app row in ``broker_app``, its own client (``fyers_client``).

The tab is the one Connect frame (``connect_tab``, ``connect/broker.html``), drawn from Fyers'
entry in ``connect_guides``. Pressing "Continue to Fyers" is his agreement, on consent version
3.1, which names Fyers (the founder's ruling of 20 Dec 2026 on the epic): there is no tick, and
the grant is recorded once for Fyers. Sync now and the page that asks before Disconnect are the
shared ones (``routes_broker_account``).

What a connect does, in order: a real account is refused while the broker consent is an
unreviewed draft; the client ID is checked by the registry's rule; the same account already
connected is said so; the App ID and Secret ID are checked for shape; only then is his agreement
recorded and his app kept, and he goes to step 2's Authorize card (``connect_sync``), which sends
him on to Fyers' login with a ``state`` only his session can make (``connect_sign_in``). Fyers
sends him back to the callback with an auth code, which is exchanged (``fyers_client``) for the
day's key; the account that key belongs to (Fyers' profile, ``fy_id``) must be the client ID he
typed, or nothing is kept and the page says which account it was; and only then is the day's key
kept through ``store_key``, ending at the next 06:30 in India as Fyers' pages say, or sooner where
the token says so, and step 3's Syncing page runs the first fetch. Fyers' refresh token is never
kept: he signs in each day.

The App ID and Secret ID are credentials he copies from Fyers, not answers about his trading, so
they are pasted fields; every answer Scope asks of him stays a tap. None of them, nor the day's
key, is ever written into a page, a log line or an error; his client ID is shown by its last four.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from services.production.accounts import broker_connection as bc
from services.production.accounts import fyers_client as fc
from services.production.api import (
    connect_guides,
    connect_sign_in,
    connect_sync,
    connect_tab,
    fetch_gaps,
)
from services.production.api.fyers_fetch import BROKER
from services.production.api.routes_identity import require_csrf
from services.production.db import models as m
from services.production.db.session import make_session

router = APIRouter()

APP_ID = re.compile(r"[A-Za-z0-9]{4,32}-[0-9]{1,4}")
"""A Fyers App ID: the app's code, a hyphen, and its type's number (``XXXXXXXX-100``)."""
SECRET = re.compile(r"[A-Za-z0-9]{6,64}")
AUTH_CODE = re.compile(r"[A-Za-z0-9._-]{8,}")
"""Fyers' auth code is a signed token: letters, digits, dots, hyphens and underscores."""
CALLBACK = connect_guides.BY_BROKER[BROKER].redirect_path

TODAY_ONLY = (
    "Fyers lets an app read only today's trades. So connecting fills your record from today on, "
    "and your Fyers Trade Book fills the days before: upload it once."
)
FOOTER = (
    "Fyers ends this access each morning around 6:30am. Fyers gives Scope only the trades of the "
    "day you sign in. Sign in on each day you trade, or upload your Fyers Trade Book for the days "
    "you missed."
)
"""What Fyers gives an app: the trade book is the day's trades, and the day's key ends at 6:30am."""
MISSED = "Scope has no fetch for {days}. Upload your Fyers Trade Book to fill {them}."
"""Named only for trading days between two fetches with no fetch and no trade (``fetch_gaps``)."""
AGAIN = "Sign in on Fyers again to fetch your latest trades."
CONNECTED_LINE = "Scope fetches today's trades each time you open it."
NOT_OPEN = "Connecting Fyers isn't open yet. Upload your tradebook in the meantime."
NO_KEYS = "Paste your app's App ID and Secret ID."
OTHER_ACCOUNT = (
    "You signed in to Fyers with the account ending {signed}, not the one ending {typed}. "
    "Nothing was kept. Sign in with that account, or change the client ID here."
)
REJECTED = "Fyers did not accept that sign-in. Check the App ID and Secret ID, then try again."
UNREACHABLE = "We couldn't reach Fyers just now, so nothing was kept. Try again in a minute."
NOT_FINISHED = "Fyers didn't finish the sign-in, so nothing was kept. Try again."
DISCONNECTED = (
    "Disconnected. Scope deleted its copy of your Fyers key and your app's ID and secret, and "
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


@router.get("/connect/fyers", response_class=HTMLResponse)
def connect_page(request: Request):
    with make_session(request.app.state.engine) as sess:
        trader, away = connect_tab.gate(request, sess)
        if away is not None:
            return away
        assert trader is not None
        return _render(request, sess, trader)


@router.post("/connect/fyers", response_class=HTMLResponse)
def connect(
    request: Request,
    csrf_token: str = Form(None),
    client_id: str = Form(""),
    app_id: str = Form(""),
    secret_id: str = Form(""),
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
        try:  # the registry's check, before anything is kept or sent to Fyers
            client_id = connect_guides.check_client_id(BROKER, client_id)
        except connect_guides.ClientIdRefused as why:
            return refuse(why.sentence)
        if bc.live_account(sess, trader, BROKER) == client_id:
            return refuse(connect_guides.already_connected(BROKER, client_id), status_code=409)
        app_id, secret_id = app_id.strip(), secret_id.strip()
        if not (APP_ID.fullmatch(app_id) and SECRET.fullmatch(secret_id)):
            return refuse(NO_KEYS)
        if agreeing:
            bc.grant(sess, trader)  # his press of Continue, recorded on the version in force
        bc.store_app(
            sess,
            trader,
            BROKER,
            client_id,
            app_id,
            secret_id,
            request.app.state.settings.file_key,
        )
        sess.commit()
    return RedirectResponse(connect_sync.authorize_url(BROKER), status_code=303)


@router.post("/connect/fyers/sign-in", response_class=HTMLResponse)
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
            return RedirectResponse("/connect/fyers", status_code=303)
    return RedirectResponse(connect_sync.authorize_url(BROKER), status_code=303)


@router.get(CALLBACK, response_class=HTMLResponse)
def callback(request: Request):
    """Back from Fyers' login: exchange the auth code, check the account, keep the day's key, and
    go on to step 3's Syncing page."""
    with make_session(request.app.state.engine) as sess:
        trader, away = connect_tab.gate(request, sess)
        if away is not None:
            return away
        assert trader is not None

        def refuse(sentence: str, status_code: int = 400):
            return _render(request, sess, trader, status_code=status_code, error=sentence)

        params = request.query_params
        if "state" not in params and "auth_code" not in params:
            # Opened by hand, not on the way back from Fyers: the tab is where to go.
            return RedirectResponse("/connect/fyers", status_code=303)
        if not connect_sign_in.matches(request, BROKER, params.get("state", "")):
            return connect_sync.sign_in_lost(request, BROKER)
        if params.get("s", "ok") != "ok":
            return connect_sync.said_no(request, BROKER, params.get("s", ""))
        auth_code = params.get("auth_code", "")
        if not AUTH_CODE.fullmatch(auth_code):
            return refuse(NOT_FINISHED)
        file_key = request.app.state.settings.file_key
        app = bc.app_for(sess, trader, BROKER, file_key)
        if app is None:
            return connect_sync.sign_in_lost(request, BROKER)
        transport = getattr(request.app.state, "fyers_transport", None)
        try:
            token = fc.FyersClient(app.api_key, transport=transport).exchange(
                auth_code, app.api_secret
            )
            signed = fc.FyersClient(app.api_key, token, transport=transport).client_id()
        except fc.TokenRejected:
            return refuse(REJECTED)
        except fc.FyersError:
            return refuse(UNREACHABLE, status_code=503)
        if signed != app.client_id:
            bc.forget_app(sess, trader, BROKER)
            sess.commit()
            return refuse(OTHER_ACCOUNT.format(signed=_last4(signed), typed=_last4(app.client_id)))
        now = datetime.now(UTC)
        try:
            bc.store_key(
                sess,
                trader,
                BROKER,
                token,
                file_key,
                expires_at=fc.key_ends(token, now),
                account=app.client_id,
            )
        except bc.NoConsentInForce:
            sess.rollback()
            return refuse(NOT_FINISHED)
        sess.commit()
        # Step 3: the Syncing page runs the first fetch and says what it brought.
        return connect_sync.signed_in(request, trader, BROKER)


@router.post("/connect/fyers/disconnect", response_class=HTMLResponse)
def disconnect(request: Request, csrf_token: str = Form(None)):
    if not require_csrf(request, csrf_token):
        return HTMLResponse("Form expired. Reload the page and try again.", status_code=403)
    with make_session(request.app.state.engine) as sess:
        trader, away = connect_tab.gate(request, sess)
        if away is not None:
            return away
        assert trader is not None
        # Fyers only: its day's key and its app go, and the withdrawal is for Fyers alone;
        # another broker's connection and his agreement for it stay, so it keeps fetching.
        bc.disconnect(sess, trader, BROKER)
        sess.commit()
        return _render(request, sess, trader, notice=DISCONNECTED)
