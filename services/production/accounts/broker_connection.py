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
from datetime import UTC, date, datetime, timedelta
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


SCOPE = "v1"
"""The scope every consent row carries."""


def broker_scope(broker: str) -> str:
    """The scope of a withdrawal for one broker only: ``v1:dhan``. Read by ``_grant_in_force``
    for that broker, and passed over by every reader of the agreement as a whole
    (``routes_consent``), so another broker's connection keeps its agreement."""
    return f"{SCOPE}:{broker}"


def for_one_broker(event: m.ConsentEvent) -> bool:
    """Whether this row is about one broker only (a single disconnect), not the agreement."""
    return event.scope.startswith(f"{SCOPE}:")


def _grant_in_force(
    sess: Session, trader: m.Trader, broker: str | None = None
) -> m.ConsentEvent | None:
    """His latest broker decision, when it is a grant on the text in force (as routes_consent
    reads it); else None. For a broker, a withdrawal for that broker alone counts too, and one for
    another broker is passed over; with none named, only decisions on the whole agreement count."""
    events = sess.scalars(
        select(m.ConsentEvent)
        .where(
            m.ConsentEvent.trader_id == trader.id,
            m.ConsentEvent.purpose == s.ConsentPurpose.BROKER_PULL,
        )
        .order_by(m.ConsentEvent.id.desc())
    )
    mine = broker_scope(broker) if broker is not None else None
    latest = next(
        (e for e in events if not for_one_broker(e) or e.scope == mine),
        None,
    )
    in_force = (
        latest is not None
        and latest.granted
        and latest.terms_version == cs.version_in_force(s.ConsentPurpose.BROKER_PULL)
    )
    return latest if in_force else None


def has_grant_in_force(sess: Session, trader: m.Trader, broker: str | None = None) -> bool:
    """Whether his latest broker decision is a grant on the text in force: a connect records his
    agreement (his press of Connect) only when it is not. For a broker he disconnected alone, it
    is not."""
    return _grant_in_force(sess, trader, broker) is not None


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
    granted = _grant_in_force(sess, trader, broker)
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
        row.fetch_failed_at, row.fetch_failed = None, None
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


def _decrypt(ciphertext: str, file_key: str) -> str | None:
    """The one decrypt. None for a value that is not Fernet ciphertext under this key (a wrong
    key, or anything written before the key was encrypted): it is never handed out as it is."""
    try:
        return Fernet(file_key.encode()).decrypt(ciphertext.encode()).decode()
    except (InvalidToken, ValueError):
        return None


def _open(row: m.BrokerConnection, file_key: str) -> str | None:
    return _decrypt(row.token_ciphertext, file_key)


def key_for_fetch(sess: Session, trader: m.Trader, broker: str, file_key: str) -> str | None:
    """His broker key, for the fetch only: None when there is none or the file key can't open it."""
    row = _row(sess, trader, broker)
    return None if row is None else _open(row, file_key)


def lapsed(row: m.BrokerConnection) -> bool:
    """A row whose key has already been deleted: it only remembers which account to reconnect."""
    return row.token_ciphertext == ""


def lapse(sess: Session, trader: m.Trader, broker: str, now: datetime | None = None) -> None:
    """The broker's key ended or was refused: delete Scope's copy of it (ruling B). Caller commits.

    With an app kept for the broker, the app remembers his account, so the row goes. Otherwise the
    row stays with no key and an expiry in the past, so the accounts list can say which account
    needs reconnecting and the reconnect can keep the same account."""
    row = _row(sess, trader, broker)
    if row is None:
        return
    if _app_row(sess, trader, broker) is not None:
        sess.delete(row)
    else:
        now = now or datetime.now(UTC)
        row.token_ciphertext = ""
        row.key_expires_at = min(row.key_expires_at, now)
        row.fetch_started_at = None
    sess.flush()


def kept(sess: Session, trader: m.Trader, broker: str) -> bool:
    """Whether a key is kept for this broker (a row whose key has lapsed is not one)."""
    row = _row(sess, trader, broker)
    return row is not None and not lapsed(row)


def key_for_visit(
    sess: Session, trader: m.Trader, broker: str, file_key: str, now: datetime
) -> Visit | None:
    """What a visit at ``now`` may use: None when no key is kept (or it already lapsed, so he is
    asked to connect again once, not on every visit); a reconnect answer, after deleting Scope's
    copy, when the broker's key has expired or can't be opened; else the key."""
    row = _row(sess, trader, broker)
    if row is None or lapsed(row):
        return None
    key = None if now >= row.key_expires_at else _open(row, file_key)
    if key is None:
        lapse(sess, trader, broker, now)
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
        row.fetch_failed_at, row.fetch_failed = None, None
        sess.flush()
    return visit


SYNC_FAILED = frozenset({"no_answer", "not_carried", "out_of_time"})
"""The kinds a sync that did not finish is kept as: the broker didn't answer, his record holds a
file the sync can't carry, or the broker was answering but the run's time ran out first. The
accounts list says each in its own words; nothing else is kept."""


def note_sync_failed(sess: Session, trader: m.Trader, broker: str, kind: str, at: datetime) -> None:
    """Keep that the sync begun at ``at`` did not finish, by its kind only. Caller commits."""
    if kind not in SYNC_FAILED:
        raise ValueError("not a kind of failed sync")
    row = _row(sess, trader, broker)
    if row is None:
        return
    row.fetch_failed_at, row.fetch_failed = at, kind
    sess.flush()


def note_fetched_from(sess: Session, trader: m.Trader, broker: str, day: str) -> None:
    """Keep the earliest India day (YYYY-MM-DD) a fetch brought a trade for: never moved later
    by a fetch that starts after it. Caller commits."""
    row = _row(sess, trader, broker)
    if row is None:
        return
    if row.fetched_from is None or day < row.fetched_from:
        row.fetched_from = day
        sess.flush()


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


# --- his own app, for a broker whose daily sign-in needs it (Zerodha) ---------------------------
# The founder's ruling of 18 Dec 2026 on the broker-connect epic: the app's key and secret are kept,
# encrypted with the file key and never shown, until he disconnects or deletes his account, so each
# morning he only signs in. Consent version 3 says so in its own words.


@dataclass(frozen=True)
class AppKeys:
    """His app's key and secret, opened for one sign-in or one fetch, and his account's id.

    Neither the key nor the secret is in the repr."""

    client_id: str
    api_key: str = field(repr=False)
    api_secret: str = field(repr=False)


def _app_row(sess: Session, trader: m.Trader, broker: str) -> m.BrokerApp | None:
    return sess.scalars(
        select(m.BrokerApp).where(m.BrokerApp.trader_id == trader.id, m.BrokerApp.broker == broker)
    ).first()


def store_app(
    sess: Session,
    trader: m.Trader,
    broker: str,
    client_id: str,
    api_key: str,
    api_secret: str,
    file_key: str,
) -> None:
    """Keep his app's key and secret, encrypted, and his account's id, in his one row per broker.

    Refused, as ``store_key`` is, unless his latest broker decision is a grant on the text in force
    and that text names this broker and says Scope keeps his app there. Caller commits."""
    if not (client_id and api_key and api_secret):
        raise ValueError("an app needs its client id, key and secret; nothing is kept")
    granted = _grant_in_force(sess, trader, broker)
    text = cs.broker_text(granted.terms_version) if granted is not None else None
    if text is None or not text.names(broker):
        raise NoConsentInForce("no broker grant in force names this broker; nothing is kept")
    if not text.keeps_app(broker):
        raise NoConsentInForce("the grant in force does not say this app is kept; nothing is kept")
    fernet = Fernet(file_key.encode())
    key_ct = fernet.encrypt(api_key.encode()).decode()
    secret_ct = fernet.encrypt(api_secret.encode()).decode()
    now = datetime.now(UTC)
    row = _app_row(sess, trader, broker)
    if row is None:
        sess.add(
            m.BrokerApp(
                trader_id=trader.id,
                broker=broker,
                client_id=client_id,
                key_ciphertext=key_ct,
                secret_ciphertext=secret_ct,
                saved_at=now,
            )
        )
    else:
        if row.client_id != client_id:
            row.fetched_days = ""  # another account's fetches say nothing about this one's days
        row.client_id, row.key_ciphertext, row.secret_ciphertext = client_id, key_ct, secret_ct
        row.saved_at = now
    sess.flush()


def note_fetch_day(sess: Session, trader: m.Trader, broker: str, day: date) -> None:
    """Remember that a fetch with his app read this India day's trades. Caller commits.

    The broker gives an app the day's trades only, so these days are the ones a fetch can have
    filled; ``fetched_days`` reads them back for the line naming the days in between."""
    row = _app_row(sess, trader, broker)
    if row is None:
        return
    days = set((row.fetched_days or "").split()) | {day.isoformat()}
    row.fetched_days = " ".join(sorted(days))
    sess.flush()


def note_missed_day(sess: Session, trader: m.Trader, broker: str, day: date) -> None:
    """Remember that the after-close sync found his day's key ended on this India day, so no
    fetch read it. Caller commits. No app kept: nothing to note."""
    row = _app_row(sess, trader, broker)
    if row is None:
        return
    days = set((row.missed_days or "").split()) | {day.isoformat()}
    row.missed_days = " ".join(sorted(days))
    sess.flush()


def missed_days(sess: Session, trader: m.Trader, broker: str) -> list[date]:
    """The India days the after-close sync recorded as missed, oldest first."""
    row = _app_row(sess, trader, broker)
    if row is None:
        return []
    return [date.fromisoformat(d) for d in sorted((row.missed_days or "").split())]


def fetched_days(sess: Session, trader: m.Trader, broker: str) -> list[date]:
    """The India days a fetch with his app read, oldest first; none when no app is kept."""
    row = _app_row(sess, trader, broker)
    if row is None:
        return []
    return [date.fromisoformat(d) for d in sorted((row.fetched_days or "").split())]


def app_for(sess: Session, trader: m.Trader, broker: str, file_key: str) -> AppKeys | None:
    """His app, opened: None when none is kept or the file key can't open it."""
    row = _app_row(sess, trader, broker)
    if row is None:
        return None
    api_key = _decrypt(row.key_ciphertext, file_key)
    api_secret = _decrypt(row.secret_ciphertext, file_key)
    if api_key is None or api_secret is None:
        return None
    return AppKeys(client_id=row.client_id, api_key=api_key, api_secret=api_secret)


def forget_app(sess: Session, trader: m.Trader, broker: str) -> None:
    """Delete his app for this broker, and with it his day's key there. Caller commits."""
    sess.execute(
        delete(m.BrokerApp).where(m.BrokerApp.trader_id == trader.id, m.BrokerApp.broker == broker)
    )
    sess.execute(
        delete(m.BrokerConnection).where(
            m.BrokerConnection.trader_id == trader.id, m.BrokerConnection.broker == broker
        )
    )
    sess.flush()


def is_connected(sess: Session, trader: m.Trader) -> bool:
    """Whether any broker key is kept for him (a lapsed row, which keeps no key, is not one)."""
    return (
        sess.scalars(
            select(m.BrokerConnection.id)
            .where(m.BrokerConnection.trader_id == trader.id)
            .where(m.BrokerConnection.token_ciphertext != "")
            .limit(1)
        ).first()
        is not None
    )


def disconnect(sess: Session, trader: m.Trader, broker: str) -> m.ConsentEvent:
    """One action for one broker: delete that broker's key and any app kept for it, then write the
    withdrawal for that broker. Another broker's key, app and agreement stay. Caller commits.

    While another broker stays connected, the withdrawal is for this broker only
    (``broker_scope``); when this was his last, it withdraws the agreement as a whole, as one
    Disconnect always did. Deleting his account removes every row without this (``deletion``).
    """
    forget_app(sess, trader, broker)
    keys = select(m.BrokerConnection.id).where(m.BrokerConnection.trader_id == trader.id)
    apps = select(m.BrokerApp.id).where(m.BrokerApp.trader_id == trader.id)
    others = sess.scalars(keys).first() is not None or sess.scalars(apps).first() is not None
    name = next((b.name for b in cs.BROKER_PULL.brokers if b.key == broker), broker)
    event = m.ConsentEvent(
        trader_id=trader.id,
        purpose=s.ConsentPurpose.BROKER_PULL,
        scope=broker_scope(broker) if others else SCOPE,
        terms_version=cs.BROKER_PULL.version,
        granted=False,
        at=datetime.now(UTC),
        method="web",
        wording_shown=f"[withdrawn] {cs.BROKER_PULL.purpose.title}: {name}",
    )
    sess.add(event)
    sess.flush()
    return event
