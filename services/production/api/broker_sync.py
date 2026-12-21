"""After the close: fetch every live broker connection, with nobody signed in, as Sync now would.

A broker whose API gives only the day's trades (Zerodha's Kite) loses every day he does not open
Scope. So after each trading day the timer (``deploy/scope-broker-sync.timer``) runs ``cli
broker-sync``, which calls ``run`` here: for each live connection of every trader, one at a time,
the run his Sync now tap starts. The job adds a caller, never a second way to fetch: each broker's
run is the one the shared routes hold, ``routes_broker_account.SYNC`` (Sync now), else the
Syncing page's ``connect_sync.FLOWS``. A broker in neither is reported as not fetched
(``no_fetcher``), never guessed at; it joins when its pull request puts it on those routes.

What a run does, in order:

- **Every weekday but a known holiday.** A weekend fetches nothing, and neither does a weekday
  NSE's calendar (``closures.calendars``; the equity and F&O session the job serves) knows was
  shut. A weekday the calendar has no data for is synced anyway, and the log says so: a calendar
  that runs out must never stop the sync (the founder's change of 20 Dec). A repo test reminds us
  from 1 November to add the next year's holidays.
- **His consent says so.** A connection is fetched only when his latest broker decision is a grant
  on the text in force and that text says Scope fetches after each trading day (``after_close``,
  consent version 4). Until version 4 is switched on, nobody's is, and the job touches nothing.
- **An ended key is never sent.** It is lapsed by #486's rule (``broker_connection.lapse``: Scope's
  copy deleted at once), as a visit would, and for a broker that gives only the day's trades the
  day is recorded as missed (``broker_connection.note_missed_day``; ``fetch_gaps`` names it), but
  only on a day the calendar knows was a trading day, so a holiday is never named as missed. A
  broker app kept with no day's key left is the same: the day is recorded as missed.
- **One fetch at a time for a trader.** Each run takes the connection with ``claim_fetch``, as
  Sync now does; a run already going (a visit, Sync now) is left to finish (``busy``). The job
  itself runs one connection after another, never two at once.
- **A failure is recorded, never looped.** The run keeps it on #486's model
  (``broker_connection.note_sync_failed``, by its kind), so his accounts list says "Sync failed"
  in its own words; the next run (late evening after the close) is the one retry. One failure
  never stops the next connection.

Each run logs one line per connection: the trader's id, the broker, the outcome and a reason
word. Never a key, a token, a secret or an account number.
"""

from __future__ import annotations

import logging
from collections import Counter
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from services.production.accounts import broker_connection as bc
from services.production.accounts import consent as cs
from services.production.api import broker_fetch as bf
from services.production.api import brokers, connect_sync
from services.production.api import routes_broker_account as rba
from services.production.db import models as m
from services.shared.market import closures

logger = logging.getLogger(__name__)

TRADING, CLOSED, UNKNOWN = "trading", "closed", "unknown"
EXCHANGE = "NSE"
"""Whose holidays the job skips: the equity and F&O session it runs after."""

# What a run did with one connection, in a word: the log's, and the tests'. The rest are
# broker_fetch's own (DONE, BUSY, FAILED, SOON, NONE).
RECONNECT, SKIPPED = "reconnect", "skipped"
# Why a connection was not fetched, in a word (the log only).
CONSENT, NO_FETCHER = "consent", "no_fetcher"

Fetcher = Callable[[Any, Session, m.Trader], str]
"""One broker's run, as Sync now starts it: (request, session, trader) -> one of broker_fetch's
words (DONE, BUSY, AGAIN, FAILED, NONE, SOON)."""


@dataclass(frozen=True)
class Outcome:
    trader_id: int
    broker: str
    word: str
    reason: str | None = None


def _quiet(part: str) -> None:
    """Nobody watches the job's run part by part."""


def _flow(flow: connect_sync.Flow) -> Fetcher:
    def fetch(request: Any, sess: Session, trader: m.Trader) -> str:
        return flow.run(request, sess, trader, _quiet)[0]

    return fetch


def fetchers() -> dict[str, Fetcher]:
    """Each broker's run, from the shared routes: Sync now's (``routes_broker_account.SYNC``),
    else the Syncing page's (``connect_sync.FLOWS``)."""
    found: dict[str, Fetcher] = {key: _flow(flow) for key, flow in connect_sync.FLOWS.items()}
    found.update({key: run for key, (run, _) in rba.SYNC.items()})
    return found


def _day_only(broker: str) -> bool:
    """A broker whose API gives the day's trades only: a day with no fetch is a day missed."""
    b = brokers.BY_KEY.get(broker)
    return b is not None and b.today_only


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


def _after_close_granted(sess: Session, trader: m.Trader, broker: str) -> bool:
    """His latest decision for this broker is a grant on the text in force, and that text says
    Scope fetches after each trading day."""
    return cs.BROKER_PULL.after_close and bc.has_grant_in_force(sess, trader, broker)


def _connections(sess: Session, login_ids: frozenset[str] | None) -> list[tuple[int, str]]:
    """Every (trader, broker) with a connection row, or a kept app for a day-only broker; in
    trader then broker order, so one trader's connections run one after another."""
    pairs: set[tuple[int, str]] = {
        (int(t), str(b))
        for t, b in sess.execute(select(m.BrokerConnection.trader_id, m.BrokerConnection.broker))
    }
    pairs |= {
        (int(t), str(b))
        for t, b in sess.execute(select(m.BrokerApp.trader_id, m.BrokerApp.broker))
        if _day_only(str(b))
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


def _ended(sess: Session, trader: m.Trader, broker: str, today: date, known: bool) -> Outcome:
    """The key ended: never sent. The day is missed only where the calendar knows it traded."""
    if _day_only(broker) and known:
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
    chosen: Mapping[str, Fetcher],
) -> Outcome:
    fetch = chosen.get(broker)
    if fetch is None:
        return Outcome(trader.id, broker, SKIPPED, NO_FETCHER)
    if not _after_close_granted(sess, trader, broker):
        return Outcome(trader.id, broker, SKIPPED, CONSENT)
    row = _row(sess, trader.id, broker)
    if row is None or bc.lapsed(row):
        return _ended(sess, trader, broker, today, known)
    if now >= row.key_expires_at:
        bc.lapse(sess, trader, broker, now)  # #486's rule for an ended key, as a visit applies it
        sess.commit()
        return _ended(sess, trader, broker, today, known)
    try:
        word = fetch(request, sess, trader)
    except Exception as failed:  # noqa: BLE001 - one connection's failure never stops the next
        sess.rollback()
        logger.warning(
            "broker-sync: trader %s %s did not finish (%s)",
            trader.id,
            broker,
            type(failed).__name__,
        )
        bc.note_sync_failed(sess, trader, broker, "no_answer", now)
        sess.commit()
        return Outcome(trader.id, broker, bf.FAILED, "no_answer")
    if word == bf.AGAIN:  # the broker refused the key: the run lapsed Scope's copy
        return _ended(sess, trader, broker, today, known)
    if word == bf.FAILED:
        sess.expire_all()
        kept = _row(sess, trader.id, broker)
        return Outcome(trader.id, broker, bf.FAILED, kept.fetch_failed if kept else None)
    return Outcome(trader.id, broker, word)


def run(
    sess: Session,
    request: Any,
    *,
    today: date,
    now: datetime | None = None,
    fetchers_by_broker: Mapping[str, Fetcher] | None = None,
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
    chosen = fetchers() if fetchers_by_broker is None else fetchers_by_broker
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
            chosen=chosen,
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
