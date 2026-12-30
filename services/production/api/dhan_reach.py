"""How far back Dhan's Trade History gave his trades, and the way to the years before it.

Dhan's Trade History answers only recent trades: on 29 Dec 2026 a read-only call for a range
two years back had no trades on its first page while this year's range had them, and Dhan's v2
docs state no limit. So the words say only the earliest day Dhan actually gave
(``broker_connection.note_fetched_from``), never a limit of Dhan's. Where his record holds no
earlier day than that (no Global Transactions file or tradebook reaching back further), one more
line points to Dhan's Global Transactions file, the one file Dhan Web still gives for earlier
years.

Account's Dhan card and the page a sync lands on both read ``for_trader``, so they never differ.
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from services.production.api import formatting
from services.production.db import models as m

BROKER = "dhan"
REACH = "Dhan gave your trades from {day}."
EARLIER = "For trades before {day}, upload Dhan's Global Transactions file for those years ›"
EARLIER_HREF = "/upload?broker=dhan&mode=upload"


@dataclass(frozen=True)
class Reach:
    said: str
    earlier: str = ""  # empty when his record already holds days before Dhan's earliest
    href: str = EARLIER_HREF


def for_trader(sess: Session, trader: m.Trader) -> Reach | None:
    """What his Dhan connection says about how far back Dhan gave; None before any fetch brought
    a trade."""
    from services.production.mirror import loader

    since = sess.scalars(
        select(m.BrokerConnection.fetched_from).where(
            m.BrokerConnection.trader_id == trader.id, m.BrokerConnection.broker == BROKER
        )
    ).first()
    if not since:
        return None
    day = formatting.day(since)
    trips, _ = loader.load_for(sess, trader)
    held = min((str(t.trading_day)[:10] for t in trips), default=None)
    if held is not None and held < since:
        return Reach(REACH.format(day=day))
    return Reach(REACH.format(day=day), EARLIER.format(day=day))
