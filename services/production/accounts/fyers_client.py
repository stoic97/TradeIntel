"""Fyers' API v3, read-only: his profile and the day's trades, and the sign-in exchange.

This is the trader's own connection, through the app he makes on Fyers' API dashboard. It shares
nothing with the server's market-data login (``services/production/market``): not the app, not the
token, not the storage, not the library. Fyers' own client library can place orders, so it is not
used here; this module speaks HTTP itself, through ``_ALLOWED``.

Consent promises that Scope's connection to Fyers only ever asks for his trades, and a Fyers key
could place an order, so the promise is this module. Every request is checked against ``_ALLOWED``
before anything is sent: ``GET /profile``, ``GET /tradebook``, and the one POST Fyers needs to turn
his sign-in into a day's key, ``/validate-authcode``. There is no way to send another method or to
reach any other path. Fyers' Trade History report is left out until it is measured on a live
account: its documentation gives no earliest date and its sample disagrees with its own table.

The App ID is sent as Fyers asks, in the ``Authorization`` header with the day's token. The
secret is sent nowhere at all: Fyers asks for ``appIdHash``, SHA-256 of ``app_id:app_secret``.
Neither the secret nor the day's token ever goes into a URL, a log line, an exception's text or
the client's repr. Every failure becomes one of two answers: ``TokenRejected`` (the key has ended
or is no good, or the sign-in could not be exchanged) or ``FyersUnavailable`` (anything else).

Shapes from Fyers' API v3 documentation (https://fyers.in/api-docs/v3/, read 20 Dec 2026): the
login is ``GET /generate-authcode`` with ``client_id``, ``redirect_uri``, ``response_type=code``
and ``state``; the exchange is ``POST /validate-authcode`` with ``grant_type``, ``appIdHash`` and
``code``; every later call sends ``Authorization: app_id:access_token``; answers carry ``s`` ("ok"
or "error") and ``code``; an expired or invalid token is code -8, -15, -16 or -17; the trade book
is "all the trades executed in your account today"; "Access tokens expire daily at 6:30 AM".
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

BASE = "https://api-t1.fyers.in/api/v3"
LOGIN = BASE + "/generate-authcode"
TIMEOUT_SECONDS = 15.0
IST = ZoneInfo("Asia/Kolkata")

_PROFILE = ("GET", "/profile")
_TRADES = ("GET", "/tradebook")
_EXCHANGE = ("POST", "/validate-authcode")
_ALLOWED = frozenset({_PROFILE, _TRADES, _EXCHANGE})

_TOKEN_CODES = frozenset({-8, -15, -16, -17})
"""Fyers' codes for a token that has expired or is invalid (its authentication pages)."""

Transport = Callable[[str, str, dict[str, str], bytes | None, float], tuple[int, bytes]]
"""(method, url, headers, body, timeout) -> (status, body). Tests pass a fake; Scope uses urllib."""


class FyersError(Exception):
    """Something about talking to Fyers. The message never carries a secret or a token."""


class NotAllowed(FyersError):
    """A request outside the allowed ones: refused before anything is sent."""


class TokenRejected(FyersError):
    """Fyers says the key has ended or is no good, or would not exchange the sign-in."""


class FyersUnavailable(FyersError):
    """Fyers could not be reached or did not answer with his data."""


def next_six_thirty(now: datetime) -> datetime:
    """When a key made at ``now`` ends, by Fyers' documentation: the next 06:30 in India."""
    local = now.astimezone(IST)
    end = local.replace(hour=6, minute=30, second=0, microsecond=0)
    return end if local < end else end + timedelta(days=1)


def _token_exp(token: str) -> datetime | None:
    """The token's own ``exp``, where it is a JWT carrying one; never its other claims."""
    try:
        payload = token.split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
        return datetime.fromtimestamp(int(claims["exp"]), UTC)
    except (IndexError, ValueError, KeyError, TypeError, binascii.Error):
        return None


def key_ends(token: str, now: datetime) -> datetime:
    """When Scope stops using a day's key: the next 06:30 in India, or the token's own end where
    it says an earlier one. Fyers' pages say 6:30 AM; the earlier of the two is never too late."""
    documented = next_six_thirty(now)
    own = _token_exp(token)
    return own if own is not None and now < own < documented else documented


def login_url(app_id: str, redirect_uri: str, state: str) -> str:
    """Fyers' login page for his app, carrying ``state`` back to Scope's callback."""
    query = urllib.parse.urlencode(
        {
            "client_id": app_id,
            "redirect_uri": redirect_uri,
            "response_type": "code",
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


class FyersClient:
    """One trader's connection to Fyers through his own app, for one sign-in or one fetch."""

    def __init__(
        self,
        app_id: str,
        access_token: str | None = None,
        transport: Transport | None = None,
        timeout: float = TIMEOUT_SECONDS,
    ) -> None:
        self._app_id = app_id
        self._token = access_token
        self._transport = transport or urllib_transport
        self._timeout = timeout

    def __repr__(self) -> str:
        return "FyersClient(app_id=<kept>, access_token=<kept>)"

    __str__ = __repr__

    def _send(
        self,
        method: str,
        path: str,
        payload: dict[str, str] | None = None,
        *,
        refusal_rejects: bool = False,
    ) -> dict:
        if (method, path) not in _ALLOWED:
            raise NotAllowed("only Fyers' profile, the day's trades and the sign-in are asked for")
        headers = {"Accept": "application/json"}
        if self._token is not None:
            headers["Authorization"] = f"{self._app_id}:{self._token}"
        body = None
        if payload is not None:
            headers["Content-Type"] = "application/json"
            body = json.dumps(payload).encode()
        try:
            status, raw = self._transport(method, BASE + path, headers, body, self._timeout)
        except Exception:  # noqa: BLE001 - any failure to reach Fyers is the same answer
            raise FyersUnavailable("Fyers could not be reached") from None
        try:
            answer = json.loads(raw.decode("utf-8")) if raw else None
        except (UnicodeDecodeError, ValueError):
            answer = None
        code = answer.get("code") if isinstance(answer, dict) else None
        if status in (401, 403) or code in _TOKEN_CODES:
            raise TokenRejected("Fyers did not accept the key: it has ended or is no good")
        if (
            refusal_rejects
            and status < 500
            and isinstance(answer, dict)
            and answer.get("s") == "error"
        ):
            raise TokenRejected("Fyers did not exchange the sign-in")
        if status >= 400 or not isinstance(answer, dict) or answer.get("s") != "ok":
            raise FyersUnavailable(f"Fyers answered {status}{f' ({code})' if code else ''}")
        return answer

    def exchange(self, auth_code: str, app_secret: str) -> str:
        """His sign-in made into a day's key. Only the access token is taken from the answer."""
        app_id_hash = hashlib.sha256(f"{self._app_id}:{app_secret}".encode()).hexdigest()
        payload = {"grant_type": "authorization_code", "appIdHash": app_id_hash, "code": auth_code}
        # A sign-in Fyers answers with an error (a spent or wrong code, a wrong secret) is a
        # refusal of the sign-in, not Fyers being away; a failure to reach it stays away.
        answer = self._send(*_EXCHANGE, payload, refusal_rejects=True)
        token = answer.get("access_token")
        if not isinstance(token, str) or not token:
            raise TokenRejected("Fyers did not exchange the sign-in")
        return token

    def profile(self) -> dict:
        data = self._send(*_PROFILE).get("data")
        if not isinstance(data, dict):
            raise FyersUnavailable("Fyers' profile answer could not be read")
        return data

    def client_id(self) -> str:
        """The Fyers client ID of the account the day's key belongs to (``fy_id``)."""
        return str(self.profile().get("fy_id") or "").strip().upper()

    def trades(self) -> list[dict]:
        """Every trade of the day, as Fyers' trade book lists them."""
        data = self._send(*_TRADES).get("tradeBook")
        if data is None:
            return []
        if not isinstance(data, list):
            raise FyersUnavailable("Fyers' trades answer could not be read")
        return [t for t in data if isinstance(t, dict)]
