"""The trading days a daily-sign-in connection could not have fetched, named on its connect page.

Kite, like Upstox's day API, gives an app only the trades of the day it reads them. A trading day
between two fetches that no fetch read is a day his record can be missing, and nothing else would
tell him. ``missed`` finds those days; ``sentence`` says them in one line.

What counts, so the line is never wrong in the other direction:
- only days strictly between his first and his latest fetch (``broker_connection.fetched_days``);
- only days NSE's calendar says were open (``closures.calendars``); a day it can't speak for is
  never assumed open, so it is not named;
- not a day his record already has trades on, so a tradebook he uploads for those days clears it.

The after-close sync also records a trading day it found his day's key ended on
(``broker_connection.missed_days``); such a day is named too, by the same three rules but the
first, even after his latest fetch, until a fetch or his tradebook fills it.
"""

from __future__ import annotations

from datetime import date, timedelta

from sqlalchemy.orm import Session

from services.production.accounts import broker_connection as bc
from services.production.api import formatting
from services.production.charges import record
from services.production.db import models as m
from services.production.mirror import loader
from services.shared.market import closures

SHOWN = 4
"""At most this many days are named; the rest are counted."""


def _open(day: date) -> bool:
    calendar = closures.calendars().get(closures.FALLBACK)
    return calendar is not None and calendar.is_open(day) is True


def missed(sess: Session, trader: m.Trader, broker: str) -> list[date]:
    """Trading days between his first and latest fetch with no fetch and no trade in his record."""
    fetched = bc.fetched_days(sess, trader, broker)
    recorded = bc.missed_days(sess, trader, broker)
    if len(fetched) < 2 and not recorded:
        return []
    imp = loader.current_import(sess, trader)
    in_record = record.trading_days(sess, imp) if imp is not None else set()
    seen = set(fetched)
    candidates = set(recorded)
    if len(fetched) >= 2:
        day = fetched[0] + timedelta(days=1)
        while day < fetched[-1]:
            candidates.add(day)
            day += timedelta(days=1)
    return sorted(
        d for d in candidates if d not in seen and d.isoformat() not in in_record and _open(d)
    )


def sentence(template: str, days: list[date]) -> str:
    """The one line, or empty when no day is missing."""
    if not days:
        return ""
    names = [formatting.day(d.isoformat()) for d in days]
    if len(names) > SHOWN:
        rest = len(names) - (SHOWN - 1)
        listed = f"{', '.join(names[: SHOWN - 1])} and {rest} more trading days"
    elif len(names) > 1:
        listed = f"{', '.join(names[:-1])} and {names[-1]}"
    else:
        listed = names[0]
    return template.format(days=listed, them="that day" if len(days) == 1 else "those days")


def before_first_fetch(
    sess: Session, trader: m.Trader, broker: str
) -> tuple[date, date, list[date]]:
    """The trading days between his uploaded tradebook's last day and his first fetch.

    Answers (the tradebook's last day, the first fetch's day, the trading days between with
    nothing in his record), or empty days when there is no fetch, no day in his record before the
    first fetch, or no open trading day between. Same rules as ``missed``: only days NSE's
    calendar says were open, and never a day his record has trades on."""
    fetched = bc.fetched_days(sess, trader, broker)
    imp = loader.current_import(sess, trader)
    if not fetched or imp is None:
        return (date.min, date.min, [])
    first = fetched[0]
    in_record = record.trading_days(sess, imp)
    earlier = [d for d in in_record if d < first.isoformat()]
    if not earlier:
        return (date.min, first, [])
    last = date.fromisoformat(max(earlier))
    gap = []
    day = last + timedelta(days=1)
    while day < first:
        if day.isoformat() not in in_record and _open(day):
            gap.append(day)
        day += timedelta(days=1)
    return (last, first, gap)
