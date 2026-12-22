"""The report pages a trader has opened, per upload: what the dial's reading ring shows.

Recorded on the server when a fact page is served, so "read" never depends on a script. Keyed to
the upload he is reading, so a new upload starts unread; the year and book filter he read it
through are kept beside each row, and any of them counts the page as opened.

A hero screen is recorded the same way, in the same table, under its own key (``hero_key``): a
hero never stands for a fact page, and ``opened`` keeps to fact pages, so the chapter dials'
"k of n read" still counts fact pages only.
"""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import select

from services.production.db import models as m

BOOK_LENGTH = 64
HERO_PREFIX = "hero:"
"""A hero screen's reads are kept under this prefix; no fact key holds a colon."""


def hero_key(key: str) -> str:
    """The key a hero screen's read is kept under."""
    return f"{HERO_PREFIX}{key}"


def record(sess, trader, imp, key: str, period: str, book: str | None) -> None:
    """Note that he opened `key` in this upload, once per period and book."""
    book = (book or "")[:BOOK_LENGTH]
    seen = sess.scalar(
        select(m.FactRead.id)
        .where(
            m.FactRead.trader_id == trader.id,
            m.FactRead.import_id == imp.id,
            m.FactRead.fact_key == key,
            m.FactRead.period == period,
            m.FactRead.book == book,
        )
        .limit(1)
    )
    if seen is None:
        sess.add(
            m.FactRead(
                trader_id=trader.id,
                import_id=imp.id,
                fact_key=key,
                period=period,
                book=book,
                opened_at=datetime.now(UTC),
            )
        )
        sess.commit()


def _keys(sess, trader, imp) -> frozenset[str]:
    if trader is None or imp is None:
        return frozenset()
    return frozenset(
        sess.scalars(
            select(m.FactRead.fact_key).where(
                m.FactRead.trader_id == trader.id, m.FactRead.import_id == imp.id
            )
        )
    )


def opened(sess, trader, imp) -> frozenset[str]:
    """Every fact page he has opened in this upload, whatever filter he read it through."""
    return frozenset(k for k in _keys(sess, trader, imp) if not k.startswith(HERO_PREFIX))


def record_hero(sess, trader, imp, key: str, period: str, book: str | None) -> None:
    """Note that he opened hero screen `key` in this upload, once per period and book."""
    record(sess, trader, imp, hero_key(key), period, book)


def opened_heroes(sess, trader, imp) -> frozenset[str]:
    """Every hero screen he has opened in this upload, by its own key."""
    return frozenset(
        k.removeprefix(HERO_PREFIX) for k in _keys(sess, trader, imp) if k.startswith(HERO_PREFIX)
    )
