"""Continue with Google: sign up, sign in, connect and disconnect.

Off unless the server has both the client id and the secret (``Settings.google_on``): then no
page shows the button and every route here is a 404, so the code can ship before the consent
version that names Google is signed (rikk's ruling, 22 Dec 2026).

An account is found by Google's own id for the Google account (``sub``), never by its email:
an email can change hands, the id can't. A Google account Scope doesn't know chooses a login id
once, by sign-up's own rules (``routes_identity.login_id_held``), and the account it makes has
no password (``auth.no_password``), and Google's email, which Google has verified, is its
recovery email from the start. Signed in, a trader with a password may connect Google on
/account and disconnect it again; connecting gives Google's email as the recovery email only if
he has none. An account whose only way in is Google can't disconnect it until he sets a
password there.

Every refusal is one line on the sign-in page, the same for each cause, so a page never says
which check failed; the cause goes to the log.
"""

from __future__ import annotations

import logging
import secrets
from datetime import UTC, datetime

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from services.production.accounts import auth, recovery
from services.production.accounts import google_sign_in as gs
from services.production.api import limits
from services.production.api.routes_identity import (
    DISPLAY_NAME_MAX,
    LOGIN_ID_MAX,
    TAKEN,
    _session_for,
    _set_session_cookie,
    _settings,
    account_page,
    after_sign_in,
    current_trader,
    landing_for,
    login_id_held,
    page,
    require_csrf,
)
from services.production.db import models as m
from services.production.db.session import make_session
from services.production.notify import day_in

router = APIRouter()
log = logging.getLogger(__name__)

DID_NOT_FINISH = "Google sign-in didn't finish. Try again."
USED_ELSEWHERE = "That Google account is already used by another Scope account."
ONLY_WAY_IN = "Set a password first, so you can still sign in without Google."
LOGIN_ID_STEP = "/auth/google/login-id"


def _on(request: Request):
    settings = _settings(request)
    if not settings.google_on:
        raise HTTPException(status_code=404)
    return settings


def _redirect_uri(request: Request) -> str:
    return str(request.base_url).rstrip("/") + gs.CALLBACK_PATH


def _set(response, request: Request, name: str, value: str) -> None:
    response.set_cookie(
        name,
        value,
        httponly=True,
        samesite="lax",
        secure=_settings(request).production,
        max_age=gs.MAX_AGE_SECONDS,
        path=gs.COOKIE_PATH,
    )


def _forget(response, name: str) -> None:
    response.delete_cookie(name, path=gs.COOKIE_PATH)


def _refused(request: Request, why: str, error: str = DID_NOT_FINISH) -> HTMLResponse:
    log.info("google sign-in refused: %s", why)
    response = page(request, "login.html", status_code=400, title="Sign in", error=error)
    _forget(response, gs.STARTED_COOKIE)
    return response


@router.get("/auth/google/start")
def start(request: Request, intent: str = gs.SIGN_IN):
    settings = _on(request)
    if intent not in gs.INTENTS:
        intent = gs.SIGN_IN
    if intent == gs.CONNECT:
        with make_session(request.app.state.engine) as sess:
            if current_trader(request, sess) is None:
                return RedirectResponse("/login", status_code=303)
    started = gs.start(
        settings.google_client_id, _redirect_uri(request), intent, settings.secret_key
    )
    response = RedirectResponse(started.url, status_code=303)
    _set(response, request, gs.STARTED_COOKIE, started.cookie)
    return response


@router.get("/auth/google/callback")
def callback(request: Request, code: str = "", state: str = "", error: str = ""):
    settings = _on(request)
    started = gs.opened(
        request.cookies.get(gs.STARTED_COOKIE), settings.secret_key, gs.STARTED_SALT
    )
    if started is None:
        return _refused(request, "no sign-in of Scope's to return to")
    if error or not code:
        return _refused(request, f"Google answered {error or 'with no code'}")
    if not secrets.compare_digest(state, str(started.get("s", ""))):
        return _refused(request, "the state is not the one Scope set")
    try:
        identity = gs.finish(
            code=code,
            verifier=str(started["v"]),
            nonce=str(started["n"]),
            client_id=settings.google_client_id,
            client_secret=settings.google_client_secret,
            redirect_uri=_redirect_uri(request),
            keys=request.app.state.google_keys,
            transport=getattr(request.app.state, "google_transport", None),
        )
    except gs.SignInRefused as refused:
        return _refused(request, str(refused))

    with make_session(request.app.state.engine) as sess:
        linked = sess.scalars(
            select(m.GoogleSignIn).where(m.GoogleSignIn.google_sub == identity.sub)
        ).first()

        if started.get("i") == gs.CONNECT:
            trader = current_trader(request, sess)
            if trader is None:
                return _refused(request, "connect with no one signed in")
            if linked is not None and linked.trader_id != trader.id:
                response = account_page(
                    request, sess, trader, google_error=USED_ELSEWHERE, status_code=400
                )
                _forget(response, gs.STARTED_COOKIE)
                return response
            if linked is None:
                sess.query(m.GoogleSignIn).filter(m.GoogleSignIn.trader_id == trader.id).delete()
                sess.add(
                    m.GoogleSignIn(
                        trader_id=trader.id,
                        google_sub=identity.sub,
                        email=identity.email,
                        created_at=datetime.now(UTC),
                    )
                )
                _recovery_from_google(sess, trader.id, identity)
                try:
                    sess.commit()
                except IntegrityError:  # the same Google account was connected a moment ago
                    sess.rollback()
                    response = account_page(
                        request, sess, trader, google_error=USED_ELSEWHERE, status_code=400
                    )
                    _forget(response, gs.STARTED_COOKIE)
                    return response
            response = RedirectResponse("/account", status_code=303)
            _forget(response, gs.STARTED_COOKIE)
            return response

        if linked is not None:
            trader = sess.get(m.Trader, linked.trader_id)
            if trader is not None:
                response = RedirectResponse(after_sign_in(request, sess, trader), status_code=303)
                _set_session_cookie(response, request, _session_for(request, trader))
                _forget(response, gs.STARTED_COOKIE)
                response.delete_cookie(day_in.RETURN_COOKIE, path="/")
                return response

    response = RedirectResponse(LOGIN_ID_STEP, status_code=303)
    _forget(response, gs.STARTED_COOKIE)
    _set(
        response, request, gs.NEW_ACCOUNT_COOKIE, gs.seal_new_account(identity, settings.secret_key)
    )
    return response


def _recovery_from_google(sess, trader_id: int, identity: gs.Identity) -> None:
    """Google's email, which Google has verified, as his recovery email, confirmed, unless he
    already has one. No confirming email is sent: Google's check is the confirmation."""
    held = sess.scalars(
        select(m.RecoveryEmail).where(m.RecoveryEmail.trader_id == trader_id)
    ).first()
    if held is not None:
        return
    now = datetime.now(UTC)
    sess.add(
        m.RecoveryEmail(
            trader_id=trader_id,
            email=recovery.as_stored(identity.email),
            created_at=now,
            confirmed_at=now,
        )
    )


def _login_id_page(request: Request, identity: gs.Identity, error: str | None = None):
    return page(
        request,
        "google_login_id.html",
        status_code=400 if error else 200,
        title="Choose a login id",
        email=identity.email,
        error=error,
    )


@router.get(LOGIN_ID_STEP, response_class=HTMLResponse)
def login_id_form(request: Request):
    settings = _on(request)
    identity = gs.new_account(request.cookies.get(gs.NEW_ACCOUNT_COOKIE), settings.secret_key)
    if identity is None:
        return RedirectResponse("/login", status_code=303)
    return _login_id_page(request, identity)


@router.post(LOGIN_ID_STEP)
def login_id_chosen(request: Request, login_id: str = Form(""), csrf_token: str = Form(None)):
    settings = _on(request)
    if not require_csrf(request, csrf_token):
        return HTMLResponse("Form expired. Reload the page and try again.", status_code=403)
    identity = gs.new_account(request.cookies.get(gs.NEW_ACCOUNT_COOKIE), settings.secret_key)
    if identity is None:
        return RedirectResponse("/login", status_code=303)

    connection = limits.connection(request)
    wait = request.app.state.signups.wait_seconds(connection)
    if wait:
        limits.count_refusal(request, limits.SIGNUP_CAP)
        return limits.with_retry_after(
            _login_id_page(request, identity, limits.signups_refused(wait)), wait
        )

    login_id = auth.login_id_as_stored(login_id)
    if not login_id:
        return _login_id_page(request, identity, "A login id is needed.")
    if len(login_id) > min(LOGIN_ID_MAX, DISPLAY_NAME_MAX):
        return _login_id_page(request, identity, "That name or login id is too long.")

    with make_session(request.app.state.engine) as sess:
        if login_id_held(request, sess, login_id):
            return _login_id_page(request, identity, TAKEN)
        trader = m.Trader(
            display_name=login_id,
            login_id=login_id,
            password_hash=auth.no_password(),
            created_at=datetime.now(UTC),
        )
        sess.add(trader)
        try:
            sess.flush()
            sess.add(
                m.GoogleSignIn(
                    trader_id=trader.id,
                    google_sub=identity.sub,
                    email=identity.email,
                    created_at=datetime.now(UTC),
                )
            )
            _recovery_from_google(sess, trader.id, identity)
            sess.flush()
        except IntegrityError:  # the login id, or this Google account, was had a moment ago
            sess.rollback()
            return _login_id_page(request, identity, TAKEN)
        # No target: an admin action outlives a deletion, and a login id is his.
        sess.add(
            m.AdminAction(
                actor=f"trader:{trader.id}",
                action="sign_up_google",
                target=None,
                at=datetime.now(UTC),
            )
        )
        sess.commit()
        request.app.state.signups.add(connection)

        response = RedirectResponse(landing_for(sess, trader), status_code=303)
        _set_session_cookie(response, request, _session_for(request, trader))
        _forget(response, gs.NEW_ACCOUNT_COOKIE)
        return response


@router.post("/account/google/disconnect")
def disconnect(request: Request, csrf_token: str = Form(None)):
    _on(request)
    if not require_csrf(request, csrf_token):
        return HTMLResponse("Form expired. Reload the page and try again.", status_code=403)
    with make_session(request.app.state.engine) as sess:
        trader = current_trader(request, sess)
        if trader is None:
            return RedirectResponse("/login", status_code=303)
        if not auth.has_password(trader.password_hash):
            return account_page(request, sess, trader, google_error=ONLY_WAY_IN, status_code=400)
        sess.query(m.GoogleSignIn).filter(m.GoogleSignIn.trader_id == trader.id).delete()
        sess.commit()
        return account_page(request, sess, trader)


@router.post("/account/google/password")
def set_password(request: Request, password: str = Form(""), csrf_token: str = Form(None)):
    """A Google-only account sets its first password, so Google can be disconnected and the
    login id signs in too. An account that has a password changes nothing here. Setting it
    changes the account's mark, so every older session ends; this one gets a new cookie."""
    _on(request)
    if not require_csrf(request, csrf_token):
        return HTMLResponse("Form expired. Reload the page and try again.", status_code=403)
    with make_session(request.app.state.engine) as sess:
        trader = current_trader(request, sess)
        if trader is None:
            return RedirectResponse("/login", status_code=303)
        if auth.has_password(trader.password_hash):
            return account_page(request, sess, trader, status_code=400)
        try:
            trader.password_hash = auth.hash_password(password)
        except auth.PasswordTooShort as short:
            return account_page(request, sess, trader, google_error=str(short), status_code=400)
        sess.add(
            m.AdminAction(
                actor=f"trader:{trader.id}",
                action="password_set_google",
                target=None,
                at=datetime.now(UTC),
            )
        )
        sess.commit()
        response = RedirectResponse("/account#google", status_code=303)
        _set_session_cookie(response, request, _session_for(request, trader))
        return response
