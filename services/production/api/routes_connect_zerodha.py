"""Connect Zerodha: his own Kite Connect app, a sign-in on Zerodha's page, and Scope fetches.

How Zerodha connects is the founder's ruling of 18 Dec 2026 on the broker-connect epic: he makes a
free Kite Connect Personal app, gives Scope its key and secret once with his client id, and signs in
on Zerodha's page each morning. Scope keeps the app's key and secret, encrypted and never shown,
until he disconnects or deletes his account, so signing in again is one button.

What a connect does, in order: the broker consent on the version in force is granted (his tap on
the consent's own title; a real account is refused while the text is an unreviewed draft); his app
is kept (``broker_connection.store_app``); he is sent to Kite's login with a ``state`` only his
session can make; Kite sends him back to the callback with a request token, which is exchanged
(``kite_client``) for the day's key; the account Kite says he signed in with must be the client id
he typed, or nothing is kept and the page says which account it was; and only then is the day's
key kept through ``store_key``, ending at 06:00 IST as Kite's does. The first fetch runs when he
lands on home, as every later one does.

The key and secret are credentials he copies from Zerodha, not answers about his trading, so they
are pasted fields; every answer Scope asks of him stays a tap. None of them, nor the day's key, is
ever written into a page, a log line or an error; his client id is shown by its last four only.
"""

from __future__ import annotations

import hashlib
import hmac
import re
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import select

from services.production.accounts import auth
from services.production.accounts import broker_connection as bc
from services.production.accounts import consent as cs
from services.production.accounts import kite_client as kc
from services.production.api import brokers, fetch_gaps, formatting
from services.production.api.routes_consent import has_diagnosis_consent
from services.production.api.routes_identity import (
    current_session,
    current_trader,
    page,
    require_csrf,
)
from services.production.api.zerodha_fetch import BROKER
from services.production.db import models as m
from services.production.db.session import make_session

router = APIRouter()

IST = ZoneInfo("Asia/Kolkata")
CLIENT_ID = re.compile(r"[A-Z]{1,4}[0-9]{2,6}")
APP_VALUE = re.compile(r"[A-Za-z0-9]{6,64}")
"""An app key, secret or request token: Kite's are letters and digits, 16 to 32 long."""
CALLBACK = "/connect/zerodha/callback"

INTRO = "Connect your own free Kite Connect app. Scope reads your trades with it and nothing else."
TODAY_ONLY = (
    "Zerodha lets an app read only today's trades. So connecting fills your record from today "
    "on, and your Console tradebook fills the days before: upload it once."
)
STEPS_TITLE = "Make your app on Zerodha · 5 steps, about two minutes"
STEPS = (
    "Sign in to the Kite developer console. It is a separate account from your Kite login: sign "
    "up with the email on your Zerodha account, or log in if you have one.",
    "Create a free Personal app. On My Apps, tap Create new app and choose Kite Connect Personal. "
    "It's free; you don't need the paid plan.",
    "Fill in the form. App name: Scope. Zerodha client ID: yours, from your Kite profile; enter it "
    "here too. Redirect URL: tap Copy above and paste it exactly (Kite rejects even one extra "
    "slash). Postback URL: leave it empty. Description: Trade review with Scope.",
    "Copy your API key and secret. Accept the terms, tap Create and open the app. Copy the API "
    "key, then tap Show API secret and copy it. If the secret isn't there yet, wait a minute and "
    "reload.",
    "Connect. Paste both here, tap Continue to Zerodha, and sign in with your password and 2FA. "
    "You come back here and your trades start loading.",
)
"""The five steps walked on 18 Dec 2026, in Scope's words (D9-signed on the ticket)."""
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
NEED_AGREE = "Tick the box to agree before you connect."
BAD_CLIENT_ID = (
    "That isn't a Zerodha client ID. It's the short code on your Kite profile, letters then digits."
)
NO_KEYS = "Paste your app's API key and API secret."
OTHER_ACCOUNT = (
    "You signed in to Zerodha with the account ending {signed}, not the one ending {typed}. "
    "Nothing was kept. Sign in with that account, or change the client ID here."
)
REJECTED = "Zerodha did not accept that sign-in. Check the API key and secret, then try again."
UNREACHABLE = "We couldn't reach Zerodha just now, so nothing was kept. Try again in a minute."
NOT_FINISHED = "Zerodha didn't finish the sign-in, so nothing was kept. Try again."
STALE_LINK = "That sign-in has expired. Tap Continue to Zerodha again."
DISCONNECTED = (
    "Disconnected. Scope deleted its copy of your Zerodha key and your app's key and secret, and "
    "will fetch nothing more. Your record and reports stay as they are."
)


def _last4(client_id: str) -> str:
    return client_id[-4:]


def _state(request: Request) -> str:
    """A value only his signed-in session can make, carried through Kite's login and back."""
    secret = request.app.state.settings.secret_key
    form_token = auth.csrf_token(current_session(request), secret)
    mac = hmac.new(secret.encode(), f"kite-sign-in:{form_token}".encode(), hashlib.sha256)
    return mac.hexdigest()[:32]


def _redirect_url(request: Request) -> str:
    """Scope's own callback, as he pastes it into his app: the address this request came to."""
    return str(request.base_url).rstrip("/") + CALLBACK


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
        "connect/zerodha.html",
        status_code=status_code,
        title="Connect Zerodha",
        connected=row is not None,
        sign_in_again=row is None and app is not None and open_to_him,
        account_end=_last4(app.client_id) if app is not None else None,
        last_fetched=formatting.local_day(row.last_fetched_at)
        if row is not None and row.last_fetched_at is not None
        else None,
        key_ends=formatting.local_day(row.key_expires_at) if row is not None else None,
        open_to_him=open_to_him,
        agreed=bc.has_grant_in_force(sess, trader, BROKER),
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
        console_url=brokers.BY_KEY[BROKER].connect_url,
        blocked=brokers.BLOCKED.format(name="Zerodha"),
        upload_href=f"/upload?broker={BROKER}",
        open_url=brokers.BY_KEY[BROKER].open_url,
        **extra,
    )


def _gate(request: Request, sess):
    trader = current_trader(request, sess)
    if trader is None:
        return None, RedirectResponse("/login", status_code=303)
    if not has_diagnosis_consent(sess, trader):
        return None, RedirectResponse("/consent", status_code=303)
    return trader, None


@router.get("/connect/zerodha", response_class=HTMLResponse)
def connect_page(request: Request):
    with make_session(request.app.state.engine) as sess:
        trader, away = _gate(request, sess)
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

        if not bc.has_grant_in_force(sess, trader, BROKER):
            if agree != "yes":
                return refuse(NEED_AGREE)
            try:
                bc.grant(sess, trader)
            except cs.UnreviewedConsentText:
                sess.rollback()
                return refuse(NOT_OPEN, status_code=403)
        client_id = client_id.strip().upper()
        api_key, api_secret = api_key.strip(), api_secret.strip()
        if not CLIENT_ID.fullmatch(client_id):
            return refuse(BAD_CLIENT_ID)
        if not (APP_VALUE.fullmatch(api_key) and APP_VALUE.fullmatch(api_secret)):
            return refuse(NO_KEYS)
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
        return RedirectResponse(kc.login_url(api_key, _state(request)), status_code=303)


@router.post("/connect/zerodha/sign-in", response_class=HTMLResponse)
def sign_in(request: Request, csrf_token: str = Form(None)):
    """Sign in again with the kept app: one button, straight to Kite's login."""
    if not require_csrf(request, csrf_token):
        return HTMLResponse("Form expired. Reload the page and try again.", status_code=403)
    with make_session(request.app.state.engine) as sess:
        trader, away = _gate(request, sess)
        if away is not None:
            return away
        assert trader is not None
        app = bc.app_for(sess, trader, BROKER, request.app.state.settings.file_key)
        if app is None:
            return RedirectResponse("/connect/zerodha", status_code=303)
        return RedirectResponse(kc.login_url(app.api_key, _state(request)), status_code=303)


@router.get(CALLBACK, response_class=HTMLResponse)
def callback(request: Request):
    """Back from Kite's login: exchange the request token, check the account, keep the day's key."""
    with make_session(request.app.state.engine) as sess:
        trader, away = _gate(request, sess)
        if away is not None:
            return away
        assert trader is not None

        def refuse(sentence: str, status_code: int = 400):
            return _render(request, sess, trader, status_code=status_code, error=sentence)

        params = request.query_params
        if "state" not in params and "request_token" not in params:
            # Opened by hand, not on the way back from Kite: the tab is where to go.
            return RedirectResponse("/connect/zerodha", status_code=303)
        if not hmac.compare_digest(params.get("state", ""), _state(request)):
            return refuse(STALE_LINK)
        request_token = params.get("request_token", "")
        if params.get("status") != "success" or not APP_VALUE.fullmatch(request_token):
            return refuse(NOT_FINISHED)
        file_key = request.app.state.settings.file_key
        app = bc.app_for(sess, trader, BROKER, file_key)
        if app is None:
            return refuse(STALE_LINK)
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
        now = datetime.now(UTC)
        try:
            bc.store_key(
                sess,
                trader,
                BROKER,
                str(session["access_token"]),
                file_key,
                expires_at=kc.next_six_am(now),
            )
        except bc.NoConsentInForce:
            sess.rollback()
            return refuse(NOT_FINISHED)
        sess.commit()
    return RedirectResponse("/", status_code=303)


@router.post("/connect/zerodha/disconnect", response_class=HTMLResponse)
def disconnect(request: Request, csrf_token: str = Form(None)):
    if not require_csrf(request, csrf_token):
        return HTMLResponse("Form expired. Reload the page and try again.", status_code=403)
    with make_session(request.app.state.engine) as sess:
        trader, away = _gate(request, sess)
        if away is not None:
            return away
        assert trader is not None
        # Zerodha only: its day's key and its app go, and the withdrawal is for Zerodha alone;
        # another broker's connection and his agreement for it stay, so it keeps fetching.
        bc.disconnect(sess, trader, BROKER)
        sess.commit()
        return _render(request, sess, trader, notice=DISCONNECTED)
