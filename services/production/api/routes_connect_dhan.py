"""Connect Dhan: paste a token, see the connection, connect again, disconnect.

The connect is Dhan's access token, pasted with his Client ID. It is the one way that keeps
nothing longer-lived than Dhan's own daily key: Dhan's API-key flow needs his 12-month app secret
on every sign-in, which the consent and ruling B forbid Scope to keep (decided on the ticket).

What a connect does, in order: the broker consent on the version in force is granted (his tap on
the consent's own title; a real account is refused while the text is an unreviewed draft), the
token is matched to the Client ID he typed, Dhan's profile call is asked whether the token works,
and only then is it kept, encrypted, through ``broker_connection.store_key``, with the token's own
expiry. The first fetch runs when he lands on home, as every later one does.

The token is a credential he copies from Dhan, not an answer about his trading, so it is a
pasted field; every answer Scope asks of him stays a tap. It is never written back into a page,
never logged, and never in an error.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import select

from services.production.accounts import broker_connection as bc
from services.production.accounts import consent as cs
from services.production.accounts import dhan_client as dc
from services.production.api import formatting
from services.production.api.broker_fetch import BROKER
from services.production.api.brokers import BLOCKED, BY_KEY
from services.production.api.routes_consent import has_diagnosis_consent
from services.production.api.routes_identity import current_trader, page, require_csrf
from services.production.db import models as m
from services.production.db.session import make_session

router = APIRouter()

CLIENT_ID = re.compile(r"\d{5,20}")
MAX_TOKEN = 4 * 1024  # a Dhan token is a few hundred characters; anything far longer is not one
ASSUMED_LIFE = timedelta(hours=24)
"""Used only when a token carries no expiry of its own: Dhan's documented 24 hours."""

NOT_OPEN = "Connecting Dhan isn't open yet. Upload your tradebook in the meantime."
NEED_AGREE = "Tick the box to agree before you connect."
BAD_CLIENT_ID = "That isn't a Dhan Client ID. It's the number on Dhan's API page, digits only."
NO_TOKEN = "Paste your Dhan access token."
OTHER_ACCOUNT = "That token belongs to a different Dhan account from this Client ID."
REJECTED = "Dhan did not accept that token. Make a new one on Dhan and paste it here."
UNREACHABLE = "We couldn't reach Dhan just now, so nothing was kept. Try again in a minute."
EXPIRED_ALREADY = "That token has already ended. Make a new one on Dhan and paste it here."
DISCONNECTED = (
    "Disconnected. Scope deleted its copy of your Dhan key and will fetch nothing more. "
    "Your record and reports stay as they are."
)
INTRO = (
    "Paste a Dhan access token and your Client ID. Scope reads your trades with it and nothing "
    "else."
)
STEPS = (
    "Open Dhan's API page: log in to Dhan Web, then your name (top right), My Profile, "
    "DhanHQ Trading APIs. No developer sign-up is needed.",
    "Generate an access token. Leave the switch on Access Token. Application name: Scope. "
    "Postback URL: leave it empty.",
    "Tap Generate Access Token, then copy the token with its copy icon and your Client ID from "
    "the same page. Paste both here and tap Connect Dhan.",
)
"""The three Dhan steps walked on 18 Dec 2026, in Scope's words (the founder's ruling of 18 Dec)."""
FOOTER = (
    "Scope only reads your trades. It never places, changes or cancels an order. When your "
    "token expires, you paste a fresh one here."
)
AGAIN_HOW = "Make a new token on Dhan and paste it here."
AGAIN = "When Dhan's key expires, we delete our copy and ask you to connect again."
"""Consent version 2's second sentence, D9-signed by rikk on 11 Dec 2026 (key-lifecycle ticket)."""


def _kept_row(sess, trader: m.Trader) -> m.BrokerConnection | None:
    """His Dhan row, with a key or with only the account it was for (a lapsed key)."""
    return sess.scalars(
        select(m.BrokerConnection).where(
            m.BrokerConnection.trader_id == trader.id, m.BrokerConnection.broker == BROKER
        )
    ).first()


def _connection(sess, trader: m.Trader) -> m.BrokerConnection | None:
    """His Dhan connection: a row whose key has lapsed is not one."""
    row = _kept_row(sess, trader)
    return None if row is None or bc.lapsed(row) else row


def _dhan_terms() -> cs.BrokerTerms:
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
        "connect/dhan.html",
        status_code=status_code,
        title="Connect Dhan",
        connected=row is not None,
        last_fetched=formatting.local_day(row.last_fetched_at)
        if row is not None and row.last_fetched_at is not None
        else None,
        key_ends=formatting.local_day(row.key_expires_at) if row is not None else None,
        open_to_him=open_to_him,
        agreed=bc.has_grant_in_force(sess, trader, BROKER),
        consent=cs.BROKER_PULL,
        dhan=_dhan_terms(),
        again_sentence=AGAIN,
        not_open=NOT_OPEN,
        intro=INTRO,
        steps=STEPS,
        footer=FOOTER,
        again_how=AGAIN_HOW,
        open_url=BY_KEY[BROKER].connect_url or BY_KEY[BROKER].open_url,
        blocked=BLOCKED.format(name=BY_KEY[BROKER].name),
        **extra,
    )


def _gate(request: Request, sess):
    trader = current_trader(request, sess)
    if trader is None:
        return None, RedirectResponse("/login", status_code=303)
    if not has_diagnosis_consent(sess, trader):
        return None, RedirectResponse("/consent", status_code=303)
    return trader, None


@router.get("/connect/dhan", response_class=HTMLResponse)
def connect_page(request: Request):
    with make_session(request.app.state.engine) as sess:
        trader, away = _gate(request, sess)
        if away is not None:
            return away
        assert trader is not None
        return _render(request, sess, trader, again=request.query_params.get("again") == "1")


@router.post("/connect/dhan", response_class=HTMLResponse)
def connect(
    request: Request,
    csrf_token: str = Form(None),
    client_id: str = Form(""),
    token: str = Form(""),
    agree: str = Form(None),
    again: str = Form(""),
):
    if not require_csrf(request, csrf_token):
        return HTMLResponse("Form expired. Reload the page and try again.", status_code=403)
    with make_session(request.app.state.engine) as sess:
        trader, away = _gate(request, sess)
        if away is not None:
            return away
        assert trader is not None

        def refuse(sentence: str, status_code: int = 400):
            return _render(
                request, sess, trader, status_code=status_code, error=sentence, again=again == "1"
            )

        if not bc.has_grant_in_force(sess, trader, BROKER):
            if agree != "yes":
                return refuse(NEED_AGREE)
            try:
                bc.grant(sess, trader)
            except cs.UnreviewedConsentText:
                sess.rollback()
                return refuse(NOT_OPEN, status_code=403)
        client_id, token = client_id.strip(), token.strip()
        kept = _kept_row(sess, trader)
        if again == "1" and kept is not None and kept.account:
            # Reconnecting from his accounts list: the account is the one being reconnected, shown
            # locked there, so a Client ID sent with it is not read.
            client_id = kept.account
        if not CLIENT_ID.fullmatch(client_id):
            return refuse(BAD_CLIENT_ID)
        if not token or len(token) > MAX_TOKEN:
            return refuse(NO_TOKEN)
        facts = dc.token_facts(token)
        if facts.client_id is not None and facts.client_id != client_id:
            return refuse(OTHER_ACCOUNT)
        transport = getattr(request.app.state, "dhan_transport", None)
        try:
            profile = dc.DhanClient(token, transport=transport).profile()
        except dc.TokenRejected:
            return refuse(REJECTED)
        except dc.DhanError:
            return refuse(UNREACHABLE, status_code=503)
        answered = str(profile.get("dhanClientId") or "")
        if answered and answered != client_id:
            return refuse(OTHER_ACCOUNT)
        now = datetime.now(UTC)
        expires_at = facts.expires_at or now + ASSUMED_LIFE
        if expires_at <= now:
            return refuse(EXPIRED_ALREADY)
        bc.store_key(
            sess,
            trader,
            BROKER,
            token,
            request.app.state.settings.file_key,
            expires_at=expires_at,
            account=client_id,
        )
        sess.commit()
    # Home runs the first fetch, and ``connected`` asks it to say what that fetch brought.
    return RedirectResponse(f"/?connected={BROKER}", status_code=303)


@router.post("/connect/dhan/disconnect", response_class=HTMLResponse)
def disconnect(request: Request, csrf_token: str = Form(None)):
    if not require_csrf(request, csrf_token):
        return HTMLResponse("Form expired. Reload the page and try again.", status_code=403)
    with make_session(request.app.state.engine) as sess:
        trader, away = _gate(request, sess)
        if away is not None:
            return away
        assert trader is not None
        bc.disconnect(sess, trader, BROKER)
        sess.commit()
        return _render(request, sess, trader, notice=DISCONNECTED)
