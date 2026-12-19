"""Opening Scope with a kept Upstox key: fetch the day's trades, as an upload would read them.

``on_visit`` runs beside Dhan's and Zerodha's on the signed-in home page. With no kept key it does
nothing and calls nobody. With one, it runs ``broker_connection.fetch_on_open``, which hands the
day's key and the time of the last fetch to ``_fetch`` below and moves that time on only once the
fetch returns. One fetch runs at a time for his Upstox connection (``claim_fetch``), so a visit or
a "Fetch now" while one runs does not call Upstox.

Upstox gives an app the day's trades with their times (Get Trades); its trade history over a date
range has no time of day, which the record needs (``upstox_fetched``). So each fetch reads today's
trades, writes them in the shape of Upstox's trade report together with the earlier days of his
record, and sends that through the upload's own pipeline (``broker_fetch._ingest``). A day fetched
again replaces that day; a day he never opened Scope on is filled from his downloaded report, as
the connect tab says before he connects.

When the day's key has ended, or Upstox rejects it, Scope's copy of the day's key is deleted and he
is sent to sign in again. His app's key and secret stay (the founder's ruling of 18 Dec on the
epic), so signing in again is one button.

Connecting is open only while Scope reads Upstox's trades: the fetch goes through the upload's
intake, which refuses a file map that is not verified, so while Upstox's map is unverified
(``brokers.Broker.reader``, from ``outcomes.readable_brokers``) ``open_to_traders`` is False, the
connect page says it isn't open, and no fetch calls Upstox. It opens by itself once the map is
verified. Each fetch notes its day (``broker_connection.note_fetch_day``), so the connect page can
name a trading day between two fetches that none read (``fetch_gaps``).

A fetch never shrinks his record: if a file his record was read from can't be opened, or is in
another broker's shape, nothing is fetched or written and the page opens as usual. Nothing here
logs or shows a key, a secret or a token.
"""

from __future__ import annotations

import hashlib
import logging
from datetime import UTC, datetime, timedelta

from fastapi import Request
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from services.production.accounts import broker_connection as bc
from services.production.accounts import upstox_client as uc
from services.production.accounts import upstox_fetched as uf
from services.production.accounts.file_store import CannotDecrypt, NoSuchFile
from services.production.api import broker_fetch as bf
from services.production.api import brokers
from services.production.ctr.intake import persist
from services.production.ctr.intake import pipeline as pl
from services.production.db import models as m

logger = logging.getLogger(__name__)

BROKER = "upstox"
RECONNECT = "/connect/upstox?again=1"
FILE_NAME = "upstox-connection.csv"


def open_to_traders() -> bool:
    """Whether Upstox connect is offered: only while Scope reads Upstox's trades (its file map is
    verified), since a fetch goes through the same intake as a file."""
    return brokers.BY_KEY[BROKER].reader


class _RecordNotCarried(Exception):
    """An earlier file of his record can't be opened, or is not in Upstox's trade report shape.

    A record written without it would be shorter than the one he has, so nothing is fetched or
    written and the since-point stays. The message is the reason's kind, never a file's text.
    """


def _earlier_texts(request: Request, sess: Session, trader: m.Trader) -> list[str]:
    """The files his current record was read from, oldest first; none when he has no record.

    Raises ``_RecordNotCarried`` when one can't be opened or is in another broker's shape: a fetch
    never shrinks his record.
    """
    current = persist.current_reading(sess, trader, bf.SOURCE_ACCOUNT)
    if current is None:
        return []
    raws = persist.files_read(sess, current)
    if any(raw is None for raw in raws):
        raise _RecordNotCarried("an earlier file's row is missing")
    try:
        texts = [pl.text_of(bf._store(request).get(raw.sha256)) for raw in raws]
    except (NoSuchFile, CannotDecrypt) as unopened:
        raise _RecordNotCarried(type(unopened).__name__) from None
    if not all(uf.carries(text) for text in texts):
        raise _RecordNotCarried("an earlier file is not in Upstox's trade report shape")
    return texts


def _fetcher(request: Request, sess: Session, trader: m.Trader, now: datetime, gap: timedelta):
    def fetch(token: str, since: datetime | None) -> None:
        if since is not None and now - since < gap:
            raise bf._TooSoon
        # His record first: a fetch that could not keep every earlier day stops before calling
        # Upstox.
        earlier = _earlier_texts(request, sess, trader)
        transport = getattr(request.app.state, "upstox_transport", None)
        trades = uc.UpstoxClient(token, transport=transport).trades()
        bc.note_fetch_day(sess, trader, BROKER, bf._today())
        fetched = uf.to_report(trades)
        from_day = min([bf._today(), *uf.days_in(fetched)])
        content = uf.record_text(earlier, fetched, from_day=from_day).encode()
        if len(content.splitlines()) < 2:
            return  # no trades in his record at all yet: nothing to read
        digest = hashlib.sha256(content).hexdigest()
        already = sess.scalars(
            select(m.RawFile.id).where(m.RawFile.trader_id == trader.id, m.RawFile.sha256 == digest)
        ).first()
        if already is None:
            bf._ingest(request, sess, trader, content, file_name=FILE_NAME)

    return fetch


def _forget_days_key(sess: Session, trader: m.Trader) -> None:
    sess.execute(
        delete(m.BrokerConnection).where(
            m.BrokerConnection.trader_id == trader.id, m.BrokerConnection.broker == BROKER
        )
    )


def _run(request: Request, sess: Session, trader: m.Trader, *, gap: timedelta) -> str:
    if not open_to_traders():
        return bf.NONE  # nothing it fetched could be read: Upstox is not called
    kept = sess.scalars(
        select(m.BrokerConnection.id).where(
            m.BrokerConnection.trader_id == trader.id, m.BrokerConnection.broker == BROKER
        )
    ).first()
    if kept is None:
        return bf.NONE
    now = datetime.now(UTC)
    if not bc.claim_fetch(sess, trader, BROKER, now):
        return bf.BUSY
    file_key = request.app.state.settings.file_key
    try:
        visit = bc.fetch_on_open(
            sess, trader, BROKER, file_key, _fetcher(request, sess, trader, now, gap), now=now
        )
    except bf._TooSoon:
        sess.rollback()
        return bf.SOON
    except _RecordNotCarried as kept:
        sess.rollback()
        logger.warning(
            "trader %s: the Upstox fetch stopped before writing; his record is kept as it was (%s)",
            trader.id,
            kept,
        )
        return bf.FAILED
    except uc.TokenRejected:
        sess.rollback()
        _forget_days_key(sess, trader)
        sess.commit()
        return bf.AGAIN
    except Exception as failed:  # noqa: BLE001 - a fetch that fails never stops the page opening
        sess.rollback()
        logger.warning(
            "trader %s: the Upstox fetch did not finish (%s)", trader.id, type(failed).__name__
        )
        return bf.FAILED
    finally:
        bc.release_fetch(sess, trader, BROKER)
    sess.commit()
    if visit is not None and visit.reconnect:
        return bf.AGAIN
    return bf.DONE


def on_visit(request: Request, sess: Session, trader: m.Trader) -> str | None:
    """Fetch on opening Scope. Returns where to send him (to sign in again), or None."""
    return RECONNECT if _run(request, sess, trader, gap=bf.FETCH_GAP) == bf.AGAIN else None


def fetch_now(request: Request, sess: Session, trader: m.Trader) -> str:
    """ "Fetch now": the same fetch as opening Scope, with no wait since the last one. Returns
    one of broker_fetch's NONE, DONE, BUSY, AGAIN or FAILED."""
    return _run(request, sess, trader, gap=timedelta(0))
