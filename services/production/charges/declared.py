"""His own brokerage per executed order, per broker.

A declaration is a row, never an edit: a new figure is a new row and the earlier ones stay.
The one in force for a broker is the latest by (declared_at, id). A row whose ``per_order`` is
None clears it, which returns that broker to its published plan.
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from services.production.db import models as m


def in_force(sess: Session, trader: m.Trader) -> dict[str, m.BrokerageDeclaration]:
    """Each broker's latest declaration, a clearing one included."""
    latest: dict[str, m.BrokerageDeclaration] = {}
    rows = sess.scalars(
        select(m.BrokerageDeclaration).where(m.BrokerageDeclaration.trader_id == trader.id)
        .order_by(m.BrokerageDeclaration.declared_at, m.BrokerageDeclaration.id))
    for row in rows:
        latest[row.broker] = row
    return latest


def figures(sess: Session, trader: m.Trader) -> dict[str, m.BrokerageDeclaration]:
    """Only the brokers where a figure is in force: the ones his charges are priced at."""
    return {b: d for b, d in in_force(sess, trader).items() if d.per_order is not None}


def declare(sess: Session, trader: m.Trader, broker: str,
            per_order: Decimal | None) -> m.BrokerageDeclaration:
    row = m.BrokerageDeclaration(trader_id=trader.id, broker=broker, per_order=per_order,
                                 declared_at=datetime.now(UTC))
    sess.add(row)
    sess.flush()
    return row
