"""The keys an account's own system calls Scope's API with.

A key is made with a tap on /account and shown once. Scope keeps only its SHA-256: the key has
256 random bits, so a plain hash is enough to make a kept row useless to anyone who reads it,
and the key can't be shown again. A key acts as the account it was made on and reads only that
account's own trades (the SEBI working rule: only the trader's own trades). A revoked key is
refused from the next call.
"""

from __future__ import annotations

import hashlib
import secrets
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from services.production.db import models as m

PREFIX = "scope_"
"""Every key starts with it, so a key pasted somewhere it shouldn't be is recognisable."""

SHOWN = 10
"""How many of a key's first characters name it in the account's list."""

DEVELOPERS = "https://plusev.in/developers"
"""Where the API is described: the website, so the app serves only the calls (rikk, 20 Dec)."""


def digest(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def make(sess: Session, trader: m.Trader) -> str:
    """A new key for this account: kept as its hash, returned once. Caller commits."""
    key = PREFIX + secrets.token_urlsafe(32)
    sess.add(
        m.ApiKey(
            trader_id=trader.id,
            key_hash=digest(key),
            prefix=key[:SHOWN],
            created_at=datetime.now(UTC),
        )
    )
    return key


def live(sess: Session, trader: m.Trader) -> list[m.ApiKey]:
    """This account's keys that still work, oldest first."""
    return list(
        sess.scalars(
            select(m.ApiKey)
            .where(m.ApiKey.trader_id == trader.id, m.ApiKey.revoked_at.is_(None))
            .order_by(m.ApiKey.id)
        )
    )


def revoke(sess: Session, trader: m.Trader, key_id: int) -> bool:
    """Revoke one of this account's own keys; another account's id changes nothing. Caller
    commits."""
    row = sess.get(m.ApiKey, key_id)
    if row is None or row.trader_id != trader.id or row.revoked_at is not None:
        return False
    row.revoked_at = datetime.now(UTC)
    return True


def account_for(sess: Session, presented: str) -> m.Trader | None:
    """The account a presented key acts as, or None for no key, a wrong one or a revoked one.
    Sets the key's ``last_used_at``; caller commits."""
    if not presented.startswith(PREFIX):
        return None
    row = sess.scalars(
        select(m.ApiKey).where(
            m.ApiKey.key_hash == digest(presented), m.ApiKey.revoked_at.is_(None)
        )
    ).first()
    if row is None:
        return None
    row.last_used_at = datetime.now(UTC)
    return sess.get(m.Trader, row.trader_id)
