"""The broker connection's two actions: agree to it, and stop it (TICKET-896).

Both write the ledger the way every consent does: a new ``broker_pull`` row, never an
edit. Disconnecting is one call: the stored key goes and nothing more is fetched, and
every import, journal and report he already has stays, because they are ordinary records.
The fetching itself is the connector's ticket and is not here.

The key itself: ``store_key`` writes it only as Fernet ciphertext under the file
key (``SCOPE_FILE_KEY``, the one the file store and the market token use), and
``key_for_fetch`` is the one place it is opened. Nothing here logs, and no error raised here
carries the key.
"""

from __future__ import annotations

from datetime import UTC, datetime

from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from services.production.accounts import consent as cs
from services.production.db import models as m
from services.shared.schemas import scope_v1 as s


def grant(sess: Session, trader: m.Trader) -> m.ConsentEvent:
    """Record that he agreed to the recurring pull, with the words he was shown.

    A real account is refused while the text is an unreviewed draft: the wording is a
    promise, and nobody has yet checked we can keep it.
    """
    text = cs.require_reviewed(cs.BROKER_PULL, development_data=trader.development_data)
    event = m.ConsentEvent(
        trader_id=trader.id, purpose=s.ConsentPurpose.BROKER_PULL, scope="v1",
        terms_version=text.version, granted=True, at=datetime.now(UTC), method="web",
        wording_shown=cs.broker_pull_wording(text),
    )
    sess.add(event)
    sess.flush()
    return event


def _row(sess: Session, trader: m.Trader, broker: str) -> m.BrokerConnection | None:
    return sess.scalars(select(m.BrokerConnection)
                        .where(m.BrokerConnection.trader_id == trader.id,
                               m.BrokerConnection.broker == broker)).first()


def store_key(sess: Session, trader: m.Trader, broker: str, key: str, file_key: str) -> None:
    """Encrypt his broker key under the file key and keep it in his one row for that broker.

    A bad file key raises Fernet's own ValueError, which names the file key's shape and never
    the broker key. Caller commits.
    """
    if not key:
        raise ValueError("there is no broker key to store")
    ciphertext = Fernet(file_key.encode()).encrypt(key.encode()).decode()
    now = datetime.now(UTC)
    row = _row(sess, trader, broker)
    if row is None:
        sess.add(m.BrokerConnection(trader_id=trader.id, broker=broker,
                                    token_ciphertext=ciphertext, connected_at=now))
    else:
        row.token_ciphertext, row.connected_at = ciphertext, now
    sess.flush()


def key_for_fetch(sess: Session, trader: m.Trader, broker: str, file_key: str) -> str | None:
    """His broker key, for the fetch only: None when there is none or the file key can't open it.

    A value that is not Fernet ciphertext under this key (a wrong key, or anything written
    before the key was encrypted) is refused, never handed out as it is.
    """
    row = _row(sess, trader, broker)
    if row is None:
        return None
    try:
        return Fernet(file_key.encode()).decrypt(row.token_ciphertext.encode()).decode()
    except (InvalidToken, ValueError):
        return None


def is_connected(sess: Session, trader: m.Trader) -> bool:
    return sess.scalars(select(m.BrokerConnection.id)
                        .where(m.BrokerConnection.trader_id == trader.id).limit(1)).first() is not None


def disconnect(sess: Session, trader: m.Trader) -> m.ConsentEvent:
    """One action: delete the stored key, then write the withdrawal. Caller commits."""
    sess.execute(delete(m.BrokerConnection).where(m.BrokerConnection.trader_id == trader.id))
    event = m.ConsentEvent(
        trader_id=trader.id, purpose=s.ConsentPurpose.BROKER_PULL, scope="v1",
        terms_version=cs.BROKER_PULL.version, granted=False, at=datetime.now(UTC),
        method="web", wording_shown=f"[withdrawn] {cs.BROKER_PULL.purpose.title}",
    )
    sess.add(event)
    sess.flush()
    return event