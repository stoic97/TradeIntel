"""The weekdays an exchange was shut, read from its own daily bars (TICKET-895), and the days
it has announced ahead.

``exchange_closures.yaml`` is written by ``scripts/build_exchange_closures.py`` through the
Fyers connection. Dates only. Its ``announced`` block is kept by hand from the exchanges'
holiday circulars, each named there; ``calendars()`` reads both, for the challenge.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from functools import cache
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml

from services.shared.market import series as ms

CLOSURES = Path(__file__).with_name("exchange_closures.yaml")
IST = ZoneInfo("Asia/Kolkata")


@dataclass(frozen=True)
class Closures:
    closed: frozenset[date]
    through: date

    def trading_day_on_or_before(self, day: date) -> date:
        """``day`` if the exchange traded then, else the trading day before it.

        A day after ``through`` is not known here and comes back unmoved.
        """
        if day > self.through:
            return day
        while day.weekday() >= 5 or day in self.closed:
            day -= timedelta(days=1)
        return day


@cache
def load(path: Path = CLOSURES) -> dict[str, Closures]:
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    through = (
        raw["through"] if isinstance(raw["through"], date) else date.fromisoformat(raw["through"])
    )
    return {
        exchange: Closures(frozenset(entry["closed"]), through)
        for exchange, entry in raw["exchanges"].items()
    }


# ---------- the calendar a challenge counts: past days from the bars, days ahead announced ---

MCX_SESSIONS = Path(__file__).with_name("mcx_sessions.yaml")
WHOLE_DAY = "day"
SESSIONS = {"NSE": (WHOLE_DAY,), "BSE": (WHOLE_DAY,), "MCX": ("morning", "evening")}
"""Each exchange's sessions. MCX shuts one of its two on a partial holiday; NSE and BSE have one."""
EVENING_FROM = time(17, 0)
"""MCX's evening session opens at 17:00 India time."""
FALLBACK = "NSE"
"""Whose days, when nothing in his file says."""
_MCX_KINDS = {
    "closed": ("morning", "evening"),
    "evening_only": ("morning",),
    "morning_only": ("evening",),
}


@dataclass(frozen=True)
class Calendar:
    """Which of an exchange's sessions were, or will be, shut, as far as anyone has said.

    It speaks for ``first`` to ``through``. Up to the bars' last day it is what the exchange did;
    after that, what the exchange announced in the circulars named in ``sources``.
    """

    exchange: str
    first: date
    through: date
    shut: dict[date, frozenset[str]]
    weekend_open: frozenset[date]
    sources: tuple[str, ...]

    def is_open(self, day: date, sessions: Iterable[str] | None = None) -> bool | None:
        """Whether any of these sessions (default: all of the exchange's) is open that day, or
        ``None`` for a day this calendar cannot speak for: such a day is never assumed open."""
        if not self.first <= day <= self.through:
            return None
        if day.weekday() >= 5:
            return day in self.weekend_open  # a muhurat or budget session is an open session
        own = set(SESSIONS[self.exchange])
        his = (set(sessions) & own) if sessions else own
        return bool((his or own) - self.shut.get(day, frozenset()))


def _iso(value: object) -> date:
    return value if isinstance(value, date) else date.fromisoformat(str(value))


def _mcx_record(path: Path) -> tuple[date, dict[date, frozenset[str]], set[date]]:
    """MCX's days so far, from mcx_sessions.yaml: MCX has no bars in the file above, and that
    list is checked against the crude series day by day.

    The calendar starts on the file's own ``calendar_from`` (25 Dec 2025), not on its first line:
    the 2021-2023 lines serve the in-sample session check only, and a day before the
    start is one this calendar cannot speak for, never one it takes for a normal session.
    """
    first = ms.calendar_start(path)
    entries = yaml.safe_load(Path(path).read_text(encoding="utf-8"))["sessions"]
    shut, weekend = {}, set()
    for e in entries:
        day = _iso(e["day"])
        if day < first:
            continue
        if e["kind"] == "special":
            weekend.add(day)
        elif e["kind"] in _MCX_KINDS:
            shut[day] = frozenset(_MCX_KINDS[e["kind"]])
    return first, shut, weekend


@cache
def calendars(path: Path = CLOSURES, mcx: Path = MCX_SESSIONS) -> dict[str, Calendar]:
    """Each announced exchange's calendar: its days so far, then the days it announced ahead."""
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    bars_through = _iso(raw["through"])
    out = {}
    for exchange, ahead in (raw.get("announced") or {}).items():
        if exchange == "MCX":
            first, shut, weekend = _mcx_record(mcx)
            seen = first - timedelta(days=1)
        else:
            bars = raw["exchanges"][exchange]
            first, seen = _iso(raw["from"]), bars_through
            shut = {_iso(d): frozenset(SESSIONS[exchange]) for d in bars["closed"]}
            weekend = {_iso(d) for d in bars.get("weekend_sessions") or []}
        for e in ahead.get("shut") or []:
            day = _iso(e["day"])
            if day <= seen:
                continue  # a day the bars have seen is read from the bars
            which = (
                frozenset(SESSIONS[exchange]) if e["shut"] == WHOLE_DAY else frozenset({e["shut"]})
            )
            shut[day] = shut.get(day, frozenset()) | which
        sources = tuple(f"{s['circular']}, {_iso(s['date']).isoformat()}" for s in ahead["sources"])
        out[exchange] = Calendar(
            exchange, first, max(_iso(ahead["through"]), seen), shut, frozenset(weekend), sources
        )
    return out


def session_of(exchange: str, entry: datetime) -> str:
    """The session a trade was opened in."""
    if exchange != "MCX":
        return WHOLE_DAY
    return "evening" if entry.astimezone(IST).time() >= EVENING_FROM else "morning"


def main_exchange(trades: Iterable[tuple[str, datetime | None]]) -> tuple[str, frozenset[str]]:
    """The exchange most of his trades are on, and the sessions he trades in there.

    ``trades`` is (exchange, entry time) per trade. Only an exchange with a calendar counts; a tie
    goes to the name first in the alphabet, and a file with none of them reads NSE's days.
    """
    counts = Counter(x for x, _at in trades if x in SESSIONS)
    if not counts:
        return FALLBACK, frozenset(SESSIONS[FALLBACK])
    exchange = min(counts, key=lambda x: (-counts[x], x))
    sessions = frozenset(session_of(x, at) for x, at in trades if x == exchange and at is not None)
    return exchange, sessions or frozenset(SESSIONS[exchange])
