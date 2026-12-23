"""Password reset by email: the recovery email on /account, and Forgot your password?

Off unless the server has Resend's key (``Settings.mail_on``): then no page offers it and every
route here is a 404.

The forgot page answers the same words whatever was typed, a login id or an email, known or not,
so it never says who has an account. A link goes only to a confirmed recovery email of an account
that has a password; a Google-only account has none to reset. If Resend fails, the answer is the
same and the failure goes to the log.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import func, select

from services.production.accounts import auth, mail, recovery
from services.production.api import limits
from services.production.api.routes_identity import (
    _session_for,
    _set_session_cookie,
    _settings,
    account_page,
    current_trader,
    landing_for,
    page,
    require_csrf,
)
from services.production.db import models as m
from services.production.db.session import make_session

router = APIRouter()
log = logging.getLogger(__name__)

SENT = "If that account has a recovery email, we've sent a link to it. It works for one hour."
LINK_GONE = "That link has expired or was already used."
NOT_AN_EMAIL = "That doesn't look like an email address."


def _on(request: Request):
    settings = _settings(request)
    if not settings.mail_on:
        raise HTTPException(status_code=404)
    return settings


def _base(request: Request) -> str:
    """The configured public address, never the request's Host (see Settings.public_url)."""
    return _settings(request).public_url


def _send(request: Request, to: str, subject: str, text: str) -> bool:
    try:
        mail.send(
            _settings(request).resend_api_key,
            to,
            subject,
            text,
            transport=getattr(request.app.state, "mail_transport", None),
        )
    except mail.NotSent as failed:
        log.warning("email not sent: %s", failed)
        return False
    return True


def _recovery(sess, trader_id: int) -> m.RecoveryEmail | None:
    return sess.scalars(
        select(m.RecoveryEmail).where(m.RecoveryEmail.trader_id == trader_id)
    ).first()


# ---------- Forgot your password?


def _forgot_page(request: Request, *, said: str | None = None, status_code: int = 200):
    return page(
        request,
        "password_forgot.html",
        status_code=status_code,
        title="Reset your password",
        said=said,
    )


@router.get("/password/forgot", response_class=HTMLResponse)
def forgot_form(request: Request):
    _on(request)
    return _forgot_page(request)


def _who_asked(sess, typed: str) -> m.Trader | None:
    """The account a login id or a confirmed recovery email names; None for anything else."""
    login_id = auth.login_id_as_stored(typed)
    trader = sess.scalars(select(m.Trader).where(m.Trader.login_id == login_id)).first()
    if trader is not None:
        return trader
    row = sess.scalars(
        select(m.RecoveryEmail).where(
            func.lower(m.RecoveryEmail.email) == recovery.as_stored(typed),
            m.RecoveryEmail.confirmed_at.is_not(None),
        )
    ).first()
    return sess.get(m.Trader, row.trader_id) if row is not None else None


@router.post("/password/forgot")
def forgot(request: Request, who: str = Form(""), csrf_token: str = Form(None)):
    settings = _on(request)
    if not require_csrf(request, csrf_token):
        return HTMLResponse("Form expired. Reload the page and try again.", status_code=403)
    connection = limits.connection(request)
    counted = request.app.state.reset_requests
    wait = counted.wait_seconds(connection)
    if wait:
        return limits.with_retry_after(
            _forgot_page(request, said=limits.resets_refused(wait), status_code=429), wait
        )
    counted.add(connection)

    with make_session(request.app.state.engine) as sess:
        trader = _who_asked(sess, who) if who.strip() else None
        row = _recovery(sess, trader.id) if trader is not None else None
        if (
            trader is not None
            and row is not None
            and row.confirmed_at is not None
            and auth.has_password(trader.password_hash)
            and _may_mail(request, trader.id)
        ):
            token = recovery.reset_token(trader.id, trader.password_hash, settings.secret_key)
            link = f"{_base(request)}{recovery.RESET_PATH}?token={token}"
            _send(
                request,
                row.email,
                recovery.RESET_SUBJECT,
                recovery.reset_text(trader.login_id, link),
            )
    return _forgot_page(request, said=SENT)


def _may_mail(request: Request, trader_id: int) -> bool:
    """At most RESET_EMAILS_PER_ACCOUNT_PER_HOUR reset emails to one account, whoever asks.
    Past it the page answers as always and nothing is sent, so the cap names no account."""
    mailed = request.app.state.reset_emails
    key = str(trader_id)
    if mailed.wait_seconds(key):
        log.info("reset email held: the account's hourly cap is reached")
        return False
    mailed.add(key)
    return True


# ---------- the reset link


def _reset_page(request: Request, token: str, error: str | None = None, status_code: int = 200):
    return page(
        request,
        "password_reset.html",
        status_code=status_code,
        title="Choose a new password",
        token=token,
        error=error,
    )


def _trader_for(sess, token: str, secret_key: str) -> m.Trader | None:
    found = recovery.reset_for(token, secret_key)
    if found is None:
        return None
    trader = sess.get(m.Trader, found[0])
    if trader is None or not recovery.still_for(found[1], trader.password_hash, secret_key):
        return None
    return trader


@router.get(recovery.RESET_PATH, response_class=HTMLResponse)
def reset_form(request: Request, token: str = ""):
    settings = _on(request)
    with make_session(request.app.state.engine) as sess:
        if _trader_for(sess, token, settings.secret_key) is None:
            return _reset_page(request, "", error=LINK_GONE, status_code=400)
    return _reset_page(request, token)


@router.post(recovery.RESET_PATH)
def reset(
    request: Request,
    token: str = Form(""),
    password: str = Form(""),
    csrf_token: str = Form(None),
):
    settings = _on(request)
    if not require_csrf(request, csrf_token):
        return HTMLResponse("Form expired. Reload the page and try again.", status_code=403)
    with make_session(request.app.state.engine) as sess:
        trader = _trader_for(sess, token, settings.secret_key)
        if trader is None:
            return _reset_page(request, "", error=LINK_GONE, status_code=400)
        try:
            trader.password_hash = auth.hash_password(password)
        except auth.PasswordTooShort as short:
            return _reset_page(request, token, error=str(short), status_code=400)
        sess.add(
            m.AdminAction(
                actor=f"trader:{trader.id}",
                action="password_reset_by_email",
                target=None,
                at=datetime.now(UTC),
            )
        )
        sess.commit()
        response = RedirectResponse(landing_for(sess, trader), status_code=303)
        _set_session_cookie(response, request, _session_for(request, trader))
        return response


# ---------- the recovery email on /account


@router.post("/account/recovery-email")
def add_recovery_email(request: Request, email: str = Form(""), csrf_token: str = Form(None)):
    settings = _on(request)
    if not require_csrf(request, csrf_token):
        return HTMLResponse("Form expired. Reload the page and try again.", status_code=403)
    with make_session(request.app.state.engine) as sess:
        trader = current_trader(request, sess)
        if trader is None:
            return RedirectResponse("/login", status_code=303)
        if not auth.has_password(trader.password_hash):
            return RedirectResponse("/account", status_code=303)
        typed = recovery.as_stored(email)
        if not recovery.looks_like_an_email(typed):
            return account_page(request, sess, trader, recovery_note=NOT_AN_EMAIL, status_code=400)
        row = _recovery(sess, trader.id)
        if row is None:
            row = m.RecoveryEmail(trader_id=trader.id, email=typed, created_at=datetime.now(UTC))
            sess.add(row)
        else:
            row.email, row.created_at, row.confirmed_at = typed, datetime.now(UTC), None
        sess.commit()
        token = recovery.confirm_token(trader.id, typed, settings.secret_key)
        link = f"{_base(request)}{recovery.CONFIRM_PATH}?token={token}"
        sent = _send(
            request, typed, recovery.CONFIRM_SUBJECT, recovery.confirm_text(trader.login_id, link)
        )
        note = (
            f"We've sent a link to {typed}. Open it to confirm this email."
            if sent
            else "The email couldn't be sent just now. Try again in a few minutes."
        )
        return account_page(request, sess, trader, recovery_note=note)


@router.get(recovery.CONFIRM_PATH)
def confirm_recovery_email(request: Request, token: str = ""):
    settings = _on(request)
    found = recovery.confirm_for(token, settings.secret_key)
    with make_session(request.app.state.engine) as sess:
        row = _recovery(sess, found[0]) if found is not None else None
        if found is None or row is None or row.email != found[1]:
            return page(
                request,
                "password_reset.html",
                status_code=400,
                title="Recovery email",
                token="",
                error=LINK_GONE,
            )
        if row.confirmed_at is None:
            row.confirmed_at = datetime.now(UTC)
            sess.commit()
    return RedirectResponse("/account#password-reset", status_code=303)


@router.post("/account/recovery-email/remove")
def remove_recovery_email(request: Request, csrf_token: str = Form(None)):
    _on(request)
    if not require_csrf(request, csrf_token):
        return HTMLResponse("Form expired. Reload the page and try again.", status_code=403)
    with make_session(request.app.state.engine) as sess:
        trader = current_trader(request, sess)
        if trader is None:
            return RedirectResponse("/login", status_code=303)
        sess.query(m.RecoveryEmail).filter(m.RecoveryEmail.trader_id == trader.id).delete()
        sess.commit()
        return account_page(request, sess, trader)
