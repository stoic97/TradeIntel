"""When each of the day's trades happened, for its day questions.

915's day questions describe the order and timing of a day and never its result. The new
questions need a little more about each trade, and two of his own medians from his record, so
any threshold is his and never ours. ``enrich`` adds to each trade dict the Journal builds:

* ``entry`` and ``exit``: in the instrument's own zone, as the report shows them
* ``side``: "calls" or "puts" for a single-leg option; "long" or "short" for a single-leg
  future or share, by the side that opened it; None for a position of two or more legs
* ``session``, ``opens`` and ``closes``: the exchange session the trade was opened in, with
  that session's own open and close. NSE and BSE have one session, from the profile. MCX has
  two, split where the evening opens (``shared/market/series.EVENING_OPENS``, 17:00): the day
  session from the profile's open to 17:00, and the evening from 17:00 to the profile's close.
  A question about the open or the last hour counts each session from its own open and close
  and never adds trades from two sessions together.

``medians`` gives, over his whole record, ``median_gap``: minutes from a trade's close to his
next trade that day, the next one being the first opened after it closed (the rule of
``shared/conditions/b2_condition.py``).

Nothing here reads a price or a result.
"""

from __future__ import annotations

from datetime import datetime, time
from statistics import median
from typing import Any

from services.shared.market.series import EVENING_OPENS

OPTION_SIDES = {"CE": "calls", "PE": "puts"}


def side_of(trip) -> str | None:
    """Which way one leg went: a call or a put, or long or short."""
    if len(trip.lines) != 1:
        return None
    line = trip.lines[0]
    if line.segment == "OPT":
        return OPTION_SIDES.get(line.option_type or "")
    return "long" if (line.side or "").lower().startswith("b") else "short"


def instruments_of(rows) -> dict[str, tuple[str, str, str]]:
    """Each trade's instrument, by the trade id the Journal uses (a position's, or its trip's)."""
    out: dict[str, tuple[str, str, str]] = {}
    for row in rows:
        out.setdefault(
            row.position_id or row.trip_id,
            (row.exchange or "", row.symbol or "", row.segment or ""),
        )
    return out


def sessions_for(instruments: dict, profile_map, lookup) -> dict[tuple, tuple[time, time]]:
    """Each instrument's session open and close, from its profile; none where it has none."""
    out: dict[tuple, tuple[time, time]] = {}
    for inst in set(instruments.values()):
        profile = lookup(profile_map, *inst)
        if profile is not None:
            out[inst] = (profile.session_start, profile.session_end)
    return out


def session_of(
    exchange: str, entry: datetime, opens: time, closes: time
) -> tuple[tuple, time, time]:
    """The session a trade opened in, as (exchange, "day" or "evening"), with its open and close.
    MCX's evening, from 17:00, is a session of its own: its open is 17:00, not the day's."""
    if exchange == "MCX" and opens < EVENING_OPENS < closes:
        if entry.time() >= EVENING_OPENS:
            return (exchange, "evening"), EVENING_OPENS, closes
        return (exchange, "day"), opens, EVENING_OPENS
    return (exchange, "day"), opens, closes


def enrich(trades: list[dict], record: list, instruments: dict, sessions: dict) -> None:
    """Add each trade's timing, side and session, where his record holds the trade."""
    by_id = {t.trip_id: t for t in record}
    for trade in trades:
        trip = by_id.get(trade["trip_id"])
        if trip is None:
            continue
        # instruments is an untyped dict; only a key found in sessions is indexed below
        inst: Any = instruments.get(trade["trip_id"])
        trade["entry"], trade["exit"] = trip.entry_ts, trip.exit_ts
        trade["side"] = side_of(trip)
        if inst in sessions:
            trade["session"], trade["opens"], trade["closes"] = session_of(
                inst[0], trip.entry_ts, *sessions[inst]
            )


def medians(record: list) -> dict[str, float | None]:
    """His median gap to the next trade, over his whole record."""
    by_day: dict[str, list] = {}
    for trip in record:
        by_day.setdefault(trip.trading_day, []).append(trip)
    gaps: list[float] = []
    for trips in by_day.values():
        trips = sorted(trips, key=lambda t: t.entry_ts)
        for i, trip in enumerate(trips):
            nxt = next((t for t in trips[i + 1 :] if t.entry_ts > trip.exit_ts), None)
            if nxt is not None:
                gaps.append((nxt.entry_ts - trip.exit_ts).total_seconds() / 60)
    return {"median_gap": float(median(gaps)) if gaps else None}
