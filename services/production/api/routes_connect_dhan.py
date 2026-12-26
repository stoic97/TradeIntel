"""Connect Dhan: paste a token, or his own API key and Dhan's sign-in; connect again; disconnect.

The first way, shown first, is Dhan's access token, pasted with his Client ID. It keeps nothing
longer-lived than Dhan's own daily key.

The second way is his own Dhan API key, for a trader whose Dhan page puts him on
the API Key side. He pastes its key and secret once, with his Client ID; the Redirect URL he
types into Dhan's form is Scope's callback, given in a box he copies from. Scope asks Dhan for a
consent with that key (``dhan_client.DhanConsent.generate``), which also checks the key and
secret before anything is kept, keeps his app encrypted (``broker_connection.store_app``), and
sends him to Dhan's consent login, where he signs in with his password and TOTP. Dhan sends him
back to ``CALLBACK`` with a ``tokenId``, which is exchanged on this server for the day's token
(``consume``); he never sees or pastes a token. The account Dhan says signed in must be the Client
ID he typed, or nothing is kept. Each day after that, "Sign in on Dhan again" is one button and
Dhan's sign-in.

Keeping an app's key and secret is a promise the consent must make: version 3.1, in force, makes
it for Zerodha, Upstox and Fyers only, so this way stays closed (``api_key_open``) until version
3.2, which names Dhan in that sentence, is switched on. Until then a press sends nothing to Dhan.

Dhan's return carries no state of Scope's, so the sign-in is bound to the session that started
it by a signed, short-lived cookie (``PENDING_COOKIE``): the session's sign-in state
(``connect_sign_in.state``) and the consent Dhan gave. A return without it, from another session,
or after it has ended, is lost and nothing is asked of Dhan; the cookie goes with the first
return, so a tokenId is taken once.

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

import re
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from itsdangerous import BadSignature, URLSafeTimedSerializer
from sqlalchemy import select

from services.production.accounts import broker_connection as bc
from services.production.accounts import consent as cs
from services.production.accounts import dhan_client as dc
from services.production.api import (
    connect_guides,
    connect_sign_in,
    connect_sync,
    connect_tab,
    formatting,
    your_accounts,
)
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

# ---------- the API key way (TICKET-1465): new words, D9 requested on the ticket ----------

API_KEY_PATH = "/connect/dhan/api-key"
CALLBACK = connect_guides.DHAN_API_KEY.redirect_path
PENDING_COOKIE = "scope_dhan_sign_in"
PENDING_SALT = "dhan-consent-sign-in"
PENDING_SECONDS = 10 * 60
"""How long a Dhan sign-in started here may take to come back: Dhan's page and his TOTP."""
APP_VALUE = re.compile(r"[A-Za-z0-9._-]{6,}")
"""A Dhan API key or secret: letters, digits, dots, hyphens, underscores, no spaces."""
TOKEN_ID = re.compile(r"[A-Za-z0-9._-]{8,}")
MAX_VALUE = 4 * 1024  # far longer than any key, secret or tokenId Dhan gives

API_KEY_HEADING = "Connect Dhan with your API key"
API_KEY_NOT_OPEN = (
    "Connecting Dhan with your own API key isn't open yet. Use an access token on Connect Dhan, "
    "or upload your file in the meantime."
)
NO_APP = "Paste your Dhan API key and API secret."
WRONG_APP = (
    "Dhan didn't accept that API key and secret. Copy both again from DhanHQ Trading APIs and "
    "try again."
)
REFUSED_CONSENT = (
    "You didn't give Scope access on Dhan's page, so nothing was kept. Tap Continue to Dhan "
    "when you're ready."
)
SIGN_IN_ENDED = (
    "That Dhan sign-in had already ended, so nothing was kept. Sign in on Dhan again: it takes "
    "a minute."
)
NOT_FINISHED = "Dhan didn't finish the sign-in, so nothing was kept. Try again."
SIGNED_OTHER = (
    "You signed in to Dhan with the account ending {signed}, not the one ending {typed}. "
    "Nothing was kept. Sign in with that account, or change the Client ID here."
)
AGAIN_SIGN_IN = "Sign in on Dhan again to fetch your latest trades. Dhan asks for your TOTP code."
DISCONNECTED_APP = (
    "Disconnected. Scope deleted its copy of your Dhan key and your API key and secret, and "
    "will fetch nothing more. Your record and reports stay as they are."
)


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


def api_key_open(trader: m.Trader) -> bool:
    """Whether the API key way is open to him: the text in force says Scope keeps Dhan's app's
    key and secret (3.2 and after), and he may agree to it."""
    return cs.BROKER_PULL.keeps_app(BROKER) and connect_tab.open_to(trader)


def _has_app(sess, trader: m.Trader) -> bool:
    return (
        sess.scalars(
            select(m.BrokerApp.id).where(
                m.BrokerApp.trader_id == trader.id, m.BrokerApp.broker == BROKER
            )
        ).first()
        is not None
    )


def _frame(request: Request, trader: m.Trader) -> dict:
    f = connect_guides.frame_for(BROKER, str(request.base_url))
    if api_key_open(trader):
        f["fallback"] = connect_guides.DHAN_API_KEY_LINK
        f["fallback_href"] = API_KEY_PATH
    return f


def _render(request: Request, sess, trader: m.Trader, *, status_code: int = 200, **extra):
    row = _connection(sess, trader)
    again = bool(extra.pop("again", False))
    try:
        cs.require_reviewed(cs.BROKER_PULL, development_data=trader.development_data)
        open_to_him = True
    except cs.UnreviewedConsentText:
        open_to_him = False
    sign_in_again = row is None and api_key_open(trader) and _has_app(sess, trader)
    # TICKET-1467: Connect Dhan again, from the line about his key's end, is the token form with
    # his Client ID already in it, even while today's key still works.
    kept = _kept_row(sess, trader) if again and not sign_in_again else None
    filled = {"client_id": kept.account} if kept is not None and kept.account else None
    return page(
        request,
        "connect/broker.html",
        status_code=status_code,
        title="Connect Dhan",
        connected=row is not None and filled is None,
        filled=filled,
        again=filled is not None,
        locked_note=your_accounts.LOCKED_NOTE,
        last_fetched=formatting.local_day(row.last_fetched_at)
        if row is not None and row.last_fetched_at is not None
        else None,
        key_ends=formatting.local_day(row.key_expires_at) if row is not None else None,
        open_to_him=open_to_him,
        consent=cs.BROKER_PULL,
        terms=_dhan_terms(),
        f=_frame(request, trader),
        sign_in_again=sign_in_again,
        again_sentence=AGAIN_SIGN_IN,
        heading="Connect Dhan again" if again else "Connect Dhan",
        lead=f"{AGAIN} {AGAIN_HOW}" if again else None,
        connected_line=CONNECTED_LINE,
        not_open=NOT_OPEN,
        **extra,
    )


def _render_api_key(request: Request, sess, trader: m.Trader, *, status_code: int = 200, **extra):
    """The API key way: the same frame, drawn from Dhan's second guide, posting here."""
    return page(
        request,
        "connect/broker.html",
        status_code=status_code,
        title=API_KEY_HEADING,
        connected=False,
        sign_in_again=False,
        open_to_him=api_key_open(trader),
        consent=cs.BROKER_PULL,
        terms=_dhan_terms(),
        f=connect_guides.frame_for(
            BROKER, str(request.base_url), connect_guides.DHAN_API_KEY, action=API_KEY_PATH
        ),
        heading=API_KEY_HEADING,
        not_open=API_KEY_NOT_OPEN,
        **extra,
    )


def _pending(request: Request) -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(request.app.state.settings.secret_key, salt=PENDING_SALT)


def _to_dhan(request: Request, consent_app_id: str) -> RedirectResponse:
    """Send him to Dhan's consent login, with the sign-in bound to this session."""
    answer = RedirectResponse(dc.consent_login_url(consent_app_id), status_code=303)
    mark = {"s": connect_sign_in.state(request, BROKER), "c": consent_app_id}
    answer.set_cookie(
        PENDING_COOKIE,
        _pending(request).dumps(mark),
        httponly=True,
        samesite="lax",
        secure=request.app.state.settings.production,
        max_age=PENDING_SECONDS,
        path=CALLBACK,
    )
    return answer


def _started_here(request: Request) -> bool:
    """Whether a Dhan sign-in started from this session, and not long ago, is coming back."""
    raw = request.cookies.get(PENDING_COOKIE, "")
    try:
        mark = _pending(request).loads(raw, max_age=PENDING_SECONDS)
    except BadSignature:
        return False
    if not isinstance(mark, dict) or not connect_sign_in.matches(
        request, BROKER, mark.get("s", "")
    ):
        return False
    given = request.query_params.get("consentAppId")
    return given is None or given == mark.get("c")


def _done(answer: Response) -> Response:
    """The return is answered: the pending sign-in goes, so a tokenId is taken once."""
    answer.delete_cookie(PENDING_COOKIE, path=CALLBACK)
    return answer


def _auth_transport(request: Request):
    return getattr(request.app.state, "dhan_auth_transport", None)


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
        # A reconnect (TICKET-1467's line, before the key ends) replaces it with the new one.
        if again != "1" and bc.live_account(sess, trader, BROKER) == client_id:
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


@router.get(API_KEY_PATH, response_class=HTMLResponse)
def api_key_page(request: Request):
    with make_session(request.app.state.engine) as sess:
        trader, away = _gate(request, sess)
        if away is not None:
            return away
        assert trader is not None
        if _connection(sess, trader) is not None:
            return RedirectResponse("/connect/dhan", status_code=303)
        return _render_api_key(request, sess, trader)


@router.post(API_KEY_PATH, response_class=HTMLResponse)
def api_key_connect(
    request: Request,
    csrf_token: str = Form(None),
    client_id: str = Form(""),
    api_key: str = Form(""),
    api_secret: str = Form(""),
):
    """His API key, checked with Dhan by asking for a consent, kept, and on to Dhan's sign-in."""
    if not require_csrf(request, csrf_token):
        return HTMLResponse("Form expired. Reload the page and try again.", status_code=403)
    with make_session(request.app.state.engine) as sess:
        trader, away = _gate(request, sess)
        if away is not None:
            return away
        assert trader is not None

        def refuse(sentence: str, status_code: int = 400):
            error = connect_guides.refusal(BROKER, sentence)
            return _render_api_key(request, sess, trader, status_code=status_code, error=error)

        if not api_key_open(trader):  # nothing is sent to Dhan or kept while it is closed
            return refuse(API_KEY_NOT_OPEN, status_code=403)
        try:
            client_id = connect_guides.check_client_id(BROKER, client_id)
        except connect_guides.ClientIdRefused as why:
            return refuse(why.sentence)
        if bc.live_account(sess, trader, BROKER) == client_id:
            return refuse(connect_guides.already_connected(BROKER, client_id), status_code=409)
        api_key, api_secret = api_key.strip(), api_secret.strip()
        if not all(APP_VALUE.fullmatch(v) and len(v) <= MAX_VALUE for v in (api_key, api_secret)):
            return refuse(NO_APP)
        consent = dc.DhanConsent(api_key, api_secret, transport=_auth_transport(request))
        try:
            consent_app_id = consent.generate(client_id)
        except dc.AppRejected:
            return refuse(WRONG_APP)
        except dc.DhanError:
            return refuse(UNREACHABLE, status_code=503)
        if connect_tab.agreeing(sess, trader, BROKER):
            bc.grant(sess, trader)  # his press of Continue, recorded on the version in force
        try:
            bc.store_app(
                sess,
                trader,
                BROKER,
                client_id,
                api_key,
                api_secret,
                request.app.state.settings.file_key,
            )
        except bc.NoConsentInForce:
            sess.rollback()
            return refuse(API_KEY_NOT_OPEN, status_code=403)
        sess.commit()
    return _to_dhan(request, consent_app_id)


@router.post("/connect/dhan/sign-in", response_class=HTMLResponse)
def sign_in(request: Request, csrf_token: str = Form(None)):
    """Connect Dhan again with the kept API key: one button, then Dhan's sign-in."""
    if not require_csrf(request, csrf_token):
        return HTMLResponse("Form expired. Reload the page and try again.", status_code=403)
    with make_session(request.app.state.engine) as sess:
        trader, away = _gate(request, sess)
        if away is not None:
            return away
        assert trader is not None
        app = bc.app_for(sess, trader, BROKER, request.app.state.settings.file_key)
        if app is None or not api_key_open(trader):
            return RedirectResponse("/connect/dhan", status_code=303)
        consent = dc.DhanConsent(app.api_key, app.api_secret, transport=_auth_transport(request))
        try:
            consent_app_id = consent.generate(app.client_id)
        except dc.AppRejected:
            return _render(
                request,
                sess,
                trader,
                status_code=400,
                error=connect_guides.reconnect_failed(BROKER),
            )
        except dc.DhanError:
            return _render(request, sess, trader, status_code=503, error=UNREACHABLE)
    return _to_dhan(request, consent_app_id)


@router.get(CALLBACK, response_class=HTMLResponse)
def callback(request: Request):
    """Back from Dhan's consent login: take the tokenId once, in the session that started it,
    check the account, keep the day's key, and go on to step 3's Syncing page."""
    with make_session(request.app.state.engine) as sess:
        trader, away = _gate(request, sess)
        if away is not None:
            return away
        assert trader is not None

        def refuse(sentence: str, status_code: int = 400):
            if _has_app(sess, trader):
                answer = _render(request, sess, trader, status_code=status_code, error=sentence)
            else:
                answer = _render_api_key(
                    request, sess, trader, status_code=status_code, error=sentence
                )
            return _done(answer)

        token_id = request.query_params.get("tokenId", "")
        if not token_id and PENDING_COOKIE not in request.cookies:
            # Opened by hand, not on the way back from Dhan: the tab is where to go.
            return RedirectResponse("/connect/dhan", status_code=303)
        if not _started_here(request):
            return _done(connect_sync.sign_in_lost(request, BROKER))
        if not token_id:
            return refuse(REFUSED_CONSENT)
        if not TOKEN_ID.fullmatch(token_id) or len(token_id) > MAX_VALUE:
            return refuse(NOT_FINISHED)
        file_key = request.app.state.settings.file_key
        app = bc.app_for(sess, trader, BROKER, file_key)
        if app is None:
            return _done(connect_sync.sign_in_lost(request, BROKER))
        consent = dc.DhanConsent(app.api_key, app.api_secret, transport=_auth_transport(request))
        try:
            got = consent.consume(token_id)
        except dc.ConsentExpired:
            return refuse(SIGN_IN_ENDED)
        except dc.DhanError:
            return refuse(UNREACHABLE, status_code=503)
        if got.client_id != app.client_id:
            bc.forget_app(sess, trader, BROKER)
            sess.commit()
            return refuse(SIGNED_OTHER.format(signed=got.client_id[-4:], typed=app.client_id[-4:]))
        if got.expires_at <= datetime.now(UTC):
            return refuse(SIGN_IN_ENDED)
        try:
            bc.store_key(
                sess,
                trader,
                BROKER,
                got.access_token,
                file_key,
                expires_at=got.expires_at,
                account=app.client_id,
            )
        except bc.NoConsentInForce:
            sess.rollback()
            return refuse(NOT_FINISHED)
        sess.commit()
        # Step 3: the Syncing page runs the first fetch and says what it brought.
        return _done(connect_sync.signed_in(request, trader, BROKER))


@router.post("/connect/dhan/disconnect", response_class=HTMLResponse)
def disconnect(request: Request, csrf_token: str = Form(None)):
    if not require_csrf(request, csrf_token):
        return HTMLResponse("Form expired. Reload the page and try again.", status_code=403)
    with make_session(request.app.state.engine) as sess:
        trader, away = _gate(request, sess)
        if away is not None:
            return away
        assert trader is not None
        had_app = _has_app(sess, trader)
        bc.disconnect(sess, trader, BROKER)
        sess.commit()
        return _render(request, sess, trader, notice=DISCONNECTED_APP if had_app else DISCONNECTED)
