"""After the close: fetch every live broker connection, with nobody signed in, as a visit would.

A broker whose API gives only the day's trades (Zerodha's Kite) loses every day he does not open
Scope. So after each trading day the timer (``deploy/scope-broker-sync.timer``) runs ``cli
broker-sync``, which calls ``run`` here: for each live connection of every trader, one at a time,
the same fetch as opening Scope, through that broker's own fetcher (``FETCHERS``).

What a run does, in order:

- **Every weekday but a known holiday.** A weekend fetches nothing, and neither does a weekday
  NSE's calendar (``closures.calendars``; the equity and F&O session the job serves) knows was
  shut. A weekday the calendar has no data for is synced anyway, and the log says so: a calendar
  that runs out must never stop the sync (the founder's change of 20 Dec). A repo test reminds us
  from 1 November to add the next year's holidays.
- **His consent says so.** A connection is fetched only when his latest broker decision is a grant
  on the text in force and that text says Scope fetches after each trading day (``after_close``).
  A grant on an older text is asked again on his next visit, as every new version is.
- **An ended key is never sent.** The connection is marked to reconnect (``RECONNECT``) and, for a
  broker that gives only the day's trades, the day is recorded as missed
  (``broker_connection.note_missed_day``; ``fetch_gaps`` names it), but only on a day the
  calendar knows was a trading day, so a holiday is never named as missed. A broker app kept with no
  day's key left (a visit deleted the ended one) is the same: the day is recorded as missed.
- **One fetch at a time for a trader.** Each fetcher takes the run with ``claim_fetch``, as a visit
  does; a run already going (a visit, "Fetch now") is left to finish (``busy``). The job itself
  runs one connection after another, never two at once.
- **A failure is recorded, never looped.** The connection carries ``FAILED`` and a short reason;
  the next run (late evening after the close) is the one retry. One failure never stops the next
  connection.

Each run logs one line per connection: the trader's id, the broker, the outcome and the reason
word. Never a key, a token, a secret or an account number. A visit and "Fetch now" are as they
were: this module adds a caller, not a second way to fetch.

``label`` gives the words a page shows for a connection's state ("Needs reconnect", "Sync failed:
{reason}"). They are new words, D9-signed on this ticket.
"""

from __future__ import annotations

import logging
from collections import Counter
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from services.production.accounts import broker_connection as bc
from services.production.accounts import consent as cs
from services.production.api import broker_fetch as bf
from services.production.api import zerodha_fetch as zf
from services.production.db import models as m
from services.shared.market import closures

logger = logging.getLogger(__name__)

TRADING, CLOSED, UNKNOWN = "trading", "closed", "unknown"
EXCHANGE = "NSE"
"""Whose holidays the job skips: the equity and F&O session it runs after."""

# A connection's state as the sync leaves it (broker_connection.sync_state). None is the usual
# state: the last fetch worked, and last_fetched_at says when.
RECONNECT, FAILED = "reconnect", "failed"
# Why a fetch failed, in a word (broker_connection.sync_reason).
NO_ANSWER, RECORD = "no_answer", "record"
# Why a connection was not fetched, in a word (the log only).
CONSENT, NO_FETCHER = "consent", "no_fetcher"

# What a run did with one connection, in a word: the log's, and the tests'.
DONE, BUSY, SKIPPED = "done", "busy", "skipped"

NEEDS_RECONNECT = "Needs reconnect"
SYNC_FAILED = "Sync failed: {reason}"
REASONS = {
    NO_ANSWER: "{broker} didn't answer",
    RECORD: "a file in your record is in another broker's shape",
}

Fetcher = Callable[[Any, Session, m.Trader], tuple[str, str | None]]
"""One broker's fetch, as a visit runs it: (request, session, trader) -> (word, reason). The word
is one of broker_fetch's (DONE, BUSY, AGAIN, FAILED, NONE, SOON); the reason, for FAILED only."""


@dataclass(frozen=True)
class Outcome:
    trader_id: int
    broker: str
    word: str
    reason: str | None = None


def _dhan(request: Any, sess: Session, trader: m.Trader) -> tuple[str, str | None]:
    told: dict = {}
    word = bf._run(request, sess, trader, gap=timedelta(0), told=told)
    return word, told.get("failed")


def _zerodha(request: Any, sess: Session, trader: m.Trader) -> tuple[str, str | None]:
    told: dict = {}
    word = zf.run(request, sess, trader, gap=timedelta(0), told=told)
    return word, told.get("failed")


FETCHERS: dict[str, Fetcher] = {"dhan": _dhan, "zerodha": _zerodha}
"""Each connected broker's fetch. A broker with a connect page and no fetcher here is reported as
not fetched (``no_fetcher``), never guessed at."""

DAY_ONLY = frozenset({"zerodha"})
"""Brokers whose API gives the day's trades only: a day with no fetch is a day missed. Dhan reads
from the last fetch on, so an ended Dhan key loses no day."""


def trading_day(day: date, calendars: Mapping[str, closures.Calendar] | None = None) -> str:
    """CLOSED on a weekend, or on a weekday NSE's calendar knows was (or will be) shut; TRADING
    on a weekday it knows was open; UNKNOWN on a weekday it has no data for, which is synced."""
    if day.weekday() >= 5:
        return CLOSED
    known = closures.calendars() if calendars is None else calendars
    calendar = known.get(EXCHANGE)
    said = calendar.is_open(day) if calendar is not None else None
    if said is None:
        return UNKNOWN
    return TRADING if said else CLOSED


def label(state: str | None, reason: str | None, broker_name: str) -> str:
    """The words for a connection's sync state; empty for the usual state."""
    if state == RECONNECT:
        return NEEDS_RECONNECT
    if state == FAILED:
        why = REASONS.get(reason or "", REASONS[NO_ANSWER]).format(broker=broker_name)
        return SYNC_FAILED.format(reason=why)
    return ""


def _after_close_granted(sess: Session, trader: m.Trader) -> bool:
    """His latest broker decision is a grant on the text in force, and that text says Scope
    fetches after each trading day."""
    return cs.BROKER_PULL.after_close and bc.has_grant_in_force(sess, trader)


def _connections(sess: Session, login_ids: frozenset[str] | None) -> list[tuple[int, str]]:
    """Every (trader, broker) with a kept day's key, or a kept app for a day-only broker; in
    trader then broker order, so one trader's connections run one after another."""
    pairs: set[tuple[int, str]] = {
        (int(t), str(b))
        for t, b in sess.execute(select(m.BrokerConnection.trader_id, m.BrokerConnection.broker))
    }
    pairs |= {
        (t, b)
        for t, b in sess.execute(select(m.BrokerApp.trader_id, m.BrokerApp.broker))
        if b in DAY_ONLY
    }
    out = sorted(pairs)
    if login_ids is None:
        return out
    wanted = set(sess.scalars(select(m.Trader.id).where(m.Trader.login_id.in_(login_ids))))
    return [(t, b) for t, b in out if t in wanted]


def _row(sess: Session, trader_id: int, broker: str) -> m.BrokerConnection | None:
    return sess.scalars(
        select(m.BrokerConnection).where(
            m.BrokerConnection.trader_id == trader_id, m.BrokerConnection.broker == broker
        )
    ).first()


def _mark(sess: Session, trader_id: int, broker: str, state: str, reason: str | None) -> None:
    row = _row(sess, trader_id, broker)
    if row is not None:
        row.sync_state, row.sync_reason = state, reason
    sess.commit()


def _ended(sess: Session, trader: m.Trader, broker: str, today: date, known: bool) -> Outcome:
    """Mark it to reconnect; record the day as missed only when the calendar knows it traded."""
    _mark(sess, trader.id, broker, RECONNECT, None)
    if broker in DAY_ONLY and known:
        bc.note_missed_day(sess, trader, broker, today)
        sess.commit()
    return Outcome(trader.id, broker, RECONNECT)


def _one(
    sess: Session,
    request: Any,
    trader: m.Trader,
    broker: str,
    *,
    today: date,
    known: bool,
    now: datetime,
    fetchers: Mapping[str, Fetcher],
) -> Outcome:
    fetch = fetchers.get(broker)
    if fetch is None:
        return Outcome(trader.id, broker, SKIPPED, NO_FETCHER)
    row = _row(sess, trader.id, broker)
    if row is None or now >= row.key_expires_at:
        return _ended(sess, trader, broker, today, known)
    if not _after_close_granted(sess, trader):
        return Outcome(trader.id, broker, SKIPPED, CONSENT)
    try:
        word, reason = fetch(request, sess, trader)
    except Exception as failed:  # noqa: BLE001 - one connection's failure never stops the next
        sess.rollback()
        logger.warning(
            "broker-sync: trader %s %s did not finish (%s)",
            trader.id,
            broker,
            type(failed).__name__,
        )
        word, reason = bf.FAILED, NO_ANSWER
    if word == bf.AGAIN:  # the broker refused the key: the fetcher deleted Scope's copy
        return _ended(sess, trader, broker, today, known)
    if word == bf.FAILED:
        reason = reason if reason in REASONS else NO_ANSWER
        _mark(sess, trader.id, broker, FAILED, reason)
        return Outcome(trader.id, broker, FAILED, reason)
    if word == bf.BUSY:
        return Outcome(trader.id, broker, BUSY)
    return Outcome(trader.id, broker, DONE)


def run(
    sess: Session,
    request: Any,
    *,
    today: date,
    now: datetime | None = None,
    fetchers: Mapping[str, Fetcher] | None = None,
    calendars: Mapping[str, closures.Calendar] | None = None,
    login_ids: frozenset[str] | None = None,
) -> list[Outcome]:
    """One run of the after-close sync for ``today`` (India's date). ``request`` is anything with
    the app's ``state`` (settings, code_version, the broker transports), as a visit has.

    Returns one outcome per connection; none on a weekend or a known holiday. A weekday the
    calendar has no data for is synced, and no day is recorded as missed on it."""
    day = trading_day(today, calendars)
    if day == UNKNOWN:
        logger.warning(
            "broker-sync: calendar has no data for %s; syncing anyway", today.isoformat()
        )
    if day == CLOSED:
        logger.info("broker-sync: %s is not a trading day; nothing fetched", today.isoformat())
        return []
    now = now or datetime.now(UTC)
    chosen = FETCHERS if fetchers is None else fetchers
    outcomes = []
    for trader_id, broker in _connections(sess, login_ids):
        trader = sess.get(m.Trader, trader_id)
        if trader is None:
            continue
        outcome = _one(
            sess,
            request,
            trader,
            broker,
            today=today,
            known=day == TRADING,
            now=now,
            fetchers=chosen,
        )
        logger.info(
            "broker-sync: trader %s %s %s%s",
            trader_id,
            broker,
            outcome.word,
            f" ({outcome.reason})" if outcome.reason else "",
        )
        outcomes.append(outcome)
    counts = Counter(o.word for o in outcomes)
    logger.info(
        "broker-sync: %s: %s connections; %s",
        today.isoformat(),
        len(outcomes),
        ", ".join(f"{n} {w}" for w, n in sorted(counts.items())) or "none",
    )
    return outcomes
