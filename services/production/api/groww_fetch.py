"""Opening Scope with a kept Groww token: fetch the day's orders, as an upload would read them.

``on_visit`` runs beside Dhan's and Zerodha's on the signed-in home page. With no kept token it does
nothing and calls nobody. With one, it runs ``broker_connection.fetch_on_open``, which hands the
token and the time of the last fetch to ``_fetch`` below and moves that time on only once the
fetch returns. One fetch runs at a time for his Groww connection (``claim_fetch``), so a visit or
a "Fetch now" while one runs does not call Groww.

Groww gives the day's orders only (Get Order List: "the history of orders executed for the day"),
so each fetch reads today's executed orders and their trades, writes them in the shape of Groww's
order-history download (``groww_fetched``) together with the earlier days of his record, and sends
that through the upload's own pipeline (``broker_fetch._ingest``). A day fetched again replaces that
day; a day he never opened Scope on is filled from his downloaded order history, as the connect
tab says before he connects.

**A fetch never shrinks his record**, as for Dhan: the record it writes is the earlier days plus
the fetch, so it needs every file his record was read from, in Groww's shape. If one can't be
opened, or is another broker's file, the fetch stops before it calls Groww: nothing is written,
the since-point stays, the page opens as usual, and the log says why by its kind.

When the token has ended (06:00 IST each day), or Groww rejects it, Scope's copy is deleted and he
is sent to paste a new one. Nothing here logs or shows the token.
"""

from __future__ import annotations

import hashlib
import logging
from datetime import UTC, datetime, timedelta

from fastapi import Request
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from services.production.accounts import broker_connection as bc
from services.production.accounts import groww_client as gc
from services.production.accounts import groww_fetched as gf
from services.production.accounts.file_store import CannotDecrypt, NoSuchFile
from services.production.api import broker_fetch as bf
from services.production.ctr.intake import persist
from services.production.ctr.intake import pipeline as pl
from services.production.db import models as m

logger = logging.getLogger(__name__)

BROKER = "groww"
RECONNECT = "/connect/groww?again=1"
FILE_NAME = "groww-connection.csv"


def _earlier_texts(request: Request, sess: Session, trader: m.Trader) -> list[str]:
    """The files his current record was read from, oldest first; none when he has no record.

    Raises ``broker_fetch._RecordNotCarried`` when one can't be opened or is not Groww's file.
    """
    current = persist.current_reading(sess, trader, bf.SOURCE_ACCOUNT)
    if current is None:
        return []
    raws = persist.files_read(sess, current)
    if any(raw is None for raw in raws):
        raise bf._RecordNotCarried("an earlier file's row is missing")
    try:
        texts = [pl.text_of(bf._store(request).get(raw.sha256)) for raw in raws]
    except (NoSuchFile, CannotDecrypt) as unopened:
        raise bf._RecordNotCarried(type(unopened).__name__) from None
    if not all(gf.carries(text) for text in texts):
        raise bf._RecordNotCarried("an earlier file is not in Groww's order-history shape")
    return texts


def _fetcher(request: Request, sess: Session, trader: m.Trader, now: datetime, gap: timedelta):
    def fetch(token: str, since: datetime | None) -> None:
        if since is not None and now - since < gap:
            raise bf._TooSoon
        earlier = _earlier_texts(request, sess, trader)  # before Groww is called
        client = gc.GrowwClient(
            token, transport=getattr(request.app.state, "groww_transport", None)
        )
        orders = client.day_orders()
        trades = {
            str(o.get("groww_order_id")): client.order_trades(
                str(o.get("groww_order_id")), str(o.get("segment") or "CASH")
            )
            for o in orders
            if str(o.get("order_status", "")).upper() in gf.EXECUTED and o.get("groww_order_id")
        }
        fetched = gf.to_orders_file(orders, trades)
        from_day = min([gf.today(), *gf.days_in(fetched)])
        content = gf.record_text(earlier, fetched, from_day=from_day).encode()
        if len(content.splitlines()) < 2:
            return  # no orders in his record at all yet: nothing to read
        digest = hashlib.sha256(content).hexdigest()
        already = sess.scalars(
            select(m.RawFile.id).where(m.RawFile.trader_id == trader.id, m.RawFile.sha256 == digest)
        ).first()
        if already is None:
            bf._ingest(request, sess, trader, content, file_name=FILE_NAME)

    return fetch


def _forget_key(sess: Session, trader: m.Trader) -> None:
    sess.execute(
        delete(m.BrokerConnection).where(
            m.BrokerConnection.trader_id == trader.id, m.BrokerConnection.broker == BROKER
        )
    )


def _run(request: Request, sess: Session, trader: m.Trader, *, gap: timedelta) -> str:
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
    except bf._RecordNotCarried as kept:
        sess.rollback()
        logger.warning(
            "trader %s: the Groww fetch stopped before writing; his record is kept as it was (%s)",
            trader.id,
            kept,
        )
        return bf.FAILED
    except gc.TokenRejected:
        sess.rollback()
        _forget_key(sess, trader)
        sess.commit()
        return bf.AGAIN
    except Exception as failed:  # noqa: BLE001 - a fetch that fails never stops the page opening
        sess.rollback()
        logger.warning(
            "trader %s: the Groww fetch did not finish (%s)", trader.id, type(failed).__name__
        )
        return bf.FAILED
    finally:
        bc.release_fetch(sess, trader, BROKER)
    sess.commit()
    if visit is not None and visit.reconnect:
        return bf.AGAIN
    return bf.DONE


def on_visit(request: Request, sess: Session, trader: m.Trader) -> str | None:
    """Fetch on opening Scope. Returns where to send him (to paste a new token), or None."""
    return RECONNECT if _run(request, sess, trader, gap=bf.FETCH_GAP) == bf.AGAIN else None


def fetch_now(request: Request, sess: Session, trader: m.Trader) -> str:
    """ "Fetch now": the same fetch as opening Scope, with no wait since the last one. Returns
    one of broker_fetch's NONE, DONE, BUSY, AGAIN or FAILED."""
    return _run(request, sess, trader, gap=timedelta(0))
