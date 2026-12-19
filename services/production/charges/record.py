"""The broker's charges beside the record: net = gross - what his file states.

Kept in its own rows. ``trip.fees``, ``trip.net`` and ``import.fees_available`` go on
saying what the tradebook said, so every metric reads what it read before; this is one
line on home, worked out when read.

**Rounding.** None. Amounts stay exact Decimals through the sum; the page's ``rupees``
filter cuts them to whole rupees when shown, so shown gross less shown charges can
differ from shown net by a rupee.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from services.production.db import models as m


@dataclass(frozen=True)
class ChargesView:
    gross: Decimal
    charges: Decimal
    net: Decimal
    covered_days: int
    trading_days: int
    unmatched_days: int

    @property
    def covers_every_day(self) -> bool:
        return self.covered_days == self.trading_days


def record_statement(
    sess: Session, trader: m.Trader, raw: m.RawFile, reader: str, days: dict[str, Decimal]
) -> None:
    sess.add(
        m.ChargeStatement(
            trader_id=trader.id,
            raw_file_id=raw.id,
            reader=reader,
            days=json.dumps({day: str(amount) for day, amount in days.items()}, sort_keys=True),
            uploaded_at=datetime.now(UTC),
        )
    )


def statement_days(sess: Session, trader: m.Trader) -> dict[str, Decimal]:
    """Every day any of his files covers; for a day in two, the later file."""
    out: dict[str, Decimal] = {}
    for stored in sess.scalars(
        select(m.ChargeStatement)
        .where(m.ChargeStatement.trader_id == trader.id)
        .order_by(m.ChargeStatement.id)
    ):
        out.update({day: Decimal(amount) for day, amount in json.loads(stored.days).items()})
    return out


def trading_days(sess: Session, imp: m.Import) -> set[str]:
    """Every day this upload has a row on, a position's closing day included."""
    return set(
        sess.scalars(
            select(m.TradingDayVersion.trading_day).where(m.TradingDayVersion.import_id == imp.id)
        )
    )


def gross_of(sess: Session, imp: m.Import) -> Decimal:
    """The whole result as the tradebook gives it, before any charge."""
    return sum(sess.scalars(select(m.Trip.gross).where(m.Trip.import_id == imp.id)), Decimal(0))


def stated(sess: Session, imp: m.Import | None) -> bool:
    """Whether any of this import's trips carry his broker's own charges: source "statement",
    from his file (Dhan's Global Transactions) or from his statements."""
    if imp is None or getattr(imp, "id", None) is None:
        return False
    return (
        sess.scalar(
            select(m.TripCharge.id)
            .where(m.TripCharge.import_id == imp.id, m.TripCharge.source == "statement")
            .limit(1)
        )
        is not None
    )


def known(sess: Session, imp: m.Import | None) -> bool:
    """Whether this import's charges are known: in the file, worked out by us from the rate
    table, or his broker's own. The one question every page's gross wording follows;
    ``calculated`` stays for the "worked out from published rates" line alone."""
    if imp is None:
        return False
    return bool(getattr(imp, "fees_available", False)) or calculated(sess, imp) or stated(sess, imp)


def calculated(sess: Session, imp: m.Import | None) -> bool:
    """Whether this import's charges were worked out by us: any trip charge of source
    "calculated". The one place pages ask it, so none queries for itself."""
    # TICKET-1111
    if imp is None:
        return False
    return (
        sess.scalar(
            select(m.TripCharge.id)
            .where(m.TripCharge.import_id == imp.id, m.TripCharge.source == "calculated")
            .limit(1)
        )
        is not None
    )


def not_priced_count(sess: Session, imp: m.Import) -> int:
    """How many trades the rate table does not reach (before its first day): no charges counted."""
    return len(
        set(
            sess.scalars(
                select(m.TripCharge.trip_row_id).where(
                    m.TripCharge.import_id == imp.id, m.TripCharge.source == "not_priced"
                )
            )
        )
    )


def exercise_left_out(sess: Session, imp: m.Import) -> int:
    """How many calculated trades are options held to expiry in the money: each
    owes exercise STT, which the rate table has no row for, so none is in its charges."""
    priced = set(
        sess.scalars(
            select(m.TripCharge.trip_row_id).where(
                m.TripCharge.import_id == imp.id, m.TripCharge.source == "calculated"
            )
        )
    )
    held = sess.execute(
        select(m.Trip.id, m.Trip.exit_price).where(
            m.Trip.import_id == imp.id, m.Trip.held_to_expiry.is_(True)
        )
    ).all()
    # Compared as Decimals here: the price is stored as text.
    return len([i for i, price in held if price is not None and price > 0 and i in priced])


@dataclass(frozen=True)
class Basis:
    """A page's trades by what their result counts: after charges, or without them because
    the rate table starts later (``not_priced``), or because nothing gave any (``none``).
    A trade is its position's legs together; one leg without charges leaves the trade out,
    as the waterfall reads it."""

    net: int
    before_table: int
    gross: int

    @property
    def all_net(self) -> bool:
        return self.net > 0 and not (self.before_table or self.gross)


def basis_of(sess: Session, imp: m.Import | None, rows: list[m.Trip]) -> Basis:
    """Read from what the import stored, the figures the page prints: never his charges file
    read on another page, which changes no stored net. An import stored before trip charges
    were kept counts as its file says."""
    if imp is None or not rows:
        return Basis(0, 0, 0)
    stored: dict[int, str] = {}
    for trip_row_id, source in sess.execute(
        select(m.TripCharge.trip_row_id, m.TripCharge.source).where(
            m.TripCharge.import_id == imp.id, m.TripCharge.trip_row_id.in_([r.id for r in rows])
        )
    ):
        stored[trip_row_id] = source
    old = "tradebook" if imp.fees_available else "none"
    trades: dict[object, set[str]] = {}
    for row in rows:
        key = row.position_id or row.id
        trades.setdefault(key, set()).add(stored.get(row.id, old))
    net = before = gross = 0
    for sources in trades.values():
        if "none" in sources:
            gross += 1
        elif "not_priced" in sources:
            before += 1
        else:
            net += 1
    return Basis(net, before, gross)


def calculated_total(sess: Session, imp: m.Import) -> Decimal:
    """What we worked out across the import's trades; a not-priced trade adds nothing."""
    return sum(sess.scalars(select(m.Trip.fees).where(m.Trip.import_id == imp.id)), Decimal(0))


def build(sess: Session, trader: m.Trader, imp: m.Import) -> ChargesView | None:
    """The line's figures. None when nothing applies, and then no page changes."""
    if imp.fees_available:
        return None  # the tradebook carries its own charges
    stated = statement_days(sess, trader)
    days = trading_days(sess, imp)
    covered = days & stated.keys()
    if not covered:
        return None
    gross = gross_of(sess, imp)
    charges = sum((stated[day] for day in covered), Decimal(0))
    return ChargesView(
        gross=gross,
        charges=charges,
        net=gross - charges,
        covered_days=len(covered),
        trading_days=len(days),
        unmatched_days=len(stated.keys() - days),
    )
