"""Opening Scope with a kept Fyers key: fetch the day's trades, as an upload would read them.

``on_visit`` runs beside Dhan's and Zerodha's on the signed-in home page. With no kept key it does
nothing and calls nobody. With one, it runs ``broker_connection.fetch_on_open``, which hands the
day's key and the time of the last fetch to ``_fetch`` below and moves that time on only once the
fetch returns.

Fyers gives an app the day's trades ("all the trades executed in your account today"), so each
fetch reads today's trades, writes them in the shape of the Trade Book CSV (``fyers_trades``)
together with the earlier days of his record, and sends that through the upload's own pipeline
(``broker_fetch._ingest``), where the verified Fyers reader reads it. A day fetched again
replaces that day; a day he never opened Scope on is filled from his Trade Book file, as the
connect tab says before he connects. Each fetch notes its day (``broker_connection.
note_fetch_day``), so the connect page can name a trading day between two fetches that none read.

Before calling Fyers, the files his record was read from are checked against the Trade Book's
shape (``broker_fetch._earlier_texts`` with ``fyers_trades.carries``): one in another broker's
shape would be dropped from the record written below, so the fetch stops instead.

When the day's key has ended, or Fyers rejects it, Scope's copy of the day's key is deleted and he
is sent to sign in again. His app's ID and secret stay, so signing in again is one button.
Nothing here logs or shows a key, a secret or a token.
"""

from __future__ import annotations

import hashlib
import logging
from datetime import UTC, datetime, timedelta

from fastapi import Request
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from services.production.accounts import broker_connection as bc
from services.production.accounts import fyers_client as fc
from services.production.accounts import fyers_trades as ft
from services.production.api import broker_fetch as bf
from services.production.db import models as m

logger = logging.getLogger(__name__)

BROKER = "fyers"
RECONNECT = "/connect/fyers?again=1"
FILE_NAME = "fyers-connection.csv"


def _fetcher(
    request: Request, sess: Session, trader: m.Trader, now: datetime, gap: timedelta = bf.FETCH_GAP
):
    def fetch(token: str, since: datetime | None) -> None:
        if since is not None and now - since < gap:
            raise bf._TooSoon
        app = bc.app_for(sess, trader, BROKER, request.app.state.settings.file_key)
        if app is None:
            raise fc.TokenRejected("no app is kept to read with")
        # His record's earlier files first, in the Trade Book's shape: one that can't be carried
        # would be dropped from the record written below, so the fetch stops before calling Fyers.
        earlier = bf._earlier_texts(
            request, sess, trader, carries=ft.carries, shape="Fyers' Trade Book"
        )
        transport = getattr(request.app.state, "fyers_transport", None)
        trades = fc.FyersClient(app.api_key, token, transport=transport).trades()
        bc.note_fetch_day(sess, trader, BROKER, bf._today())
        fetched = ft.to_tradebook(trades)
        from_day = min([bf._today(), *ft.fetched_days(fetched)])
        content = ft.record_text(earlier, fetched, from_day=from_day).encode()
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


def _run(request: Request, sess: Session, trader: m.Trader, gap: timedelta) -> str:
    """One fetch with the day's key, answered in ``broker_fetch``'s words: NONE, DONE, BUSY,
    AGAIN, FAILED or SOON. One run at a time (``claim_fetch``); a run that does not finish is
    kept by its kind for the accounts list."""
    if not bc.kept(sess, trader, BROKER):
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
    except fc.TokenRejected:
        sess.rollback()
        _forget_days_key(sess, trader)
        sess.commit()
        return bf.AGAIN
    except bf._RecordNotCarried:
        sess.rollback()
        logger.warning("trader %s: the Fyers fetch stopped before writing", trader.id)
        bf._failed(sess, trader, BROKER, "not_carried", now)
        return bf.FAILED
    except Exception as failed:  # noqa: BLE001 - a fetch that fails never stops the page opening
        sess.rollback()
        logger.warning(
            "trader %s: the Fyers fetch did not finish (%s)", trader.id, type(failed).__name__
        )
        bf._failed(sess, trader, BROKER, "no_answer", now)
        return bf.FAILED
    finally:
        bc.release_fetch(sess, trader, BROKER)
    sess.commit()
    if visit is not None and visit.reconnect:
        return bf.AGAIN
    return bf.DONE


def on_visit(request: Request, sess: Session, trader: m.Trader) -> str | None:
    """Fetch on opening Scope. Returns where to send him (to sign in again), or None."""
    return RECONNECT if _run(request, sess, trader, bf.FETCH_GAP) == bf.AGAIN else None


def fetch_now(request: Request, sess: Session, trader: m.Trader) -> str:
    """Sync now (the chip's Fetch now): the same fetch as opening Scope, once
    ``broker_fetch.SYNC_COOLDOWN`` has passed since the last one."""
    return _run(request, sess, trader, bf.SYNC_COOLDOWN)


def sync(
    request: Request, sess: Session, trader: m.Trader, progress: bf.Progress
) -> tuple[str, bf.Came | None]:
    """The Syncing page's run (``connect_sync``): Sync now's run, with no wait since the last
    one. It does not count what came, so step 3 reads his record for that."""
    return _run(request, sess, trader, timedelta(0)), None
