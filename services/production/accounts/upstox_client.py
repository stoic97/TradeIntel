"""Upstox's API through his own app: read his trades, and make his sign-in into a day's key.

Consent version 3 promises that Scope's connection to Upstox "only ever asks for your trades". An
Upstox token could place an order, so the promise is this module: every request is one of three,
checked before anything is sent (``_ALLOWED``). Two are reads, his profile and the day's trades;
the third is the one POST, ``/v2/login/authorization/token``, which turns the code Upstox sends
back after he signs in on Upstox's own page into the day's token. No other method or path can be
sent, so no order path can be reached.

What is sent and never shown: the day's token (``Authorization: Bearer``), and, for the exchange
only, his app's key and secret, in the request body as Upstox asks. None of them is ever logged,
put in a URL, in an exception's text or in the client's repr. Every failure becomes one of two
answers: ``TokenRejected`` (401: the token, or the sign-in's code, is no good or has ended) or
``UpstoxUnavailable`` (anything else).

Shapes from Upstox's own documentation (upstox.com/developer/api-documentation, its Get Token,
Get Profile and Get Trades pages, read 18 Dec 2026):

- Authorize: ``https://api.upstox.com/v2/login/authorization/dialog`` with ``response_type=code``,
  ``client_id``, ``redirect_uri`` and ``state``; Upstox sends him back with ``code`` and ``state``.
- Get Token: ``POST /v2/login/authorization/token`` with ``code``, ``client_id``,
  ``client_secret``, ``redirect_uri`` and ``grant_type=authorization_code``. The answer carries
  ``user_id`` ("commonly referred as UCC") and ``access_token``, which lasts "until 3:30 AM the
  following day, regardless of the time it was generated".
- Get Profile: ``GET /v2/user/profile``, ``data.user_id``.
- Get Trades: ``GET /v2/order/trades/get-trades-for-day``, "all trades executed for the day".
"""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

BASE = "https://api.upstox.com"
LOGIN = "https://api.upstox.com/v2/login/authorization/dialog"
TIMEOUT_SECONDS = 15.0
IST = ZoneInfo("Asia/Kolkata")

_PROFILE = ("GET", "/v2/user/profile")
_TRADES = ("GET", "/v2/order/trades/get-trades-for-day")
_EXCHANGE = ("POST", "/v2/login/authorization/token")
_ALLOWED = frozenset({_PROFILE, _TRADES, _EXCHANGE})

Transport = Callable[[str, str, dict[str, str], bytes | None, float], tuple[int, bytes]]
"""(method, url, headers, body, timeout) -> (status, body). Tests pass a fake; Scope uses urllib."""


class UpstoxError(Exception):
    """Something about talking to Upstox. The message never carries a key, secret or token."""


class NotAllowed(UpstoxError):
    """A request outside the allowed ones: refused before anything is sent."""


class TokenRejected(UpstoxError):
    """Upstox says the token has ended or is no good, or would not exchange the sign-in."""


class UpstoxUnavailable(UpstoxError):
    """Upstox could not be reached or did not answer with his data."""


def next_half_past_three(now: datetime) -> datetime:
    """When a token made at ``now`` ends: the next 03:30 in India after it."""
    local = now.astimezone(IST)
    ends = local.replace(hour=3, minute=30, second=0, microsecond=0)
    return ends if local < ends else ends + timedelta(days=1)


def login_url(api_key: str, redirect_uri: str, state: str) -> str:
    """Upstox's own sign-in page for his app, carrying ``state`` back to Scope's callback."""
    query = urllib.parse.urlencode(
        {
            "response_type": "code",
            "client_id": api_key,
            "redirect_uri": redirect_uri,
            "state": state,
        }
    )
    return f"{LOGIN}?{query}"


def urllib_transport(method, url, headers, body, timeout):
    """The standard library's HTTP, so no client library is added for three requests."""
    request = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as answered:
        return answered.code, answered.read()


class UpstoxClient:
    """One trader's connection to Upstox through his own app, for one sign-in or one fetch."""

    def __init__(
        self,
        access_token: str | None = None,
        transport: Transport | None = None,
        timeout: float = TIMEOUT_SECONDS,
    ) -> None:
        self._token = access_token
        self._transport = transport or urllib_transport
        self._timeout = timeout

    def __repr__(self) -> str:
        return "UpstoxClient(access_token=<kept>)"

    __str__ = __repr__

    def _send(self, method: str, path: str, form: dict[str, str] | None = None) -> dict:
        if (method, path) not in _ALLOWED:
            raise NotAllowed("only Upstox's profile, the day's trades and the sign-in are asked")
        headers = {"Accept": "application/json"}
        if self._token is not None:
            headers["Authorization"] = f"Bearer {self._token}"
        body = None
        if form is not None:
            headers["Content-Type"] = "application/x-www-form-urlencoded"
            body = urllib.parse.urlencode(form).encode()
        try:
            status, raw = self._transport(method, BASE + path, headers, body, self._timeout)
        except Exception:  # noqa: BLE001 - any failure to reach Upstox is the same answer
            raise UpstoxUnavailable("Upstox could not be reached") from None
        try:
            answer = json.loads(raw.decode("utf-8")) if raw else None
        except (UnicodeDecodeError, ValueError):
            answer = None
        if status == 401:
            raise TokenRejected("Upstox did not accept the sign-in: it has ended or is no good")
        if status >= 400 or not isinstance(answer, dict) or answer.get("status") == "error":
            raise UpstoxUnavailable(f"Upstox answered {status}")
        return answer

    def exchange(self, code: str, api_key: str, api_secret: str, redirect_uri: str) -> dict:
        """His sign-in made into a day's token: Upstox's answer, with ``user_id`` and the token.

        The one POST. Upstox takes the app's key and secret in the body; nothing of them is kept
        here or put in what is raised.
        """
        form = {
            "code": code,
            "client_id": api_key,
            "client_secret": api_secret,
            "redirect_uri": redirect_uri,
            "grant_type": "authorization_code",
        }
        answer = self._send(*_EXCHANGE, form)
        if not answer.get("access_token") or not answer.get("user_id"):
            raise UpstoxUnavailable("Upstox's sign-in answer could not be read")
        return answer

    def profile(self) -> dict:
        data = self._send(*_PROFILE).get("data")
        if not isinstance(data, dict):
            raise UpstoxUnavailable("Upstox's profile answer could not be read")
        return data

    def trades(self) -> list[dict]:
        """Every trade of the day, as Upstox lists them."""
        data = self._send(*_TRADES).get("data")
        if data is None:
            return []
        if not isinstance(data, list):
            raise UpstoxUnavailable("Upstox's trades answer could not be read")
        return [t for t in data if isinstance(t, dict)]
