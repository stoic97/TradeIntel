"""Connect Dhan: paste a token, see the connection, connect again, disconnect.

The connect is Dhan's access token, pasted with his Client ID. It is the one way that keeps
nothing longer-lived than Dhan's own daily key: Dhan's API-key flow needs his 12-month app secret
on every sign-in, which the consent and ruling B forbid Scope to keep (decided on the ticket).

What a connect does, in order: a real account is refused while the broker consent is an
unreviewed draft (before anything is sent to Dhan), the Client ID is checked by the Connect
registry's rule (``connect_guides.check_client_id``), the same account already connected is
said so and left as it is, the token is matched to the Client ID he typed, Dhan's profile
call is asked whether the token works, and only then is the broker consent on the version in
force granted and the token kept, encrypted, through ``broker_connection.store_key``, with the
token's own expiry, in one commit. Pressing Connect is
his agreement (founder's ruling of 20 Dec 2026 on the epic): the page states what he agrees to
above the button, with the full text one tap away, and there is no tick. A connect that fails a
check records no grant and keeps nothing. Then step 3, the Syncing page
(``connect_sync``), runs the first fetch while he watches and sends him on to his review.

The token is a credential he copies from Dhan, not an answer about his trading, so it is a
pasted field; every answer Scope asks of him stays a tap. It is never written back into a page,
never logged, and never in an error.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import select

from services.production.accounts import broker_connection as bc
from services.production.accounts import consent as cs
from services.production.accounts import dhan_client as dc
from services.production.api import connect_guides, connect_sync, formatting
from services.production.api.broker_fetch import BROKER
from services.production.api.routes_consent import has_diagnosis_consent
from services.production.api.routes_identity import current_trader, page, require_csrf
from services.production.db import models as m
from services.production.db.session import make_session

router = APIRouter()

MAX_TOKEN = 4 * 1024  # a Dhan token is a few hundred characters; anything far longer is not one
ASSUMED_LIFE = timedelta(hours=24)
"""Used only when a token carries no expiry of its own: Dhan's documented 24 hours."""

NOT_OPEN = "Connecting Dhan isn't open yet. Upload your tradebook in the meantime."
NO_TOKEN = "Paste your Dhan access token."
OTHER_ACCOUNT = "That token belongs to a different Dhan account from this Client ID."
REJECTED = f"{connect_guides.failed(BROKER)} {connect_guides.fresh_token(BROKER)}"
"""Dhan refused the token (its DH-901: the client ID or the token is wrong, or it has ended)."""
UNREACHABLE = "We couldn't reach Dhan just now, so nothing was kept. Try again in a minute."
EXPIRED_ALREADY = "That token has already ended. Generate a fresh token on Dhan and paste it here."
DISCONNECTED = (
    "Disconnected. Scope deleted its copy of your Dhan key and will fetch nothing more. "
    "Your record and reports stay as they are."
)
CONNECTED_LINE = "Scope fetches your new trades each time you open it."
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
    again = bool(extra.pop("again", False))
    try:
        cs.require_reviewed(cs.BROKER_PULL, development_data=trader.development_data)
        open_to_him = True
    except cs.UnreviewedConsentText:
        open_to_him = False
    return page(
        request,
        "connect/broker.html",
        status_code=status_code,
        title="Connect Dhan",
        connected=row is not None,
        last_fetched=formatting.local_day(row.last_fetched_at)
        if row is not None and row.last_fetched_at is not None
        else None,
        key_ends=formatting.local_day(row.key_expires_at) if row is not None else None,
        open_to_him=open_to_him,
        consent=cs.BROKER_PULL,
        terms=_dhan_terms(),
        f=connect_guides.frame_for(BROKER, str(request.base_url)),
        heading="Connect Dhan again" if again else "Connect Dhan",
        lead=f"{AGAIN} {AGAIN_HOW}" if again else None,
        connected_line=CONNECTED_LINE,
        not_open=NOT_OPEN,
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
            error = connect_guides.refusal(BROKER, sentence)
            return _render(
                request, sess, trader, status_code=status_code, error=error, again=again == "1"
            )

        # Dhan's own grant: after a Dhan-only disconnect another broker's grant still stands, and
        # reconnecting Dhan records a new grant for it.
        agreeing = not bc.has_grant_in_force(sess, trader, BROKER)
        if agreeing:
            try:
                cs.require_reviewed(cs.BROKER_PULL, development_data=trader.development_data)
            except cs.UnreviewedConsentText:
                return refuse(NOT_OPEN, status_code=403)
        kept = _kept_row(sess, trader)
        if again == "1" and kept is not None and kept.account:
            # Reconnecting from his accounts list: the account is the one being reconnected, shown
            # locked there, so a Client ID sent with it is not read.
            client_id = kept.account
        try:  # the registry's check, before anything is sent to Dhan
            client_id = connect_guides.check_client_id(BROKER, client_id)
        except connect_guides.ClientIdRefused as why:
            return refuse(why.sentence)
        # This Dhan account connected now, with a key that has not ended: a second press keeps
        # the one he has and sends nothing to Dhan.
        if bc.live_account(sess, trader, BROKER) == client_id:
            return refuse(connect_guides.already_connected(BROKER, client_id), status_code=409)
        token = token.strip()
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
        if agreeing:
            bc.grant(sess, trader)  # his press of Connect, recorded on the version in force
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
        # Step 3: the Syncing page runs the first fetch and says what it brought.
        return connect_sync.signed_in(request, trader, BROKER)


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
