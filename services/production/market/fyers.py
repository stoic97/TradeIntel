"""The server's connection to Fyers, for market data only (TICKET-998, ADR 008).

**The app's keys** come from ``/etc/scope/scope.env``: ``FYERS_APP_ID``, ``FYERS_SECRET_KEY`` and
``FYERS_REDIRECT_URI``, the address the app is registered with in the Fyers dashboard. None of them
is in the repository. Without all three, ``from_env`` is None: the admin card says Fyers isn't set
up here, and the sync does nothing. Staging gets no keys.

**Logging in** is the broker's own page. When the registered address is the server's
``/admin/fyers/callback``, the broker comes straight back with the day's code (one click). When it
is anything else (the existing app's lands on google.com), the admin pastes the address bar into
the card. Either way ``exchange`` turns the code into the day's token, which goes straight to
``token.save`` and nowhere else, and the refresh token that comes with it, which goes straight to
``renewal.keep_refresh``.

**Renewing** is Fyers' ``POST /api/v3/validate-refresh-token``: the app's hash, the refresh token
and the account's PIN give a new day's token with nobody signing in. The SDK has no call for it,
so ``renew`` sends it with the standard library. Its errors carry the broker's code, a number,
and never what was sent.

**Pacing.** ``Paced`` wraps the history client: at most one request a second, and a busy answer
(429) is waited out, 2 s then 4, 8 and 16, before it is handed back for the next run. The clock and
the sleep are passed in, so tests never wait.
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass

from services.production.accounts.fyers_client import urllib_transport

CALLBACK = "/admin/fyers/callback"
RENEW_URL = "https://api-t1.fyers.in/api/v3/validate-refresh-token"
RENEW_TIMEOUT = 20
DEFAULT_TRANSPORT = urllib_transport
"""(method, url, headers, body, timeout) -> (status, body). Tests put a fake here."""
BUSY = 429
BACKOFF = (2, 4, 8, 16)


class ExchangeFailed(Exception):
    """The broker wouldn't turn the code into a token. The message never holds the code."""


class RenewalFailed(Exception):
    """The day's login couldn't be renewed. The message never holds the token or the PIN."""


class RenewalRefused(RenewalFailed):
    """The broker answered and said no: a wrong PIN or a refresh token it no longer takes."""


class RenewalUnreachable(RenewalFailed):
    """The broker didn't answer, or answered with a server error: worth trying on the next run."""


@dataclass(frozen=True, repr=False)
class Login:
    """What a sign-in or a renewal hands back. Its repr names neither token."""

    access_token: str
    refresh_token: str | None = None

    def __repr__(self) -> str:
        return "Login(<hidden>)"


@dataclass(frozen=True)
class FyersApp:
    app_id: str
    secret: str
    redirect_uri: str

    @property
    def comes_back_here(self) -> bool:
        """Whether the broker's login returns to the server, so one click is enough."""
        return self.redirect_uri.rstrip("/").endswith(CALLBACK)


def from_env() -> FyersApp | None:
    keys = [
        os.environ.get(k, "").strip()
        for k in ("FYERS_APP_ID", "FYERS_SECRET_KEY", "FYERS_REDIRECT_URI")
    ]
    return FyersApp(*keys) if all(keys) else None


def _session(app: FyersApp, state: str | None = None):
    from fyers_apiv3 import fyersModel

    return fyersModel.SessionModel(
        client_id=app.app_id,
        secret_key=app.secret,
        redirect_uri=app.redirect_uri,
        response_type="code",
        grant_type="authorization_code",
        state=state,
    )


def login_url(app: FyersApp, state: str) -> str:
    """The broker's login page for this app. It carries no secret."""
    return _session(app, state).generate_authcode()


def exchange(app: FyersApp, code: str) -> Login:
    """The day's token and the refresh token for this code, or ExchangeFailed. Codes last
    minutes and work once."""
    session = _session(app)
    session.set_token(code)
    try:
        answer = session.generate_token()
    except Exception as exc:  # noqa: BLE001 - a network failure is a refusal here, not a crash
        raise ExchangeFailed(f"the broker couldn't be reached ({exc.__class__.__name__})") from None
    if isinstance(answer, dict) and answer.get("s") == "ok" and answer.get("access_token"):
        return Login(answer["access_token"], answer.get("refresh_token") or None)
    raise ExchangeFailed("the code has expired or was used already")


def _code(answer: object) -> str:
    code = answer.get("code") if isinstance(answer, dict) else None
    return str(code) if isinstance(code, int) else "none given"


def renew(app: FyersApp, refresh_token: str, pin: str, *, transport=None) -> Login:
    """A new day's token from the refresh token and the PIN, or RenewalRefused / Unreachable."""
    body = json.dumps(
        {
            "grant_type": "refresh_token",
            "appIdHash": hashlib.sha256(f"{app.app_id}:{app.secret}".encode()).hexdigest(),
            "refresh_token": refresh_token,
            "pin": pin,
        }
    ).encode()
    send = transport or DEFAULT_TRANSPORT
    try:
        status, raw = send(
            "POST", RENEW_URL, {"Content-Type": "application/json"}, body, RENEW_TIMEOUT
        )
    except Exception as exc:  # noqa: BLE001 - any failure to reach the broker is the same here
        raise RenewalUnreachable(
            f"the broker couldn't be reached ({exc.__class__.__name__})"
        ) from None
    if status >= 500:
        raise RenewalUnreachable(f"the broker couldn't be reached (HTTP {status})")
    try:
        answer = json.loads(raw.decode())
    except (UnicodeDecodeError, ValueError):
        answer = None
    if isinstance(answer, dict) and answer.get("s") == "ok" and answer.get("access_token"):
        return Login(answer["access_token"], answer.get("refresh_token") or None)
    raise RenewalRefused(f"the broker refused (HTTP {status}, code {_code(answer)})")


def history_client(app: FyersApp, access_token: str):
    from fyers_apiv3 import fyersModel

    logs = tempfile.mkdtemp(
        prefix="fyers-"
    )  # the library writes request logs; keep them out of the app
    return fyersModel.FyersModel(
        client_id=app.app_id, token=access_token, is_async=False, log_path=logs + "/"
    )


class Paced:
    """A history client asked at most once a second, waiting out a busy broker."""

    def __init__(
        self,
        client,
        *,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
        gap: float = 1.0,
    ) -> None:
        self.client, self.clock, self.sleep, self.gap = client, clock, sleep, gap
        self._last: float | None = None

    def _wait(self) -> None:
        if self._last is not None:
            left = self.gap - (self.clock() - self._last)
            if left > 0:
                self.sleep(left)
        self._last = self.clock()

    def history(self, data: dict) -> dict:
        self._wait()
        answer = self.client.history(data)
        for pause in BACKOFF:
            if not (isinstance(answer, dict) and answer.get("code") == BUSY):
                break
            self.sleep(pause)
            self._last = self.clock()
            answer = self.client.history(data)
        return answer
