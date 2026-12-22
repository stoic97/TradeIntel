"""The "All my brokers" review: each broker's own record, read as it is, and put side by side.

Each broker's record is the latest reading of his that has trips and was read with that broker's
reader, a connection's fetch and his own files alike. The sample tradebook is no broker's record
and is never counted. Each record is loaded the way its own review loads it
(``loader.load_for``), so every trip keeps the net and the charges its own broker's rate table
gave it; ``mirror.across_brokers`` puts them together and works out the day, the books and each
broker's charges by the rules in definitions section 18: the day, the whole and the books read
each broker's same-day trades, and the positions held past the day are one line of their own.

The menu entry is offered only once two brokers have a record: with one, his own review is the
whole of it.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from services.production import demo
from services.production.api import brokers
from services.production.ctr.adapters import units
from services.production.ctr.intake import confirmed as cf
from services.production.ctr.intake import outcomes as oc
from services.production.db import models as m
from services.production.mirror import across_brokers as ab
from services.production.mirror import loader
from services.production.mirror import metrics as mx

PATH = "/mirror/all-brokers"

_BY_NAME = {b.name: b for b in brokers.BROKERS}


def broker_of(imp: m.Import) -> brokers.Broker | None:
    """The broker whose reader read this reading: his confirmed columns name it, a checked reader
    names it in its file map. None where neither names a broker Scope lists."""
    if cf.is_confirmed(imp.adapter_id):
        return brokers.BY_KEY.get(cf.broker_key_from_adapter(imp.adapter_id))
    adapter = oc.adapter_for(imp.adapter_id)
    if adapter is None:
        return None
    return _BY_NAME.get(adapter.file_map().broker)


def _readings(sess: Session, trader: m.Trader) -> list[tuple[brokers.Broker, m.Import]]:
    """Each broker's latest reading that has trips, in the order he first gave each broker."""
    rows = sess.scalars(
        select(m.Import)
        .join(m.Trip, m.Trip.import_id == m.Import.id)
        .where(m.Import.trader_id == trader.id, m.Import.source_account != demo.ACCOUNT)
        .distinct()
        .order_by(m.Import.id)
    ).all()
    latest: dict[str, tuple[brokers.Broker, m.Import]] = {}
    for imp in rows:
        broker = broker_of(imp)
        if broker is not None:
            latest[broker.key] = (broker, imp)  # rows go oldest first, so the last one stays
    return list(latest.values())


def unit_for(sess: Session, trader: m.Trader) -> units.Unit:
    """What the page's counts are said in: a trade where every broker's record counts trades;
    where any counts contract-days (a Dhan Global Transactions file), contract-days, and the
    layout says why once. One unit for the page, decided by its records' readers."""
    found = {oc.unit_of(imp.adapter_id) for _, imp in _readings(sess, trader)}
    return units.TRADE if found <= {units.TRADE} else units.CONTRACT_DAY


def has_two(sess: Session, trader: m.Trader) -> bool:
    """Whether two or more brokers have a record of his: the Manage menu then offers the
    combined review."""
    return len(_readings(sess, trader)) >= 2


@dataclass(frozen=True)
class BookRow:
    name: str  # "{broker} · {book}"
    trades: int
    net: Decimal


@dataclass(frozen=True)
class FromBroker:
    name: str
    trades: int
    first: str  # trading days, ISO
    last: str


@dataclass(frozen=True)
class Review:
    """Everything the page shows. Every figure is worked out in ``mirror.across_brokers`` or
    ``mirror.metrics``; the page formats it."""

    sources: tuple[FromBroker, ...]
    whole: Decimal
    trades: int
    days: tuple[mx.DayNet, ...]
    books: tuple[BookRow, ...]
    charges: tuple[tuple[str, Decimal | None], ...]
    held: int  # positions held past the day that each broker's own review sets apart


def build(records: list[ab.BrokerRecord]) -> Review:
    """The combined review of these brokers' own records."""
    combined = ab.combine(records)
    sources = tuple(
        FromBroker(
            r.name,
            len(r.trips),
            min(t.trading_day for t in r.trips),
            max(t.trading_day for t in r.trips),
        )
        for r in records
        if r.trips
    )
    books = tuple(
        BookRow(name, len(trips), sum((t.net for t in trips), Decimal(0)))
        for name, trips in combined.books().items()
    )
    return Review(
        sources=sources,
        whole=combined.whole(),
        trades=len(combined.counted),
        days=tuple(combined.days()),
        books=books,
        charges=tuple(combined.charges_by_broker().items()),
        held=len(combined.held),
    )


def records_for(sess: Session, trader: m.Trader) -> list[ab.BrokerRecord]:
    """Each broker's own record, loaded as its own review loads it. Raises what the loader
    raises for a record it cannot read."""
    out = []
    for broker, imp in _readings(sess, trader):
        trips, _ = loader.load_for(sess, trader, imp)
        out.append(ab.BrokerRecord(key=broker.key, name=broker.name, trips=tuple(trips)))
    return out
