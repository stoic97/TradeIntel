"""Groww's trading API, read-only: his profile, the day's orders and their trades, and nothing else.

Consent version 3 promises that Scope's connection to Groww only ever asks for his trades. For
Groww that promise is this module: every request is a GET, to one of three read paths
(``_READ_PATHS``), checked before anything is sent. Groww's token could place an order (its docs
offer no read-only token); there is no way in this module to send one.

The token is his Groww access token, from Groww's API keys page. It is sent in the
``Authorization: Bearer`` header and nowhere else: never logged, never in a URL, never in an
exception's text, never in the client's repr. Every failure becomes one of two answers:
``TokenRejected`` (HTTP 401 or 403: the token is invalid or has ended, so he pastes a new one) or
``GrowwUnavailable`` (anything else).

Shapes from Groww's own documentation (https://groww.in/trade-api/docs/curl, read 18 Dec 2026):
Get User Profile is ``GET /v1/user/detail`` (his ``ucc``); Get Order List is
``GET /v1/order/list?segment=&page=&page_size=`` (at most 100 a page), "the history of orders
executed for the day"; Get Trades for Order is ``GET /v1/order/trades/{groww_order_id}?segment=``
(at most 50 a page). Every call carries ``X-API-VERSION: 1.0``. The access token "(Expires daily
at 6:00 AM)".
"""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

BASE = "https://api.groww.in"
METHOD = "GET"
API_VERSION = "1.0"
TIMEOUT_SECONDS = 15.0
SEGMENTS = ("CASH", "FNO")
ORDER_PAGE = 100
TRADE_PAGE = 50
MAX_PAGES = 100
"""A guard on a page loop that never ends; a day's orders are far fewer pages."""
IST = ZoneInfo("Asia/Kolkata")
ENDS_AT = time(6, 0)

_READ_PATHS = (
    re.compile(r"/v1/user/detail"),
    re.compile(r"/v1/order/list"),
    re.compile(r"/v1/order/trades/[A-Za-z0-9_-]{1,64}"),
)

Transport = Callable[[str, str, dict[str, str], float], tuple[int, bytes]]
"""(method, url, headers, timeout) -> (status, body). Tests pass a fake; Scope uses urllib."""


class GrowwError(Exception):
    """Something about talking to Groww. The message never carries the token."""


class NotAllowed(GrowwError):
    """A path outside the read paths: refused before anything is sent."""


class TokenRejected(GrowwError):
    """Groww says the token is invalid or has ended (401 or 403)."""


class GrowwUnavailable(GrowwError):
    """Groww could not be reached or did not answer with his data."""


def expires_at(issued: datetime) -> datetime:
    """When a token made at ``issued`` ends: the next 06:00 IST, as Groww's docs say."""
    local = issued.astimezone(IST)
    end = datetime.combine(local.date(), ENDS_AT, tzinfo=IST)
    return end if local < end else end + timedelta(days=1)


def urllib_transport(method: str, url: str, headers: dict[str, str], timeout: float):
    """The standard library's HTTP, so no client library is added for three GETs."""
    request = urllib.request.Request(url, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as answered:
        return answered.code, answered.read()


class GrowwClient:
    """One trader's read-only connection to Groww, for one fetch."""

    def __init__(
        self, token: str, transport: Transport | None = None, timeout: float = TIMEOUT_SECONDS
    ) -> None:
        self._token = token
        self._transport = transport or urllib_transport
        self._timeout = timeout

    def __repr__(self) -> str:
        return "GrowwClient(token=<kept>)"

    __str__ = __repr__

    def _get(self, path: str, query: dict[str, str | int]) -> dict:
        if not any(p.fullmatch(path) for p in _READ_PATHS):
            raise NotAllowed("only Groww's profile, order list and trade paths are read")
        url = BASE + path + (f"?{urllib.parse.urlencode(query)}" if query else "")
        headers = {
            "Authorization": f"Bearer {self._token}",
            "Accept": "application/json",
            "X-API-VERSION": API_VERSION,
        }
        try:
            status, body = self._transport(METHOD, url, headers, self._timeout)
        except Exception:  # noqa: BLE001 - any failure to reach Groww is the same answer
            raise GrowwUnavailable("Groww could not be reached") from None
        if status in (401, 403):
            raise TokenRejected("Groww did not accept the token: it is invalid or has ended")
        try:
            answer = json.loads(body.decode("utf-8")) if body else None
        except (UnicodeDecodeError, ValueError):
            answer = None
        if status >= 400 or not isinstance(answer, dict) or answer.get("status") != "SUCCESS":
            raise GrowwUnavailable(f"Groww answered {status}")
        payload = answer.get("payload")
        if not isinstance(payload, dict):
            raise GrowwUnavailable("Groww's answer could not be read")
        return payload

    def profile(self) -> dict:
        """His profile (``ucc`` among it): the check that the token works, before it is kept."""
        return self._get("/v1/user/detail", {})

    def _pages(self, path: str, key: str, query: dict[str, str | int], size: int) -> list[dict]:
        found: list[dict] = []
        for page in range(MAX_PAGES):
            payload = self._get(path, {**query, "page": page, "page_size": size})
            rows = payload.get(key)
            if not isinstance(rows, list):
                raise GrowwUnavailable("Groww's list could not be read")
            found.extend(r for r in rows if isinstance(r, dict))
            if len(rows) < size:
                return found
        raise GrowwUnavailable("Groww's list did not end")

    def day_orders(self) -> list[dict]:
        """Today's orders in shares and in F&O, page by page."""
        return [
            order
            for segment in SEGMENTS
            for order in self._pages(
                "/v1/order/list", "order_list", {"segment": segment}, ORDER_PAGE
            )
        ]

    def order_trades(self, order_id: str, segment: str) -> list[dict]:
        """The trades an order was filled in, page by page."""
        return self._pages(
            f"/v1/order/trades/{order_id}", "trade_list", {"segment": segment}, TRADE_PAGE
        )
