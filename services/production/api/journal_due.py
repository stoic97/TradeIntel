"""The days waiting for him to look back at: the Journal tab's count and the import check's button.

Of his five newest day Journals, those with no answer on them yet, newest first. An answer is a
tap on the day (a JournalFieldEntry on any version of that day's Journal) or an answer to one of
the day's questions (JournalDayAnswer). Week Journals are never counted.

Read once per request, with one query: the nav's own context (routes_identity.page) holds a
callable that reads it the first time a template asks and keeps it on the request. The sign-in
check rides on the same query (the trader row's password hash), so the count costs a page one
statement and never loads his trades.
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import and_, exists, func, literal, or_, select, true
from sqlalchemy.orm import aliased

from services.production.accounts import auth
from services.production.db import models as m
from services.shared.schemas import scope_v1 as s

NEWEST_DAYS = 5
"""How many of his newest day Journals the count looks at."""


@dataclass(frozen=True)
class Due:
    journal_id: int
    day: str


def _statement(trader_id: int):
    J = m.Journal
    newest = (
        select(J.period_start.label("day"), func.max(J.version_no).label("v"))
        .where(
            J.trader_id == trader_id, J.unit == s.JournalUnit.DAY, J.period_end == J.period_start
        )
        .group_by(J.period_start)
        .order_by(J.period_start.desc())
        .limit(NEWEST_DAYS)
        .subquery("newest")
    )
    any_version = aliased(J)
    tapped = exists(
        select(literal(1))
        .select_from(m.JournalFieldEntry)
        .join(any_version, any_version.id == m.JournalFieldEntry.journal_id)
        .where(
            any_version.trader_id == trader_id,
            any_version.unit == s.JournalUnit.DAY,
            any_version.period_start == newest.c.day,
        )
    )
    answered = exists(
        select(literal(1)).where(
            m.JournalDayAnswer.trader_id == trader_id,
            m.JournalDayAnswer.trading_day == newest.c.day,
        )
    )
    current = aliased(J)
    days = (
        select(current.id.label("journal_id"), newest.c.day)
        .join(newest, and_(current.period_start == newest.c.day, current.version_no == newest.c.v))
        .where(current.trader_id == trader_id, current.unit == s.JournalUnit.DAY)
        .where(~or_(tapped, answered))
        .subquery("waiting")
    )
    return (
        select(m.Trader.password_hash, days.c.journal_id, days.c.day)
        .select_from(m.Trader)
        .outerjoin(days, true())
        .where(m.Trader.id == trader_id)
        .order_by(days.c.day.desc())
    )


def read(conn, session: auth.Session, secret_key: str) -> list[Due]:
    """The days waiting, newest first, for the signed-in trader of ``session``; [] if the session
    is not his any more (the same check as routes_identity.current_trader)."""
    rows = conn.execute(_statement(session.trader_id)).all()
    if not rows or not auth.session_is_for(session, rows[0].password_hash, secret_key):
        return []
    return [Due(r.journal_id, r.day) for r in rows if r.journal_id is not None]


def for_request(request, session: auth.Session | None, secret_key: str):
    """A callable for the page's context: the days waiting, read at most once per request."""

    def waiting() -> list[Due]:
        cached = getattr(request.state, "journal_due", None)
        if cached is None:
            cached = []
            if session is not None:
                with request.app.state.engine.connect() as conn:
                    cached = read(conn, session, secret_key)
            request.state.journal_due = cached
        return cached

    return waiting
