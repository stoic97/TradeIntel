"""Dhan's API, read-only: a skeleton until the build lands."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime


class DhanError(Exception):
    pass


class NotAllowed(DhanError):
    pass


class TokenRejected(DhanError):
    pass


class DhanUnavailable(DhanError):
    pass


@dataclass(frozen=True)
class TokenFacts:
    client_id: str | None = None
    expires_at: datetime | None = None


def token_facts(token: str) -> TokenFacts:
    return TokenFacts()


class DhanClient:
    def __init__(self, token: str, transport=None, timeout: float = 15.0) -> None:
        self._token = token

    def _get(self, path: str):
        return None

    def profile(self) -> dict:
        return {}

    def trades(self, start: date, end: date) -> list[dict]:
        return []
