"""After the close: fetch every live broker connection, with nobody signed in (not built yet)."""

from __future__ import annotations

from dataclasses import dataclass

TRADING, CLOSED, UNKNOWN = "trading", "closed", "unknown"
RECONNECT, FAILED = "reconnect", "failed"
NO_ANSWER = "no_answer"
FETCHERS: dict = {}


class CalendarUnknown(Exception):
    """The exchange calendar has no data for the day."""


@dataclass(frozen=True)
class Outcome:
    trader_id: int
    broker: str
    word: str
    reason: str | None = None


def trading_day(day, calendars=None) -> str:
    return UNKNOWN


def label(state, reason, broker_name) -> str:
    return ""


def run(sess, request, *, today, now=None, fetchers=None, calendars=None) -> list[Outcome]:
    return []
