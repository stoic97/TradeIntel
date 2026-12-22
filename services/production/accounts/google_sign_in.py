"""Continue with Google: the way to Google and the way back, with nothing kept.

The way there (``start``): Google's sign-in page for this app, asking only for ``openid email``,
with a state, a nonce and a PKCE challenge made fresh for this one sign-in. The three secrets of
the sign-in go into a signed cookie the browser carries back, so nothing is stored on the server
for a sign-in that is never finished, and a return Scope did not start has nothing to match.

The way back (``finish``): the code is exchanged at Google's token endpoint, server to server,
with the client secret and the PKCE verifier. The ID token in that answer is read, not
signature-checked: it came straight from Google over HTTPS in answer to Scope's own secret, which
is the case OpenID Connect Core 1.0 section 3.1.3.7 allows to rely on TLS instead. Its claims are
still checked: Google issued it, for this client, not expired, carrying this sign-in's nonce, for
an account whose email Google has verified. What comes out is Google's account id and its email;
the tokens are dropped here and never stored.

The standard library's HTTP, as the broker clients use, so no client library is added for one
request.
"""

from __future__ import annotations

import base64
import hashlib
import json
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass

from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

AUTHORIZE = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN = "https://oauth2.googleapis.com/token"
ISSUERS = frozenset({"https://accounts.google.com", "accounts.google.com"})
SCOPES = "openid email"
CALLBACK_PATH = "/auth/google/callback"
TIMEOUT_SECONDS = 10.0

SIGN_IN = "sign-in"
CONNECT = "connect"
INTENTS = frozenset({SIGN_IN, CONNECT})

STARTED_COOKIE = "scope_google"
NEW_ACCOUNT_COOKIE = "scope_google_new"
COOKIE_PATH = "/auth/google"
STARTED_SALT = "scope-google-started"
NEW_ACCOUNT_SALT = "scope-google-new-account"
MAX_AGE_SECONDS = 10 * 60
"""Ten minutes from the tap to Google's answer, and again from there to choosing a login id."""

Transport = Callable[[str, str, dict, bytes | None, float], tuple[int, bytes]]


def urllib_transport(method, url, headers, body, timeout):
    request = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as answered:
        return answered.code, answered.read()


class SignInRefused(Exception):
    """Google's answer can't be trusted, or there was none. The message is for the log only."""


@dataclass(frozen=True)
class Identity:
    """Who Google says signed in: its own id for the account, and the account's email."""

    sub: str
    email: str


@dataclass(frozen=True)
class Started:
    url: str
    cookie: str


def _challenge(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode()).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode()


def start(client_id: str, redirect_uri: str, intent: str, secret_key: str) -> Started:
    """Google's sign-in page for this sign-in, and the sealed cookie that remembers it."""
    if intent not in INTENTS:
        raise ValueError(f"not a Google sign-in intent: {intent!r}")
    state, nonce, verifier = (secrets.token_urlsafe(n) for n in (24, 24, 48))
    query = urllib.parse.urlencode(
        {
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": SCOPES,
            "state": state,
            "nonce": nonce,
            "code_challenge": _challenge(verifier),
            "code_challenge_method": "S256",
            "prompt": "select_account",
        }
    )
    sealed = URLSafeTimedSerializer(secret_key, salt=STARTED_SALT).dumps(
        {"s": state, "n": nonce, "v": verifier, "i": intent}
    )
    return Started(url=f"{AUTHORIZE}?{query}", cookie=sealed)


def opened(raw: str | None, secret_key: str, salt: str) -> dict | None:
    """A cookie this module sealed, younger than ten minutes; None for anything else."""
    if not raw:
        return None
    try:
        data = URLSafeTimedSerializer(secret_key, salt=salt).loads(raw, max_age=MAX_AGE_SECONDS)
    except (BadSignature, SignatureExpired):
        return None
    return data if isinstance(data, dict) else None


def seal_new_account(identity: Identity, secret_key: str) -> str:
    """Google's answer for an account Scope doesn't know, carried to the login id step."""
    return URLSafeTimedSerializer(secret_key, salt=NEW_ACCOUNT_SALT).dumps(
        {"sub": identity.sub, "email": identity.email}
    )


def new_account(raw: str | None, secret_key: str) -> Identity | None:
    data = opened(raw, secret_key, NEW_ACCOUNT_SALT)
    if data is None or not data.get("sub") or not data.get("email"):
        return None
    return Identity(sub=str(data["sub"]), email=str(data["email"]))


def _claims(id_token: str) -> dict:
    try:
        payload = id_token.split(".")[1]
        padded = payload + "=" * (-len(payload) % 4)
        claims = json.loads(base64.urlsafe_b64decode(padded))
    except (IndexError, ValueError):
        raise SignInRefused("the ID token could not be read") from None
    if not isinstance(claims, dict):
        raise SignInRefused("the ID token could not be read")
    return claims


def finish(
    *,
    code: str,
    verifier: str,
    nonce: str,
    client_id: str,
    client_secret: str,
    redirect_uri: str,
    transport: Transport | None = None,
    now: float | None = None,
) -> Identity:
    """The code made into who signed in; SignInRefused for anything that doesn't check out."""
    form = urllib.parse.urlencode(
        {
            "code": code,
            "client_id": client_id,
            "client_secret": client_secret,
            "redirect_uri": redirect_uri,
            "grant_type": "authorization_code",
            "code_verifier": verifier,
        }
    ).encode()
    headers = {"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"}
    try:
        status, raw = (transport or urllib_transport)("POST", TOKEN, headers, form, TIMEOUT_SECONDS)
    except Exception:  # noqa: BLE001 - any failure to reach Google is the same answer
        raise SignInRefused("Google could not be reached") from None
    try:
        answer = json.loads(raw.decode("utf-8")) if raw else None
    except (UnicodeDecodeError, ValueError):
        answer = None
    if status != 200 or not isinstance(answer, dict) or not answer.get("id_token"):
        raise SignInRefused(f"Google's token endpoint answered {status}")

    claims = _claims(str(answer["id_token"]))
    audience = claims.get("aud")
    audiences = audience if isinstance(audience, list) else [audience]
    expires = claims.get("exp")
    if claims.get("iss") not in ISSUERS:
        raise SignInRefused("the ID token is not Google's")
    if client_id not in audiences:
        raise SignInRefused("the ID token is for another client")
    if not isinstance(expires, int | float) or expires <= (now if now is not None else time.time()):
        raise SignInRefused("the ID token has expired")
    if not secrets.compare_digest(str(claims.get("nonce", "")), nonce):
        raise SignInRefused("the ID token is for another sign-in")
    if claims.get("email_verified") is not True:
        raise SignInRefused("Google has not verified this account's email")
    sub, email = str(claims.get("sub") or ""), str(claims.get("email") or "")
    if not sub or not email:
        raise SignInRefused("the ID token names no account")
    return Identity(sub=sub, email=email)
