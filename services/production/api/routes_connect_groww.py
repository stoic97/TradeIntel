"""Connect Groww: paste a token, see the connection, connect again, fetch now, disconnect.

The connect is Groww's access token, from his API keys page, pasted with his Groww client code
(his UCC), as the founder ruled on 18 Dec on the broker-connect epic. Groww's trading API needs
Groww's paid plan and gives the day's orders only, so the tab says both before he connects, and
that his order-history download fills the days before.

What a connect does, in order: the broker consent on the version in force is granted (his tap on
the consent's own title; a real account is refused while the text is an unreviewed draft), Groww's
profile call is asked whether the token works and whose it is, the UCC it names must be the client
code he typed, and only then is the token kept, encrypted, through ``broker_connection.store_key``,
until 06:00 IST, when Groww ends it. The first fetch runs when he lands on home.

The token is a credential he copies from Groww, not an answer about his trading, so it is a pasted
field; every answer Scope asks of him stays a tap. It is never written back into a page, never
logged, and never in an error. Disconnect removes his Groww connection only: another broker's
connection, and his agreement to the broker text, stay.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from urllib.parse import urlencode

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import select

from services.production.accounts import broker_connection as bc
from services.production.accounts import consent as cs
from services.production.accounts import groww_client as gc
from services.production.api import broker_chip, broker_fetch, brokers, formatting
from services.production.api import groww_fetch as gw
from services.production.api.routes_broker_account import _back
from services.production.api.routes_consent import has_diagnosis_consent
from services.production.api.routes_identity import current_trader, page, require_csrf
from services.production.db import models as m
from services.production.db.session import make_session

router = APIRouter()

BROKER = gw.BROKER
CLIENT_CODE = re.compile(r"[A-Za-z0-9]{4,20}")
MAX_TOKEN = 8 * 1024  # a Groww token is a few hundred characters; anything far longer is not one
API_KEYS = "https://groww.in/trade-api/api-keys"

NOT_OPEN = "Connecting Groww isn't open yet. Upload your order history in the meantime."
NEED_AGREE = "Tick the box to agree before you connect."
BAD_CLIENT_ID = (
    "That isn't a Groww client code. It's your UCC under Profile, then Trading preferences, "
    "letters and digits only."
)
NO_TOKEN = "Paste your Groww access token."
OTHER_ACCOUNT = "That token belongs to a different Groww account from this client code."
REJECTED = "Groww did not accept that token. Make a new one on Groww and paste it here."
UNREACHABLE = "We couldn't reach Groww just now, so nothing was kept. Try again in a minute."
DISCONNECTED = (
    "Disconnected. Scope deleted its copy of your Groww key and will fetch nothing more. "
    "Your record and reports stay as they are."
)
INTRO = (
    "Paste a Groww access token and your Groww client code. Scope reads your trades with it and "
    "nothing else."
)
PAID = (
    "Groww's trading API needs Groww's paid Trading API plan. Without it, Groww won't make a token."
)
FROM_TODAY = (
    "Connecting fills your record from today on. Groww's API gives the day's orders only, so your "
    "earlier trades come from your Groww order history file, on the Upload a file tab."
)
STEPS_TITLE = "Make a token on Groww · 3 steps, about two minutes"
STEPS = (
    "Open Groww's API keys page and log in. If Groww asks you to turn on the Trade API first, "
    "accept it and come back to API keys.",
    "Generate an access token and name it Scope. Copy the token.",
    "Paste the token here with your Groww client code (your UCC, under Profile, then Trading "
    "preferences), then tap Connect Groww.",
)
"""The three Groww steps walked on 18 Dec 2026, in Scope's words (D9-signed on the ticket)."""
FOOTER = (
    "Scope only reads your trades. It never places, changes or cancels an order. Groww's token "
    "ends at 6am each day; then you paste a fresh one here."
)
AGAIN_HOW = "Make a new token on Groww and paste it here."
AGAIN = "When your broker's key expires, we delete our copy and ask you to connect again."
"""Consent version 3's sentence (signed on the consent ticket), said as he connects again."""


def _connection(sess, trader: m.Trader) -> m.BrokerConnection | None:
    return sess.scalars(
        select(m.BrokerConnection).where(
            m.BrokerConnection.trader_id == trader.id, m.BrokerConnection.broker == BROKER
        )
    ).first()


def _terms() -> cs.BrokerTerms:
    return next(b for b in cs.BROKER_PULL.brokers if b.key == BROKER)


def _render(request: Request, sess, trader: m.Trader, *, status_code: int = 200, **extra):
    row = _connection(sess, trader)
    try:
        cs.require_reviewed(cs.BROKER_PULL, development_data=trader.development_data)
        open_to_him = True
    except cs.UnreviewedConsentText:
        open_to_him = False
    return page(
        request,
        "connect/groww.html",
        status_code=status_code,
        title="Connect Groww",
        connected=row is not None,
        last_fetched=formatting.local_day(row.last_fetched_at)
        if row is not None and row.last_fetched_at is not None
        else None,
        key_ends=formatting.local_day(row.key_expires_at) if row is not None else None,
        open_to_him=open_to_him,
        agreed=bc.has_grant_in_force(sess, trader),
        consent=cs.BROKER_PULL,
        groww=_terms(),
        again_sentence=AGAIN,
        not_open=NOT_OPEN,
        intro=INTRO,
        paid=PAID,
        from_today=FROM_TODAY,
        steps_title=STEPS_TITLE,
        steps=STEPS,
        footer=FOOTER,
        again_how=AGAIN_HOW,
        api_keys=API_KEYS,
        blocked=brokers.BLOCKED.format(name="Groww"),
        **extra,
    )


def _gate(request: Request, sess):
    trader = current_trader(request, sess)
    if trader is None:
        return None, RedirectResponse("/login", status_code=303)
    if not has_diagnosis_consent(sess, trader):
        return None, RedirectResponse("/consent", status_code=303)
    return trader, None


@router.get("/connect/groww", response_class=HTMLResponse)
def connect_page(request: Request):
    with make_session(request.app.state.engine) as sess:
        trader, away = _gate(request, sess)
        if away is not None:
            return away
        assert trader is not None
        return _render(request, sess, trader, again=request.query_params.get("again") == "1")


@router.post("/connect/groww", response_class=HTMLResponse)
def connect(
    request: Request,
    csrf_token: str = Form(None),
    client_id: str = Form(""),
    token: str = Form(""),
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
        client_id, token = client_id.strip(), token.strip()
        if not CLIENT_CODE.fullmatch(client_id):
            return refuse(BAD_CLIENT_ID)
        if not token or len(token) > MAX_TOKEN:
            return refuse(NO_TOKEN)
        transport = getattr(request.app.state, "groww_transport", None)
        try:
            profile = gc.GrowwClient(token, transport=transport).profile()
        except gc.TokenRejected:
            return refuse(REJECTED)
        except gc.GrowwError:
            return refuse(UNREACHABLE, status_code=503)
        answered = str(profile.get("ucc") or "")
        if answered.upper() != client_id.upper():
            return refuse(OTHER_ACCOUNT)
        bc.store_key(
            sess,
            trader,
            BROKER,
            token,
            request.app.state.settings.file_key,
            expires_at=gc.expires_at(datetime.now(UTC)),
            account=answered,
        )
        sess.commit()
    return RedirectResponse(f"/?connected={BROKER}", status_code=303)


@router.get("/connect/groww/disconnect", response_class=HTMLResponse)
def ask_before_disconnect(request: Request):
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
        where=broker_chip.WHERE[BROKER],
    )


@router.post("/connect/groww/disconnect", response_class=HTMLResponse)
def disconnect(request: Request, csrf_token: str = Form(None)):
    if not require_csrf(request, csrf_token):
        return HTMLResponse("Form expired. Reload the page and try again.", status_code=403)
    with make_session(request.app.state.engine) as sess:
        trader, away = _gate(request, sess)
        if away is not None:
            return away
        assert trader is not None
        # Groww only: its token goes; another broker's connection and his agreement stay.
        bc.forget_app(sess, trader, BROKER)
        sess.commit()
        return _render(request, sess, trader, notice=DISCONNECTED)


@router.post("/connect/groww/fetch")
def fetch_now(request: Request, csrf_token: str = Form(None), back: str = Form("/")):
    """The chip's Fetch now for Groww: the same fetch as opening Scope, with no wait."""
    if not require_csrf(request, csrf_token):
        return HTMLResponse("Form expired. Reload the page and try again.", status_code=403)
    with make_session(request.app.state.engine) as sess:
        trader, away = _gate(request, sess)
        if away is not None:
            return away
        assert trader is not None
        answer = gw.fetch_now(request, sess, trader)
    if answer == broker_fetch.AGAIN:
        return RedirectResponse(gw.RECONNECT, status_code=303)
    if answer == broker_fetch.NONE:
        return RedirectResponse("/connect/groww", status_code=303)
    query = urlencode({"fetch": answer, "broker": BROKER})
    return RedirectResponse(f"{_back(back)}?{query}", status_code=303)
