"""Dhan's API, read-only: his profile and his trades, and nothing else.

Consent version 3 promises that Scope's connection to a broker only ever asks for his trades.
For Dhan that promise is this module: every request is a GET, to one of three read paths
(``_READ_PATHS``), checked before anything is sent. There is no way to send another method or to
reach an order path. Dhan would refuse an order from an address he has not registered anyway
("Order Placement, Modification and Cancellation APIs requires Static IP whitelisting"), but the
promise does not lean on that.

The token is his Dhan access token. It is sent in Dhan's ``access-token`` header and nowhere else.
It is never logged, never in a URL, never in an exception's text, and never in the client's repr.
Every failure becomes one of two answers: ``TokenRejected`` (Dhan's DH-901, or HTTP 401: the
token is invalid or has expired, so he connects again) or ``DhanUnavailable`` (anything else).
One kind of ``DhanUnavailable`` is told apart: ``OutOfTime``, when Dhan was still answering but
the time the caller gave the whole history ran out, which is not Dhan failing to answer.

Shapes from Dhan's own documentation (https://docs.dhanhq.co/docs-export.md, read 18 Dec 2026):
Trade History is ``GET /v2/trades/{from-date}/{to-date}/{page}``, dates YYYY-MM-DD, pages from 0;
User Profile is ``GET /v2/profile``, "can be used to check validity of access token".
"""

from __future__ import annotations

import base64
import binascii
import json
import re
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime

BASE = "https://api.dhan.co"
METHOD = "GET"
TIMEOUT_SECONDS = 15.0
MAX_PAGES = 1000
"""A guard on a page loop that never ends. Dhan sends 20 fills a page, so a thousand pages are
far more than a year of an active account (48 pages on the UAT that found the first sync's
limit), and more than the first sync's own time limit lets it ask for."""

_READ_PATHS = (
    re.compile(r"/v2/profile"),
    re.compile(r"/v2/trades"),
    re.compile(r"/v2/trades/\d{4}-\d{2}-\d{2}/\d{4}-\d{2}-\d{2}/\d{1,4}"),
)

Transport = Callable[[str, str, dict[str, str], float], tuple[int, bytes]]
"""(method, url, headers, timeout) -> (status, body). Tests pass a fake; Scope uses urllib."""


class DhanError(Exception):
    """Something about talking to Dhan. The message never carries the token."""


class NotAllowed(DhanError):
    """A path outside the read paths: refused before anything is sent."""


class TokenRejected(DhanError):
    """Dhan says the token is invalid or has expired (DH-901, or 401)."""


class DhanUnavailable(DhanError):
    """Dhan could not be reached or did not answer with his data."""


class OutOfTime(DhanUnavailable):
    """Dhan was answering, but the time given to the whole history ran out before its last page."""


@dataclass(frozen=True)
class TokenFacts:
    """What a Dhan access token says about itself: whose it is and when it ends.

    Dhan's access token is a JWT. Its payload is read, not verified: Scope does not hold Dhan's
    signing key, and Dhan itself checks the token on every request. These two facts are used only
    to match the Client ID he typed and to know when to stop using the token.
    """

    client_id: str | None = None
    expires_at: datetime | None = None


def token_facts(token: str) -> TokenFacts:
    parts = token.split(".")
    if len(parts) != 3:
        return TokenFacts()
    body = parts[1] + "=" * (-len(parts[1]) % 4)
    try:
        payload = json.loads(base64.urlsafe_b64decode(body.encode()))
    except (binascii.Error, ValueError, UnicodeDecodeError):
        return TokenFacts()
    if not isinstance(payload, dict):
        return TokenFacts()
    client_id = payload.get("dhanClientId")
    exp = payload.get("exp")
    expires_at = (
        datetime.fromtimestamp(exp, tz=UTC)
        if isinstance(exp, int | float) and not isinstance(exp, bool)
        else None
    )
    return TokenFacts(client_id=str(client_id) if client_id else None, expires_at=expires_at)


def urllib_transport(method: str, url: str, headers: dict[str, str], timeout: float):
    """The standard library's HTTP, so no client library is added for three GETs."""
    request = urllib.request.Request(url, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as answered:
        return answered.code, answered.read()


class DhanClient:
    """One trader's read-only connection to Dhan, for one fetch."""

    def __init__(
        self, token: str, transport: Transport | None = None, timeout: float = TIMEOUT_SECONDS
    ) -> None:
        self._token = token
        self._transport = transport or urllib_transport
        self._timeout = timeout

    def __repr__(self) -> str:
        return "DhanClient(token=<kept>)"

    __str__ = __repr__

    def _get(self, path: str, timeout: float | None = None) -> object:
        if not any(p.fullmatch(path) for p in _READ_PATHS):
            raise NotAllowed("only Dhan's profile and trade paths are read")
        headers = {"access-token": self._token, "Accept": "application/json"}
        wait = self._timeout if timeout is None else timeout
        try:
            status, body = self._transport(METHOD, BASE + path, headers, wait)
        except Exception:  # noqa: BLE001 - any failure to reach Dhan is the same answer
            raise DhanUnavailable("Dhan could not be reached") from None
        try:
            answer = json.loads(body.decode("utf-8")) if body else None
        except (UnicodeDecodeError, ValueError):
            answer = None
        code = answer.get("errorCode") if isinstance(answer, dict) else None
        if status == 401 or code == "DH-901":
            raise TokenRejected("Dhan did not accept the token: it is invalid or has expired")
        if status >= 400 or code is not None:
            raise DhanUnavailable(f"Dhan answered {status}{f' ({code})' if code else ''}")
        if answer is None:
            raise DhanUnavailable("Dhan's answer could not be read")
        return answer

    def profile(self) -> dict:
        """His profile: the check that the token works, before it is kept."""
        answer = self._get("/v2/profile")
        if not isinstance(answer, dict):
            raise DhanUnavailable("Dhan's profile answer could not be read")
        return answer

    def trades(
        self,
        start: date,
        end: date,
        budget: float | None = None,
        on_page: Callable[[int], None] | None = None,
    ) -> list[dict]:
        """Every trade from ``start`` to ``end``, both days included, page by page.

        ``budget`` is the most, in seconds, the whole history may take across its pages: each
        page waits no longer than what is left of it, and none is asked for once it is spent
        (``OutOfTime``; a page cut short by it is out of time too, not Dhan failing to answer).
        ``on_page`` is told, after each page, how many trades have come so far.
        """
        deadline = None if budget is None else time.monotonic() + budget
        found: list[dict] = []
        for page in range(MAX_PAGES):
            wait = self._timeout
            if deadline is not None:
                left = deadline - time.monotonic()
                if left <= 0:
                    raise OutOfTime("Dhan's trade history took longer than this fetch allows")
                wait = min(wait, left)
            try:
                answer = self._get(
                    f"/v2/trades/{start.isoformat()}/{end.isoformat()}/{page}", timeout=wait
                )
            except DhanUnavailable:
                if wait < self._timeout and deadline is not None and time.monotonic() >= deadline:
                    raise OutOfTime(
                        "Dhan's trade history took longer than this fetch allows"
                    ) from None
                raise
            if not isinstance(answer, list):
                raise DhanUnavailable("Dhan's trade history answer could not be read")
            if not answer:
                return found
            found.extend(t for t in answer if isinstance(t, dict))
            if on_page is not None:
                on_page(len(found))
        raise DhanUnavailable("Dhan's trade history did not end")
