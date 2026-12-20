"""Connect Fyers: his own free Fyers API app, a sign-in on Fyers' page, and Scope fetches.

Fyers connects as Zerodha does (``routes_connect_zerodha``): he makes a free non-trading app on
Fyers' API dashboard, gives Scope its App ID and Secret ID once with his Fyers client ID, and signs
in on Fyers' page each morning. Scope keeps the app's ID and secret, encrypted and never shown,
until he disconnects or deletes his account, so signing in again is one button.

This is the trader's own connection. It shares nothing with the server's market-data login
(``services/production/market``, ``/admin/fyers``): its own app, its own day's key in
``broker_connection``, its own app row in ``broker_app``, its own client (``fyers_client``).

What a connect does, in order: the broker consent on the version in force is granted (his tap on
the consent's own title; a real account is refused while the text is an unreviewed draft); his app
is kept (``broker_connection.store_app``); he is sent to Fyers' login with a ``state`` only his
session can make; Fyers sends him back to the callback with an auth code, which is exchanged
(``fyers_client``) for the day's key; the account that key belongs to (Fyers' profile, ``fy_id``)
must be the client ID he typed, or nothing is kept and the page says which account it was; and
only then is the day's key kept through ``store_key``, ending at the next 06:30 in India as
Fyers' pages say, or sooner where the token says so. Fyers' refresh token is never kept: he signs
in each day. The first fetch runs when he lands on home, as every later one does.

The App ID and Secret ID are credentials he copies from Fyers, not answers about his trading, so
they are pasted fields; every answer Scope asks of him stays a tap. None of them, nor the day's
key, is ever written into a page, a log line or an error; his client ID is shown by its last four.
"""

from __future__ import annotations

import hashlib
import hmac
import re
from datetime import UTC, datetime

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import select

from services.production.accounts import auth
from services.production.accounts import broker_connection as bc
from services.production.accounts import consent as cs
from services.production.accounts import fyers_client as fc
from services.production.api import brokers, fetch_gaps, formatting
from services.production.api.fyers_fetch import BROKER
from services.production.api.routes_consent import has_diagnosis_consent
from services.production.api.routes_identity import (
    current_session,
    current_trader,
    page,
    require_csrf,
)
from services.production.db import models as m
from services.production.db.session import make_session

router = APIRouter()

CLIENT_ID = re.compile(r"[A-Z]{1,4}[0-9]{2,8}")
"""His Fyers client ID: letters, then digits."""
APP_ID = re.compile(r"[A-Za-z0-9]{4,32}-[0-9]{1,4}")
"""A Fyers App ID: the app's code, a hyphen, and its type's number (``XXXXXXXX-100``)."""
SECRET = re.compile(r"[A-Za-z0-9]{6,64}")
AUTH_CODE = re.compile(r"[A-Za-z0-9._-]{8,}")
"""Fyers' auth code is a signed token: letters, digits, dots, hyphens and underscores."""
CALLBACK = "/connect/fyers/callback"

INTRO = "Connect your own free Fyers API app. Scope reads your trades with it and nothing else."
TODAY_ONLY = (
    "Fyers lets an app read only today's trades. So connecting fills your record from today on, "
    "and your Fyers Trade Book fills the days before: upload it once."
)
STEPS_TITLE = "Make your app on Fyers · 5 steps, about two minutes"
STEPS = (
    "Sign in to the Fyers API dashboard with your Fyers login, then open My apps.",
    "Create a non-trading app. It's free and needs no static IP. Scope never places an order, so "
    "you don't need a trading app.",
    "Fill in the form. App name: PlusEV Scope. Redirect URL: tap Copy above and paste it exactly. "
    "Description, if it asks: Trade review with PlusEV Scope. Webhook: leave it empty. "
    "Permissions: Transactions Info, which reads your trades and has no order placement.",
    "Copy your App ID and Secret ID. Accept the terms, tap Create and open the app. Copy the App "
    "ID, then the Secret ID.",
    "Connect. Paste both here with your Fyers client ID, tap Continue to Fyers, and sign in on "
    "Fyers. You come back here and your trades start loading.",
)
"""The five steps, from Fyers' API documentation, in Scope's words (D9 on the ticket)."""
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
NEED_AGREE = "Tick the box to agree before you connect."
BAD_CLIENT_ID = (
    "That isn't a Fyers client ID. It's the code on your Fyers profile, letters then digits."
)
NO_KEYS = "Paste your app's App ID and Secret ID."
OTHER_ACCOUNT = (
    "You signed in to Fyers with the account ending {signed}, not the one ending {typed}. "
    "Nothing was kept. Sign in with that account, or change the client ID here."
)
REJECTED = "Fyers did not accept that sign-in. Check the App ID and Secret ID, then try again."
UNREACHABLE = "We couldn't reach Fyers just now, so nothing was kept. Try again in a minute."
NOT_FINISHED = "Fyers didn't finish the sign-in, so nothing was kept. Try again."
STALE_LINK = "That sign-in has expired. Tap Continue to Fyers again."
DISCONNECTED = (
    "Disconnected. Scope deleted its copy of your Fyers key and your app's ID and secret, and "
    "will fetch nothing more. Your record and reports stay as they are."
)


def _last4(client_id: str) -> str:
    return client_id[-4:]


def _state(request: Request) -> str:
    """A value only his signed-in session can make, carried through Fyers' login and back."""
    secret = request.app.state.settings.secret_key
    form_token = auth.csrf_token(current_session(request), secret)
    mac = hmac.new(secret.encode(), f"fyers-sign-in:{form_token}".encode(), hashlib.sha256)
    return mac.hexdigest()[:32]


def _redirect_url(request: Request) -> str:
    """Scope's own callback, as he pastes it into his app: the address this request came to."""
    return str(request.base_url).rstrip("/") + CALLBACK


def _login(request: Request, app_id: str) -> RedirectResponse:
    return RedirectResponse(
        fc.login_url(app_id, _redirect_url(request), _state(request)), status_code=303
    )


def _connection(sess, trader: m.Trader) -> m.BrokerConnection | None:
    return sess.scalars(
        select(m.BrokerConnection).where(
            m.BrokerConnection.trader_id == trader.id, m.BrokerConnection.broker == BROKER
        )
    ).first()


def _app_row(sess, trader: m.Trader) -> m.BrokerApp | None:
    return sess.scalars(
        select(m.BrokerApp).where(m.BrokerApp.trader_id == trader.id, m.BrokerApp.broker == BROKER)
    ).first()


def _terms() -> cs.BrokerTerms:
    return next(b for b in cs.BROKER_PULL.brokers if b.key == BROKER)


def _render(request: Request, sess, trader: m.Trader, *, status_code: int = 200, **extra):
    row = _connection(sess, trader)
    app = _app_row(sess, trader)
    try:
        cs.require_reviewed(cs.BROKER_PULL, development_data=trader.development_data)
        open_to_him = True
    except cs.UnreviewedConsentText:
        open_to_him = False
    return page(
        request,
        "connect/fyers.html",
        status_code=status_code,
        title="Connect Fyers",
        connected=row is not None,
        sign_in_again=row is None and app is not None and open_to_him,
        account_end=_last4(app.client_id) if app is not None else None,
        last_fetched=formatting.local_day(row.last_fetched_at)
        if row is not None and row.last_fetched_at is not None
        else None,
        key_ends=formatting.local_day(row.key_expires_at) if row is not None else None,
        open_to_him=open_to_him,
        agreed=bc.has_grant_in_force(sess, trader),
        consent=cs.BROKER_PULL,
        terms=_terms(),
        intro=INTRO,
        today_only=TODAY_ONLY,
        steps_title=STEPS_TITLE,
        steps=STEPS,
        footer=FOOTER,
        missed=fetch_gaps.sentence(MISSED, fetch_gaps.missed(sess, trader, BROKER))
        if app is not None
        else "",
        again_sentence=AGAIN,
        connected_line=CONNECTED_LINE,
        not_open=NOT_OPEN,
        redirect_url=_redirect_url(request),
        dashboard_url=brokers.BY_KEY[BROKER].connect_url,
        blocked=brokers.BLOCKED.format(name="Fyers"),
        upload_href=f"/upload?broker={BROKER}",
        **extra,
    )


def _gate(request: Request, sess):
    trader = current_trader(request, sess)
    if trader is None:
        return None, RedirectResponse("/login", status_code=303)
    if not has_diagnosis_consent(sess, trader):
        return None, RedirectResponse("/consent", status_code=303)
    return trader, None


@router.get("/connect/fyers", response_class=HTMLResponse)
def connect_page(request: Request):
    with make_session(request.app.state.engine) as sess:
        trader, away = _gate(request, sess)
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
    agree: str = Form(None),
):
    if not require_csrf(request, csrf_token):
        return HTMLResponse("Form expired. Reload the page and try again.", status_code=403)
    with make_session(request.app.state.engine) as sess:
        trader, away = _gate(request, sess)
        if away is not None:
            return away
        assert trader is not None

        def refuse(sentence: str, status_code: int = 400):
            return _render(request, sess, trader, status_code=status_code, error=sentence)

        if not bc.has_grant_in_force(sess, trader):
            if agree != "yes":
                return refuse(NEED_AGREE)
            try:
                bc.grant(sess, trader)
            except cs.UnreviewedConsentText:
                sess.rollback()
                return refuse(NOT_OPEN, status_code=403)
        client_id = client_id.strip().upper()
        app_id, secret_id = app_id.strip(), secret_id.strip()
        if not CLIENT_ID.fullmatch(client_id):
            return refuse(BAD_CLIENT_ID)
        if not (APP_ID.fullmatch(app_id) and SECRET.fullmatch(secret_id)):
            return refuse(NO_KEYS)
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
        return _login(request, app_id)


@router.post("/connect/fyers/sign-in", response_class=HTMLResponse)
def sign_in(request: Request, csrf_token: str = Form(None)):
    """Sign in again with the kept app: one button, straight to Fyers' login."""
    if not require_csrf(request, csrf_token):
        return HTMLResponse("Form expired. Reload the page and try again.", status_code=403)
    with make_session(request.app.state.engine) as sess:
        trader, away = _gate(request, sess)
        if away is not None:
            return away
        assert trader is not None
        app = bc.app_for(sess, trader, BROKER, request.app.state.settings.file_key)
        if app is None:
            return RedirectResponse("/connect/fyers", status_code=303)
        return _login(request, app.api_key)


@router.get(CALLBACK, response_class=HTMLResponse)
def callback(request: Request):
    """Back from Fyers' login: exchange the auth code, check the account, keep the day's key."""
    with make_session(request.app.state.engine) as sess:
        trader, away = _gate(request, sess)
        if away is not None:
            return away
        assert trader is not None

        def refuse(sentence: str, status_code: int = 400):
            return _render(request, sess, trader, status_code=status_code, error=sentence)

        params = request.query_params
        if "state" not in params and "auth_code" not in params:
            # Opened by hand, not on the way back from Fyers: the tab is where to go.
            return RedirectResponse("/connect/fyers", status_code=303)
        if not hmac.compare_digest(params.get("state", ""), _state(request)):
            return refuse(STALE_LINK)
        auth_code = params.get("auth_code", "")
        if params.get("s", "ok") != "ok" or not AUTH_CODE.fullmatch(auth_code):
            return refuse(NOT_FINISHED)
        file_key = request.app.state.settings.file_key
        app = bc.app_for(sess, trader, BROKER, file_key)
        if app is None:
            return refuse(STALE_LINK)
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
            bc.store_key(sess, trader, BROKER, token, file_key, expires_at=fc.key_ends(token, now))
        except bc.NoConsentInForce:
            sess.rollback()
            return refuse(NOT_FINISHED)
        sess.commit()
    return RedirectResponse("/", status_code=303)


@router.post("/connect/fyers/disconnect", response_class=HTMLResponse)
def disconnect(request: Request, csrf_token: str = Form(None)):
    if not require_csrf(request, csrf_token):
        return HTMLResponse("Form expired. Reload the page and try again.", status_code=403)
    with make_session(request.app.state.engine) as sess:
        trader, away = _gate(request, sess)
        if away is not None:
            return away
        assert trader is not None
        # Fyers only: its day's key and its app go; another broker's connection and his
        # agreement to the broker text stay, so a Dhan or Zerodha connection keeps fetching.
        bc.forget_app(sess, trader, BROKER)
        sess.commit()
        return _render(request, sess, trader, notice=DISCONNECTED)
