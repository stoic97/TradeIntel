"""The "Your day is in" email's three doors: the switch on /account, the email's
link to the day, and the footer's link that turns it off without signing in.

Opening the footer's link changes nothing (a mail scanner or a link preview opens every link in
an email): it shows one button, and the button's POST, or a mail app's one-click unsubscribe
(List-Unsubscribe-Post), turns it off. No sign-in and no form token: the link's token does this
one act only.

Off unless the server has Resend's key (``Settings.mail_on``): then /account shows no switch and
every route here is a 404, as the password reset's are.
"""

from __future__ import annotations

from urllib.parse import urlencode

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from services.production.api.routes_identity import _settings, current_trader, page, require_csrf
from services.production.db import models as m
from services.production.db.session import make_session
from services.production.notify import day_in

router = APIRouter()

TO_THE_SWITCH = "/account#day-in-email"


def _on(request: Request):
    settings = _settings(request)
    if not settings.mail_on:
        raise HTTPException(status_code=404)
    return settings


@router.post(day_in.SWITCH_PATH)
def switch(request: Request, on: str = Form(""), csrf_token: str = Form(None)):
    """One tap: ``on`` is "on" or "off". A form, so it works without JavaScript."""
    _on(request)
    if not require_csrf(request, csrf_token):
        return HTMLResponse("Form expired. Reload the page and try again.", status_code=403)
    if on not in ("on", "off"):
        raise HTTPException(status_code=400)
    with make_session(request.app.state.engine) as sess:
        trader = current_trader(request, sess)
        if trader is None:
            return RedirectResponse("/login", status_code=303)
        if on == "on":
            day_in.turn_on(sess, trader)  # with no address to send to, nothing changes
        else:
            day_in.turn_off(trader)
        sess.commit()
    return RedirectResponse(TO_THE_SWITCH, status_code=303)


@router.get(day_in.OPEN_PATH + "/{journal_id}")
def open_the_day(request: Request, journal_id: int):
    """The email's link: the day Journal, through sign-in when he is signed out."""
    _on(request)
    to = f"/journals/{journal_id}"
    with make_session(request.app.state.engine) as sess:
        signed_in = current_trader(request, sess) is not None
    if signed_in:
        return RedirectResponse(to, status_code=303)
    response = RedirectResponse("/login", status_code=303)
    response.set_cookie(
        day_in.RETURN_COOKIE,
        to,
        httponly=True,
        samesite="lax",
        secure=_settings(request).production,
        max_age=day_in.RETURN_SECONDS,
        path="/",
    )
    return response


def _off_trader_id(request: Request, token: str) -> int:
    """The account the footer's token names, or a 404: a token that is no good, or whose account
    is gone, changes nothing."""
    settings = _on(request)
    trader_id = day_in.off_for(token, settings.secret_key)
    if trader_id is None:
        raise HTTPException(status_code=404)
    with make_session(request.app.state.engine) as sess:
        if sess.get(m.Trader, trader_id) is None:
            raise HTTPException(status_code=404)
    return trader_id


def _off_page(request: Request, token: str, done: bool) -> HTMLResponse:
    answer = page(
        request,
        "day_in_off.html",
        title=day_in.OFF_DONE if done else day_in.OFF_ASK,
        done=done,
        action=f"{day_in.OFF_PATH}?{urlencode({'token': token})}",
        button_words=day_in.OFF_BUTTON,
    )
    answer.headers["Cache-Control"] = "no-store"
    answer.headers["Referrer-Policy"] = "no-referrer"  # the token stays in this address
    return answer


@router.get(day_in.OFF_PATH, response_class=HTMLResponse)
def ask_from_the_email(request: Request, token: str = ""):
    """The footer's link, opened: one button, and nothing changes."""
    _off_trader_id(request, token)
    return _off_page(request, token, done=False)


@router.post(day_in.OFF_PATH, response_class=HTMLResponse)
def turn_off_from_the_email(request: Request, token: str = ""):
    """The page's button, or a mail app's ``List-Unsubscribe=One-Click``: off, no sign-in. The
    token is good for this and nothing else, so the worst any copy of it can do is turn his
    emails off."""
    trader_id = _off_trader_id(request, token)
    with make_session(request.app.state.engine) as sess:
        trader = sess.get(m.Trader, trader_id)
        if trader is not None:
            day_in.turn_off(trader)
            sess.commit()
    return _off_page(request, token, done=True)
