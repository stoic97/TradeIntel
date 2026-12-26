"""Continue with Google: the way to Google and the way back, with nothing kept.

The way there (``start``): Google's sign-in page for this app, asking only for ``openid email``,
with a state, a nonce and a PKCE challenge made fresh for this one sign-in. The three secrets of
the sign-in go into a signed cookie the browser carries back, so nothing is stored on the server
for a sign-in that is never finished, and a return Scope did not start has nothing to match.

The way back (``finish``): the code is exchanged at Google's token endpoint, server to server,
with the client secret and the PKCE verifier. The ID token in that answer has its RS256
signature checked against Google's published key set (``GoogleKeys``, kept for an hour and
fetched again once when a token names a key it doesn't hold, which is how Google rotates them).
Then its claims: Google issued it, for this client, not expired, carrying this sign-in's nonce,
for an account whose email Google has verified. What comes out is Google's account id and its
email; the tokens are dropped here and never stored.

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

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

AUTHORIZE = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN = "https://oauth2.googleapis.com/token"
KEYS = "https://www.googleapis.com/oauth2/v3/certs"
KEYS_KEPT_SECONDS = 60 * 60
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


def _unpadded(part: str) -> bytes:
    return base64.urlsafe_b64decode(part + "=" * (-len(part) % 4))


def _json_part(part: str) -> dict:
    try:
        data = json.loads(_unpadded(part))
    except ValueError:
        raise SignInRefused("the ID token could not be read") from None
    if not isinstance(data, dict):
        raise SignInRefused("the ID token could not be read")
    return data


def _public_key(key: dict) -> rsa.RSAPublicKey | None:
    try:
        n = int.from_bytes(_unpadded(str(key["n"])), "big")
        e = int.from_bytes(_unpadded(str(key["e"])), "big")
        return rsa.RSAPublicNumbers(e, n).public_key()
    except (KeyError, ValueError, TypeError):
        return None


class GoogleKeys:
    """Google's ID-token signing keys, by key id, fetched from ``KEYS`` and kept for
    ``KEYS_KEPT_SECONDS``. One per app (``app.state.google_keys``)."""

    def __init__(self) -> None:
        self._keys: dict[str, rsa.RSAPublicKey] = {}
        self._fetched_at: float | None = None

    def _fetch(self, transport: Transport, now: float) -> None:
        try:
            status, raw = transport(
                "GET", KEYS, {"Accept": "application/json"}, None, TIMEOUT_SECONDS
            )
            answer = json.loads(raw.decode("utf-8")) if status == 200 else None
        except Exception:  # noqa: BLE001 - any failure to reach Google is the same answer
            answer = None
        if not isinstance(answer, dict) or not isinstance(answer.get("keys"), list):
            raise SignInRefused("Google's keys could not be fetched")
        keys: dict[str, rsa.RSAPublicKey] = {}
        for key in answer["keys"]:
            if isinstance(key, dict) and key.get("kty") == "RSA" and key.get("kid"):
                public = _public_key(key)
                if public is not None:
                    keys[str(key["kid"])] = public
        self._keys, self._fetched_at = keys, now

    def _key(self, kid: str, transport: Transport, now: float) -> rsa.RSAPublicKey:
        stale = self._fetched_at is None or now - self._fetched_at >= KEYS_KEPT_SECONDS
        if stale or kid not in self._keys:
            self._fetch(transport, now)
        if kid not in self._keys:
            raise SignInRefused("the ID token names a key Google doesn't publish")
        return self._keys[kid]

    def verify(self, id_token: str, *, transport: Transport, now: float | None = None) -> dict:
        """The claims of an ID token whose RS256 signature is one of Google's keys."""
        parts = id_token.split(".")
        if len(parts) != 3:
            raise SignInRefused("the ID token could not be read")
        header, claims = _json_part(parts[0]), _json_part(parts[1])
        if header.get("alg") != "RS256" or not header.get("kid"):
            raise SignInRefused("the ID token is not signed RS256")
        key = self._key(str(header["kid"]), transport, now if now is not None else time.time())
        try:
            key.verify(
                _unpadded(parts[2]),
                f"{parts[0]}.{parts[1]}".encode(),
                padding.PKCS1v15(),
                hashes.SHA256(),
            )
        except (InvalidSignature, ValueError):
            raise SignInRefused("the ID token's signature is not Google's") from None
        return claims


def finish(
    *,
    code: str,
    verifier: str,
    nonce: str,
    client_id: str,
    client_secret: str,
    redirect_uri: str,
    keys: GoogleKeys,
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
    send = transport or urllib_transport
    try:
        status, raw = send("POST", TOKEN, headers, form, TIMEOUT_SECONDS)
    except Exception:  # noqa: BLE001 - any failure to reach Google is the same answer
        raise SignInRefused("Google could not be reached") from None
    try:
        answer = json.loads(raw.decode("utf-8")) if raw else None
    except (UnicodeDecodeError, ValueError):
        answer = None
    if status != 200 or not isinstance(answer, dict) or not answer.get("id_token"):
        raise SignInRefused(f"Google's token endpoint answered {status}")

    claims = keys.verify(str(answer["id_token"]), transport=send, now=now)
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
