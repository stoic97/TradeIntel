"""Give a fixture trader's record one row we could not read, so it needs something from him.

The 40-trip fixture's record is clean (nothing set aside, no duplicate), so it lands on home.
Tests that walk the import check first need a record that is not: one unreadable row is the
smallest thing that makes it so, and the import check then says it in its first line.
"""

from __future__ import annotations

from sqlalchemy import func, select

from services.production.db import models as m
from services.production.db.session import make_session


def set_a_row_aside(engine, login_id: str = "fx") -> None:
    """Add one unreadable row to the trader's first import with trades."""
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader).where(m.Trader.login_id == login_id)).one()
        imp_id = sess.scalars(
            select(m.Import.id)
            .join(m.Trip, m.Trip.import_id == m.Import.id)
            .where(m.Import.trader_id == trader.id)
            .order_by(m.Import.id)
        ).first()
        last = sess.scalar(
            select(func.max(m.ImportRow.row_no)).where(m.ImportRow.import_id == imp_id)
        )
        sess.add(
            m.ImportRow(
                import_id=imp_id,
                row_no=(last or 0) + 1,
                raw_text="a made-up row with no price",
                status="REJECTED",
                reason="no price",
            )
        )
        sess.commit()
