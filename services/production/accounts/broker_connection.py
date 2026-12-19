"""The broker connection: agree to it, keep his key between visits, fetch on open, and stop it.

TICKET-896 made the two consent actions. Both write the ledger the way every consent does: a
new ``broker_pull`` row, never an edit. Disconnecting is one call: the stored key goes and
nothing more is fetched, and every import, journal and report he already has stays, because
they are ordinary records.

The key itself is encrypted: ``store_key`` writes it only as Fernet ciphertext under the file
key (``SCOPE_FILE_KEY``, the one the file store and the market token use), and ``_open`` is the
one place it is opened. Nothing here logs, and no error raised here carries the key.

Kept between visits (the founder's ruling B on keeping the key): the key stays, with the
broker's own expiry, until whichever comes first: he disconnects, he deletes his account, or the
broker's key expires. ``fetch_on_open`` is what opening Scope calls: on an expired key it deletes
Scope's copy and answers that he must connect again; otherwise it hands the key and the time of
the last fetch to the fetch it is given. The fetch itself (the Dhan client, the connect and
reconnect pages) is the connector's ticket and is not here.
"""

# Encryption: TICKET-1061. Kept between visits: TICKET-1186, the build of TICKET-1062's ruling B.
# The connector that calls fetch_on_open: TICKET-1190.

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import cast

from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import CursorResult, delete, or_, select, update
from sqlalchemy.orm import Session

from services.production.accounts import consent as cs
from services.production.db import models as m
from services.shared.schemas import scope_v1 as s


class NoConsentInForce(Exception):
    """He has not agreed to the broker text in force, so no key is kept for him."""


@dataclass(frozen=True)
class Visit:
    """What opening Scope found for one broker.

    ``reconnect`` is True when the broker's key had expired (or can no longer be opened): Scope's
    copy is already deleted and he is asked to connect again. Otherwise ``key`` is his key, for
    this fetch only, and ``since`` is when the last fetch began (None before the first). The key
    is never in the repr.
    """

    key: str | None = field(default=None, repr=False)
    since: datetime | None = None
    reconnect: bool = False


def grant(sess: Session, trader: m.Trader) -> m.ConsentEvent:
    """Record that he agreed to the recurring pull, with the words he was shown.

    A real account is refused while the text is an unreviewed draft: the wording is a
    promise, and nobody has yet checked we can keep it.
    """
    text = cs.require_reviewed(cs.BROKER_PULL, development_data=trader.development_data)
    event = m.ConsentEvent(
        trader_id=trader.id,
        purpose=s.ConsentPurpose.BROKER_PULL,
        scope="v1",
        terms_version=text.version,
        granted=True,
        at=datetime.now(UTC),
        method="web",
        wording_shown=cs.broker_pull_wording(text),
    )
    sess.add(event)
    sess.flush()
    return event


def _row(sess: Session, trader: m.Trader, broker: str) -> m.BrokerConnection | None:
    return sess.scalars(
        select(m.BrokerConnection).where(
            m.BrokerConnection.trader_id == trader.id, m.BrokerConnection.broker == broker
        )
    ).first()


def _grant_in_force(sess: Session, trader: m.Trader) -> m.ConsentEvent | None:
    """His latest broker decision, when it is a grant on the text in force (as routes_consent
    reads it); else None."""
    latest = sess.scalars(
        select(m.ConsentEvent)
        .where(
            m.ConsentEvent.trader_id == trader.id,
            m.ConsentEvent.purpose == s.ConsentPurpose.BROKER_PULL,
        )
        .order_by(m.ConsentEvent.id.desc())
        .limit(1)
    ).first()
    in_force = (
        latest is not None
        and latest.granted
        and latest.terms_version == cs.version_in_force(s.ConsentPurpose.BROKER_PULL)
    )
    return latest if in_force else None


def has_grant_in_force(sess: Session, trader: m.Trader) -> bool:
    """Whether his latest broker decision is a grant on the text in force: a connect records his
    agreement (his press of Connect) only when it is not."""
    return _grant_in_force(sess, trader) is not None


def store_key(
    sess: Session,
    trader: m.Trader,
    broker: str,
    key: str,
    file_key: str,
    *,
    expires_at: datetime,
    account: str | None = None,
) -> None:
    """Encrypt his broker key under the file key and keep it, until ``expires_at``, in his one row.

    ``expires_at`` is the broker's own answer for when this key stops working. Refused when he
    has not agreed to the broker text in force (a grant on an older version is asked again
    first), when that text does not name this broker (a grant names the brokers its words
    named, and no other), or when the broker's key has already expired. A bad file key raises
    Fernet's own ValueError, which names the file key's shape and never the broker key. Caller
    commits. ``account`` is the broker's id for his account, matched at connect; the header chip
    shows it masked.
    """
    if not key:
        raise ValueError("there is no broker key to store")
    if expires_at.tzinfo is None or expires_at.utcoffset() is None:
        raise ValueError("the broker key's expiry must carry a timezone")
    granted = _grant_in_force(sess, trader)
    if granted is None:
        raise NoConsentInForce(
            f"no broker grant on the text in force ({cs.BROKER_PULL.version}); nothing is kept"
        )
    text = cs.broker_text(granted.terms_version)
    if text is None or not text.names(broker):
        raise NoConsentInForce(
            f"the broker grant in force ({granted.terms_version}) does not name this broker; "
            "nothing is kept"
        )
    now = datetime.now(UTC)
    if expires_at <= now:
        raise ValueError("the broker key has already expired; nothing is kept")
    ciphertext = Fernet(file_key.encode()).encrypt(key.encode()).decode()
    row = _row(sess, trader, broker)
    if row is None:
        sess.add(
            m.BrokerConnection(
                trader_id=trader.id,
                broker=broker,
                token_ciphertext=ciphertext,
                connected_at=now,
                key_expires_at=expires_at,
                account=account,
            )
        )
    else:
        row.token_ciphertext, row.connected_at, row.key_expires_at = ciphertext, now, expires_at
        row.account = account
    sess.flush()


FETCH_RUN_STALE = timedelta(minutes=10)
"""A run marked as started longer ago than this never finished (a crash, a restart): the next
fetch may start. Longer than any fetch takes; short enough that he is never stuck."""


def claim_fetch(sess: Session, trader: m.Trader, broker: str, now: datetime) -> bool:
    """Mark a fetch as running for his connection, unless one already is. One run at a time.

    One conditional UPDATE, committed at once so another request sees it: it sets
    ``fetch_started_at`` only where none is set or the one set has gone stale. True when this
    call took the run; False when another is running, or there is no connection.
    """
    taken = sess.execute(
        update(m.BrokerConnection)
        .where(
            m.BrokerConnection.trader_id == trader.id,
            m.BrokerConnection.broker == broker,
            or_(
                m.BrokerConnection.fetch_started_at.is_(None),
                m.BrokerConnection.fetch_started_at < now - FETCH_RUN_STALE,
            ),
        )
        .values(fetch_started_at=now)
        .execution_options(synchronize_session=False)
    )
    sess.commit()
    return cast(CursorResult, taken).rowcount == 1


def release_fetch(sess: Session, trader: m.Trader, broker: str) -> None:
    """The run is over, however it ended. A row already deleted (an expired key) is no matter."""
    sess.execute(
        update(m.BrokerConnection)
        .where(m.BrokerConnection.trader_id == trader.id, m.BrokerConnection.broker == broker)
        .values(fetch_started_at=None)
        .execution_options(synchronize_session=False)
    )
    sess.commit()


def _open(row: m.BrokerConnection, file_key: str) -> str | None:
    """The one decrypt. None for a value that is not Fernet ciphertext under this key (a wrong
    key, or anything written before the key was encrypted): it is never handed out as it is."""
    try:
        return Fernet(file_key.encode()).decrypt(row.token_ciphertext.encode()).decode()
    except (InvalidToken, ValueError):
        return None


def key_for_fetch(sess: Session, trader: m.Trader, broker: str, file_key: str) -> str | None:
    """His broker key, for the fetch only: None when there is none or the file key can't open it."""
    row = _row(sess, trader, broker)
    return None if row is None else _open(row, file_key)


def key_for_visit(
    sess: Session, trader: m.Trader, broker: str, file_key: str, now: datetime
) -> Visit | None:
    """What a visit at ``now`` may use: None when no key is kept; a reconnect answer, after
    deleting Scope's copy, when the broker's key has expired or can't be opened; else the key."""
    row = _row(sess, trader, broker)
    if row is None:
        return None
    key = None if now >= row.key_expires_at else _open(row, file_key)
    if key is None:
        sess.delete(row)
        sess.flush()
        return Visit(reconnect=True)
    return Visit(key=key, since=row.last_fetched_at)


def fetch_on_open(
    sess: Session,
    trader: m.Trader,
    broker: str,
    file_key: str,
    fetch: Callable[[str, datetime | None], object],
    now: datetime | None = None,
) -> Visit | None:
    """Opening Scope: fetch the trades since the last fetch with the kept key, or say he must
    connect again. The since-point moves to when this fetch began, and only once ``fetch``
    returns: a fetch that raises leaves it where it was. Caller commits."""
    now = now or datetime.now(UTC)
    visit = key_for_visit(sess, trader, broker, file_key, now)
    if visit is None or visit.reconnect:
        return visit
    # a visit that is not a reconnect carries his key (Visit's docstring)
    fetch(cast(str, visit.key), visit.since)
    row = _row(sess, trader, broker)
    if row is not None:
        row.last_fetched_at = now
        sess.flush()
    return visit


def live_account(sess: Session, trader: m.Trader, broker: str) -> str | None:
    """The broker's id for the account connected for him now, with a key kept that has not
    ended; None when there is no such connection. Used to say "already connected" before
    anything is sent to the broker; the key itself is never read here."""
    row = _row(sess, trader, broker)
    if row is None or not row.token_ciphertext or not row.account:
        return None
    ends = row.key_expires_at
    if ends is not None and ends.tzinfo is None:
        ends = ends.replace(tzinfo=UTC)
    if ends is not None and ends <= datetime.now(UTC):
        return None
    return row.account


def is_connected(sess: Session, trader: m.Trader) -> bool:
    return (
        sess.scalars(
            select(m.BrokerConnection.id).where(m.BrokerConnection.trader_id == trader.id).limit(1)
        ).first()
        is not None
    )


def disconnect(sess: Session, trader: m.Trader) -> m.ConsentEvent:
    """One action: delete the stored key, then write the withdrawal. Caller commits."""
    sess.execute(delete(m.BrokerConnection).where(m.BrokerConnection.trader_id == trader.id))
    event = m.ConsentEvent(
        trader_id=trader.id,
        purpose=s.ConsentPurpose.BROKER_PULL,
        scope="v1",
        terms_version=cs.BROKER_PULL.version,
        granted=False,
        at=datetime.now(UTC),
        method="web",
        wording_shown=f"[withdrawn] {cs.BROKER_PULL.purpose.title}",
    )
    sess.add(event)
    sess.flush()
    return event
