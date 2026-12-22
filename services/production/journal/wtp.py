"""The willingness-to-pay question (PRD 7.2, 11).

Asked once, in the third Journal he OPENS -- not the third generated -- and not
before either a second upload or 14 days since his first, whichever comes first.

Each condition blocks a different way of getting a worthless answer. Opens rather
than generations, because a backfill makes sixty Journals in a second and he has
read none of them. A second upload or a fortnight, because asking a man who has had
the product for four minutes what he would pay produces a number about his
politeness. And once, because a question asked twice is a request: ``ask_here`` holds it
to the first Journal it may be asked on, and ``wtp_asked`` remembers which that was.

One exception to when (the founder's ruling, 5 Dec 2026): it is never asked on a Journal that
shows his worst day to date by net. That Journal is skipped without being marked as the one
that asked, so the question falls to the next eligible Journal he opens. Asking a man for money
on the page showing him the worst day he has had is a bad thing to do to him, whatever it does
to the number.

The answer is stored with uploads-so-far, days-since-first-upload and the sign of the net of
the day it was given on. Ten answers give the first price range at zero cost; ten answers
nobody can interpret give nothing, and the difference is whether the context was recorded at
the time.

The price is a placeholder the team sets before the first partner reaches the
trigger (PRD 11). It lives in constants.py with its argument.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from services.production.db import models as m
from services.production.journal import constants as k
from services.production.mirror import metrics as mx

ANSWERS = frozenset({"yes", "no", "maybe"})
JOURNALS_BEFORE_ASKING = 3

QUESTION = (
    f"We are deciding what to charge. Would you pay ₹{k.WTP_PRICE_INR} a month for "
    "this Journal and a monthly record of how you traded? Yes, no, or maybe."
)
"""The answer is one tap (rikk, 1 Dec 2026). The typed "what would change it" box went with every
other typed box on a Journal day; the answers already given keep their words."""


class NotAnAnswer(Exception):
    """Yes, no or maybe: one tap, never typed words."""


def _journals_opened(sess: Session, trader: m.Trader) -> int:
    return int(
        sess.scalar(
            select(func.count())
            .select_from(m.Journal)
            .where(m.Journal.trader_id == trader.id, m.Journal.opened_at.is_not(None))
        )
        or 0
    )


def _upload_count(sess: Session, trader: m.Trader) -> int:
    return int(
        sess.scalar(
            select(func.count()).select_from(m.Import).where(m.Import.trader_id == trader.id)
        )
        or 0
    )


def _days_since_first_upload(sess: Session, trader: m.Trader) -> int:
    first = sess.scalars(
        select(m.Import).where(m.Import.trader_id == trader.id).order_by(m.Import.created_at)
    ).first()
    if first is None:
        return 0
    return (datetime.now(UTC) - first.created_at).days


def _already_answered(sess: Session, trader: m.Trader) -> bool:
    return (
        sess.scalars(select(m.WtpAnswer).where(m.WtpAnswer.trader_id == trader.id)).first()
        is not None
    )


def should_ask(sess: Session, *, trader: m.Trader) -> bool:
    """Whether this trader may be asked, right now."""
    if _already_answered(sess, trader):
        return False
    if _journals_opened(sess, trader) < JOURNALS_BEFORE_ASKING:
        return False
    settled_in = (
        _upload_count(sess, trader) >= 2
        or _days_since_first_upload(sess, trader) >= k.WTP_DAYS_SINCE_FIRST_UPLOAD
    )
    return settled_in


def worst_day_to_date(trades: Sequence[mx.Trip], day: str) -> str | None:
    """His worst day to date by net, as of ``day``: of his trading days up to and including
    ``day``, the one whose net is lowest. A day's net is the sum of its trades' nets, decided in
    one place (``metrics.daily_series``). Ties: the earlier day is the worst. None when he has no
    trade on or before ``day``.

    To date, not over his whole history: a later, worse day does not make this one any easier
    to be shown."""
    days = [d for d in mx.daily_series(list(trades)) if d.trading_day <= day]
    if not days:
        return None
    return min(days, key=lambda d: (d.net, d.trading_day)).trading_day


def shows_worst_day_to_date(trades: Sequence[mx.Trip], journal: m.Journal) -> bool:
    """Whether this Journal shows his worst day to date, as of the last day it covers. For a day
    Journal that is its own day; a Journal of several days is skipped if that day is among them."""
    worst = worst_day_to_date(trades, journal.period_end)
    return worst is not None and journal.period_start <= worst <= journal.period_end


def day_net_sign(trades: Sequence[mx.Trip], journal: m.Journal) -> int | None:
    """1, -1 or 0: the sign of the net of what this Journal covers, its day for a day Journal.
    None when none of his trades is read on it (no profile for the instrument): not a guess."""
    covered = [t for t in trades if journal.period_start <= t.trading_day <= journal.period_end]
    if not covered:
        return None
    net = sum((t.net for t in covered), Decimal(0))
    return (net > 0) - (net < 0)


def _asked_on(sess: Session, trader: m.Trader) -> m.WtpAsked | None:
    return sess.scalars(select(m.WtpAsked).where(m.WtpAsked.trader_id == trader.id)).first()


def ask_here(
    sess: Session, *, trader: m.Trader, journal: m.Journal, trades: Sequence[mx.Trip]
) -> bool:
    """Whether this Journal is the one that asks. The caller commits.

    The first Journal drawn once he may be asked becomes the one, and only that one asks. It
    stays there until answered, so saving a note on that page doesn't take the question away.
    A Journal that shows his worst day to date (``trades``: his record as the report reads it)
    is passed over and not marked, so the next eligible Journal he opens asks instead.
    """
    if not should_ask(sess, trader=trader):
        return False
    asked = _asked_on(sess, trader)
    if asked is None:
        if shows_worst_day_to_date(trades, journal):
            return False
        sess.add(m.WtpAsked(trader_id=trader.id, journal_id=journal.id, asked_at=datetime.now(UTC)))
        try:
            sess.flush()
        except IntegrityError:  # two tabs raced: the other one asked
            sess.rollback()
        asked = _asked_on(sess, trader)
    return asked is not None and asked.journal_id == journal.id


def would_ask_here(
    sess: Session, *, trader: m.Trader, journal: m.Journal, trades: Sequence[mx.Trip]
) -> bool:
    """What ``ask_here`` would answer, read without writing: the Journal already asking, or the
    one that would become it if he opened it now."""
    if not should_ask(sess, trader=trader):
        return False
    asked = _asked_on(sess, trader)
    if asked is None:
        return not shows_worst_day_to_date(trades, journal)
    return asked.journal_id == journal.id


def asked_here(sess: Session, *, trader: m.Trader, journal: m.Journal) -> bool:
    """``ask_here``'s answer once the page has asked, read without writing: for a route that
    must agree with what the page showed but must not make this Journal the one that asks."""
    if not should_ask(sess, trader=trader):
        return False
    asked = _asked_on(sess, trader)
    return asked is not None and asked.journal_id == journal.id


def record(
    sess: Session,
    *,
    trader: m.Trader,
    journal: m.Journal,
    answer: str,
    free_text: str,
    trades: Sequence[mx.Trip],
) -> m.WtpAnswer:
    """Store the answer with the context that makes it interpretable, the sign of the day's
    net among it (``trades``: his record as the report reads it)."""
    if answer not in ANSWERS:
        raise NotAnAnswer(f"{answer!r} is not one of {sorted(ANSWERS)}")

    stored = m.WtpAnswer(
        trader_id=trader.id,
        journal_id=journal.id,
        answer=answer,
        free_text=free_text or None,
        uploads_so_far=_upload_count(sess, trader),
        days_since_first_upload=_days_since_first_upload(sess, trader),
        day_net_sign=day_net_sign(trades, journal),
        asked_at=datetime.now(UTC),
    )
    sess.add(stored)
    sess.flush()
    return stored
