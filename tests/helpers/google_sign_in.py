"""Continue with Google, faked for tests (TICKET-1383): Google's token endpoint is the app's
``google_transport``, answering with an ID token built from the claims a test chooses. Moved out
of tests/unit/api/test_continue_with_google.py so another test can sign in with Google too
(no test file imports another). Nothing here reaches Google.

The ID token is signed with a test RSA key made here, and the same transport answers Google's
key set (JWKS) with that key's public half, so the app checks a real RS256 signature.
"""

from __future__ import annotations

import base64
import dataclasses
import json
import time
import urllib.parse

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding, rsa

CLIENT_ID = "test-client.apps.googleusercontent.com"
CLIENT_SECRET = "test-secret-never-shown"
SUB = "109876543210987654321"
EMAIL = "a.trader@example.com"
TOKEN_URL = "https://oauth2.googleapis.com/token"
KEYS_URL = "https://www.googleapis.com/oauth2/v3/certs"
KID = "test-key-1"
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
"""Google's signing key, as far as the app under test knows: its public half is the JWKS."""


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _int(number: int) -> str:
    return _b64(number.to_bytes((number.bit_length() + 7) // 8, "big"))


def jwk(key: rsa.RSAPrivateKey = KEY, kid: str = KID) -> dict:
    public = key.public_key().public_numbers()
    return {
        "kty": "RSA",
        "alg": "RS256",
        "use": "sig",
        "kid": kid,
        "n": _int(public.n),
        "e": _int(public.e),
    }


class FakeGoogle:
    """Google's token endpoint, answering the code exchange with an ID token of these claims,
    and Google's key set. ``signed_with``, ``kid`` and ``alg`` change how the next ID token is
    signed; ``keys`` is the key set served; ``keys_status`` its answer's status."""

    def __init__(self, **claims) -> None:
        self.claims = claims
        self.status = 200
        self.asked: list[dict[str, str]] = []
        self.signed_with = KEY
        self.kid = KID
        self.alg = "RS256"
        self.keys: list[dict] = [jwk()]
        self.keys_status = 200
        self.key_fetches = 0

    def __call__(self, method, url, headers, body, timeout):
        if method == "GET" and url == KEYS_URL:
            self.key_fetches += 1
            return self.keys_status, json.dumps({"keys": self.keys}).encode()
        assert method == "POST" and url == TOKEN_URL
        self.asked.append(dict(urllib.parse.parse_qsl(body.decode())))
        if self.status != 200:
            return self.status, b'{"error": "invalid_grant"}'
        token = id_token(self.claims, key=self.signed_with, kid=self.kid, alg=self.alg)
        return 200, json.dumps({"id_token": token, "access_token": "x"}).encode()


def id_token(
    claims: dict, *, key: rsa.RSAPrivateKey = KEY, kid: str = KID, alg: str = "RS256"
) -> str:
    """An ID token of these claims, signed RS256 with ``key`` (a test's own RSA key)."""
    head = _b64(json.dumps({"alg": alg, "kid": kid, "typ": "JWT"}).encode())
    body = _b64(json.dumps(claims).encode())
    signing_input = f"{head}.{body}".encode()
    if alg == "RS256":
        signature = key.sign(signing_input, padding.PKCS1v15(), hashes.SHA256())
    else:
        signature = b"not-a-signature"
    return f"{head}.{body}.{_b64(signature)}"


def google_on(client, google: FakeGoogle | None = None):
    """The client's app with the Google client set, and Google faked."""
    state = client.app.state
    state.settings = dataclasses.replace(
        state.settings, google_client_id=CLIENT_ID, google_client_secret=CLIENT_SECRET
    )
    state.google_transport = google or FakeGoogle()
    return client


def go_to_google(client, intent: str = "sign-in") -> dict[str, str]:
    """A tap on Continue with Google: Scope's redirect to Google, read back as its query."""
    sent = client.get(f"/auth/google/start?intent={intent}", follow_redirects=False)
    assert sent.status_code == 303
    where = urllib.parse.urlsplit(sent.headers["location"])
    assert f"{where.scheme}://{where.netloc}{where.path}" == (
        "https://accounts.google.com/o/oauth2/v2/auth"
    )
    return dict(urllib.parse.parse_qsl(where.query))


def come_back(client, *, sub: str = SUB, email: str = EMAIL, verified: bool = True, **changed):
    """Google's answer for this sign-in: the callback, with the state and nonce Scope sent."""
    asked = go_to_google(client, changed.pop("intent", "sign-in"))
    claims = {
        "iss": "https://accounts.google.com",
        "aud": CLIENT_ID,
        "sub": sub,
        "email": email,
        "email_verified": verified,
        "nonce": asked["nonce"],
        "exp": int(time.time()) + 3600,
        "iat": int(time.time()),
    }
    claims.update(changed.pop("claims", {}))
    client.app.state.google_transport.claims = claims
    state = changed.pop("state", asked["state"])
    return client.get(f"/auth/google/callback?code=a-code&state={state}", follow_redirects=False)
