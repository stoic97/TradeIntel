"""Continue with Google, faked for tests (TICKET-1383): Google's token endpoint is the app's
``google_transport``, answering with an ID token built from the claims a test chooses. Moved out
of tests/unit/api/test_continue_with_google.py so another test can sign in with Google too
(no test file imports another). Nothing here reaches Google.
"""

from __future__ import annotations

import base64
import dataclasses
import json
import time
import urllib.parse

CLIENT_ID = "test-client.apps.googleusercontent.com"
CLIENT_SECRET = "test-secret-never-shown"
SUB = "109876543210987654321"
EMAIL = "a.trader@example.com"


class FakeGoogle:
    """Google's token endpoint: answers the code exchange with an ID token of these claims."""

    def __init__(self, **claims) -> None:
        self.claims = claims
        self.status = 200
        self.asked: list[dict[str, str]] = []

    def __call__(self, method, url, headers, body, timeout):
        assert method == "POST" and url == "https://oauth2.googleapis.com/token"
        self.asked.append(dict(urllib.parse.parse_qsl(body.decode())))
        if self.status != 200:
            return self.status, b'{"error": "invalid_grant"}'
        return 200, json.dumps({"id_token": id_token(self.claims), "access_token": "x"}).encode()


def id_token(claims: dict) -> str:
    def part(data: dict) -> str:
        return base64.urlsafe_b64encode(json.dumps(data).encode()).rstrip(b"=").decode()

    return f"{part({'alg': 'RS256'})}.{part(claims)}.c2lnbmF0dXJl"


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
