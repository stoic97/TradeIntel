"""Connect Upstox: his own Upstox developer app, a sign-in on Upstox's page, and Scope fetches.

How Upstox connects is the founder's ruling of 18 Dec 2026 on the broker-connect epic: he makes a
free app on Upstox's developer site, gives Scope its key and secret once with his Upstox user id
(UCC), and signs in on Upstox's page each morning. Scope keeps the app's key and secret, encrypted
and never shown, until he disconnects or deletes his account, so signing in again is one button.

What a connect does, in order: the broker consent on the version in force is granted (his tap on
the consent's own title; a real account is refused while the text is an unreviewed draft); his app
is kept (``broker_connection.store_app``); he is sent to Upstox's sign-in with a ``state`` only his
session can make; Upstox sends him back to the callback with a code, which is exchanged
(``upstox_client``) for the day's token; the account Upstox says he signed in with must be the
user id he typed, or nothing is kept and the page says which account it was; and only then is the
day's token kept through ``store_key``, ending at 03:30 IST as Upstox's does. The first fetch runs
when he lands on home, as every later one does.

Step 3's two actions for Upstox live here too: ``POST /connect/upstox/fetch`` (the chip's Fetch
now) and ``GET /connect/upstox/disconnect`` (the chip's Disconnect, asked once on its own page).
Disconnecting Upstox removes Upstox alone: its day's token and its app; another broker's
connection and his agreement to the broker text stay.

The key and secret are credentials he copies from Upstox, not answers about his trading, so they
are pasted fields; every answer Scope asks of him stays a tap. None of them, nor the day's token,
is ever written into a page, a log line or an error; his user id is shown by its last four only.
"""

from __future__ import annotations

import hashlib
import hmac
import re
from datetime import UTC, datetime
from urllib.parse import urlencode

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import select

from services.production.accounts import auth
from services.production.accounts import broker_connection as bc
from services.production.accounts import consent as cs
from services.production.accounts import upstox_client as uc
from services.production.api import broker_chip, broker_fetch, brokers, fetch_gaps, formatting
from services.production.api import upstox_fetch as uf
from services.production.api.routes_broker_account import _back
from services.production.api.routes_consent import has_diagnosis_consent
from services.production.api.routes_identity import (
    current_session,
    current_trader,
    page,
    require_csrf,
)
from services.production.api.upstox_fetch import BROKER
from services.production.db import models as m
from services.production.db.session import make_session

router = APIRouter()

_LONGEST = 256
"""The longest key, secret or sign-in code taken from the form; anything longer is not one."""
USER_ID = re.compile(r"[A-Z0-9]{4,12}")
APP_VALUE = re.compile(rf"[A-Za-z0-9-]{{6,{_LONGEST}}}")
CODE = re.compile(rf"[A-Za-z0-9_-]{{4,{_LONGEST}}}")
CALLBACK = "/connect/upstox/callback"

INTRO = (
    "Connect your own free Upstox developer app. Scope reads your trades with it and nothing else."
)
TODAY_ONLY = (
    "Upstox gives an app today's trades with their times, and earlier trades without them. So "
    "connecting fills your record from today on, and your Upstox trade report fills the days "
    "before: upload it once."
)
STEPS_TITLE = "Make your app on Upstox · 5 steps, about two minutes"
STEPS = (
    "Sign in to Upstox developer apps with your usual Upstox account. Developer apps are free.",
    "Create a new app. Tap Create New App.",
    "Fill in the form. App name: Scope. Redirect URL: tap Copy above and paste it exactly (Upstox "
    "rejects even one extra slash). Postback URL: leave it empty. Description: Trade review with "
    "Scope.",
    "Copy your API key and secret. Accept the terms, tap Done and open the app. Copy the API Key, "
    "then reveal and copy the API Secret.",
    "Connect. Enter your Upstox user ID (UCC, on your Upstox profile), paste the key and secret, "
    "tap Continue to Upstox, and sign in. You come back here and your trades start loading.",
)
"""The five steps walked on 18 Dec 2026, in Scope's words (D9-signed on the ticket)."""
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
NEED_AGREE = "Tick the box to agree before you connect."
BAD_USER_ID = "That isn't an Upstox user ID. It's the short code (UCC) on your Upstox profile."
NO_KEYS = "Paste your app's API key and API secret."
OTHER_ACCOUNT = (
    "You signed in to Upstox with the account ending {signed}, not the one ending {typed}. "
    "Nothing was kept. Sign in with that account, or change the user ID here."
)
REJECTED = "Upstox did not accept that sign-in. Check the API key and secret, then try again."
UNREACHABLE = "We couldn't reach Upstox just now, so nothing was kept. Try again in a minute."
NOT_FINISHED = "Upstox didn't finish the sign-in, so nothing was kept. Try again."
STALE_LINK = "That sign-in has expired. Tap Continue to Upstox again."
DISCONNECTED = (
    "Disconnected. Scope deleted its copy of your Upstox key and your app's key and secret, and "
    "will fetch nothing more. Your record and reports stay as they are."
)


def _last4(user_id: str) -> str:
    return user_id[-4:]


def _state(request: Request) -> str:
    """A value only his signed-in session can make, carried through Upstox's sign-in and back."""
    secret = request.app.state.settings.secret_key
    form_token = auth.csrf_token(current_session(request), secret)
    mac = hmac.new(secret.encode(), f"upstox-sign-in:{form_token}".encode(), hashlib.sha256)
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
    readable = uf.open_to_traders()
    row = _connection(sess, trader) if readable else None
    app = _app_row(sess, trader) if readable else None
    try:
        cs.require_reviewed(cs.BROKER_PULL, development_data=trader.development_data)
        open_to_him = True
    except cs.UnreviewedConsentText:
        open_to_him = False
    return page(
        request,
        "connect/upstox.html",
        status_code=status_code,
        title="Connect Upstox",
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
        readable=readable,
        not_readable=NOT_READABLE,
        again_sentence=AGAIN,
        connected_line=CONNECTED_LINE,
        not_open=NOT_OPEN,
        redirect_url=_redirect_url(request),
        apps_url=brokers.BY_KEY[BROKER].connect_url,
        blocked=brokers.BLOCKED.format(name="Upstox"),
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


@router.get("/connect/upstox", response_class=HTMLResponse)
def connect_page(request: Request):
    with make_session(request.app.state.engine) as sess:
        trader, away = _gate(request, sess)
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

        if not uf.open_to_traders():
            return refuse(NOT_READABLE, status_code=403)
        if not bc.has_grant_in_force(sess, trader):
            if agree != "yes":
                return refuse(NEED_AGREE)
            try:
                bc.grant(sess, trader)
            except cs.UnreviewedConsentText:
                sess.rollback()
                return refuse(NOT_OPEN, status_code=403)
        user_id = user_id.strip().upper()
        api_key, api_secret = api_key.strip(), api_secret.strip()
        if not USER_ID.fullmatch(user_id):
            return refuse(BAD_USER_ID)
        if not (APP_VALUE.fullmatch(api_key) and APP_VALUE.fullmatch(api_secret)):
            return refuse(NO_KEYS)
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
        return RedirectResponse(
            uc.login_url(api_key, _redirect_url(request), _state(request)), status_code=303
        )


@router.post("/connect/upstox/sign-in", response_class=HTMLResponse)
def sign_in(request: Request, csrf_token: str = Form(None)):
    """Sign in again with the kept app: one button, straight to Upstox's sign-in."""
    if not require_csrf(request, csrf_token):
        return HTMLResponse("Form expired. Reload the page and try again.", status_code=403)
    with make_session(request.app.state.engine) as sess:
        trader, away = _gate(request, sess)
        if away is not None:
            return away
        assert trader is not None
        if not uf.open_to_traders():
            return _render(request, sess, trader, status_code=403)
        app = bc.app_for(sess, trader, BROKER, request.app.state.settings.file_key)
        if app is None:
            return RedirectResponse("/connect/upstox", status_code=303)
        return RedirectResponse(
            uc.login_url(app.api_key, _redirect_url(request), _state(request)), status_code=303
        )


@router.get(CALLBACK, response_class=HTMLResponse)
def callback(request: Request):
    """Back from Upstox's sign-in: exchange the code, check the account, keep the day's token."""
    with make_session(request.app.state.engine) as sess:
        trader, away = _gate(request, sess)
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
            return refuse(NOT_READABLE, status_code=403)  # no token is asked for or kept
        if not hmac.compare_digest(params.get("state", ""), _state(request)):
            return refuse(STALE_LINK)
        code = params.get("code", "")
        if not CODE.fullmatch(code):
            return refuse(NOT_FINISHED)
        file_key = request.app.state.settings.file_key
        app = bc.app_for(sess, trader, BROKER, file_key)
        if app is None:
            return refuse(STALE_LINK)
        transport = getattr(request.app.state, "upstox_transport", None)
        try:
            answer = uc.UpstoxClient(transport=transport).exchange(
                code, app.api_key, app.api_secret, _redirect_url(request)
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
    return RedirectResponse("/", status_code=303)


@router.post("/connect/upstox/disconnect", response_class=HTMLResponse)
def disconnect(request: Request, csrf_token: str = Form(None)):
    if not require_csrf(request, csrf_token):
        return HTMLResponse("Form expired. Reload the page and try again.", status_code=403)
    with make_session(request.app.state.engine) as sess:
        trader, away = _gate(request, sess)
        if away is not None:
            return away
        assert trader is not None
        # Upstox only: its day's token and its app go; another broker's connection and his
        # agreement to the broker text stay.
        bc.forget_app(sess, trader, BROKER)
        sess.commit()
        return _render(request, sess, trader, notice=DISCONNECTED)


@router.post("/connect/upstox/fetch")
def fetch_now(request: Request, csrf_token: str = Form(None), back: str = Form("/")):
    """The chip's Fetch now for Upstox: the same fetch as opening Scope, with no wait."""
    if not require_csrf(request, csrf_token):
        return HTMLResponse("Form expired. Reload the page and try again.", status_code=403)
    with make_session(request.app.state.engine) as sess:
        trader, away = _gate(request, sess)
        if away is not None:
            return away
        assert trader is not None
        answer = uf.fetch_now(request, sess, trader)
    if answer == broker_fetch.AGAIN:
        return RedirectResponse(uf.RECONNECT, status_code=303)
    if answer == broker_fetch.NONE:
        return RedirectResponse("/connect/upstox", status_code=303)
    query = urlencode({"fetch": answer, "broker": BROKER})
    return RedirectResponse(f"{_back(back)}?{query}", status_code=303)


@router.get("/connect/upstox/disconnect", response_class=HTMLResponse)
def ask_before_disconnect(request: Request):
    """The chip's Disconnect for Upstox, asked once on a page of its own: no browser pop-up."""
    with make_session(request.app.state.engine) as sess:
        _, away = _gate(request, sess)
        if away is not None:
            return away
    name = brokers.BY_KEY[BROKER].name
    return page(
        request,
        "connect/disconnect.html",
        title=broker_chip.DISCONNECT.format(broker=name),
        ask=broker_chip.ASK.format(broker=name),
        where="/connect/upstox",
    )
