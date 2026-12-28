"""Where each broker he signs in to on its own site (OAuth) sends him, said once for all of them.

Zerodha, Upstox and Fyers each send him to their own sign-in page with his kept app's key and a
``state`` only his signed-in session can make; the broker sends him back to Scope's callback for
that broker (``connect_guides``' ``redirect_path``) with that state, which the callback checks.
The connect route keeps his app and sends him to step 2's Authorize card (``connect_sync``),
which asks ``login_url`` here for the broker's page; "sign in again" does the same.

``login_url`` answers None when Scope no longer holds what the sign-in needs (his app was
forgotten, or can't be opened), and for Upstox while Scope can't read its trades (its file map is
unverified), so no sign-in starts while its Connect is closed. Nothing here logs or shows a key,
a secret or a state.
"""

from __future__ import annotations

import hashlib
import hmac

from fastapi import Request
from sqlalchemy.orm import Session

from services.production.accounts import auth
from services.production.accounts import broker_connection as bc
from services.production.accounts import fyers_client as fc
from services.production.accounts import kite_client as kc
from services.production.accounts import upstox_client as uc
from services.production.api import connect_guides, upstox_fetch
from services.production.api.routes_identity import current_session
from services.production.db import models as m

_SALT = {
    "zerodha": "kite-sign-in",
    "upstox": "upstox-sign-in",
    "fyers": "fyers-sign-in",
    "dhan": "dhan-sign-in",
}
"""Each broker's own state, so a state made for one broker's sign-in finishes no other's. Dhan's
consent sign-in carries no state through Dhan, so its route keeps this one in a signed cookie
(``routes_connect_dhan``)."""


def state(request: Request, key: str) -> str:
    """A value only his signed-in session can make, carried through the broker's sign-in and
    back."""
    secret = request.app.state.settings.secret_key
    form_token = auth.csrf_token(current_session(request), secret)
    mac = hmac.new(secret.encode(), f"{_SALT[key]}:{form_token}".encode(), hashlib.sha256)
    return mac.hexdigest()[:32]


def matches(request: Request, key: str, given: str) -> bool:
    """Whether the state the broker sent back is the one his session makes."""
    return hmac.compare_digest(given, state(request, key))


def redirect_url(request: Request, key: str) -> str:
    """Scope's own callback, as he pastes it into his app: the address this request came to."""
    return str(request.base_url).rstrip("/") + connect_guides.BY_BROKER[key].redirect_path


def _url(request: Request, key: str, api_key: str) -> str:
    if key == "zerodha":
        return kc.login_url(api_key, state(request, key))
    if key == "upstox":
        return uc.login_url(api_key, redirect_url(request, key), state(request, key))
    return fc.login_url(api_key, redirect_url(request, key), state(request, key))


def login_url(key: str):
    """The broker's sign-in page for him, as ``connect_sync.Flow.login_url`` asks it."""

    def sign_in(request: Request, sess: Session, trader: m.Trader) -> str | None:
        if key == upstox_fetch.BROKER and not upstox_fetch.open_to_traders():
            return None
        app = bc.app_for(sess, trader, key, request.app.state.settings.file_key)
        if app is None:
            return None
        return _url(request, key, app.api_key)

    return sign_in
