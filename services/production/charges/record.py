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

from services.production.charges import compute
from services.production.ctr.intake import confirmed as cols
from services.production.db import models as m

UNSAID = "unsaid"
"""Why, for an unpriced trade stored before the pricing step's reason was kept. Never
guessed from its date: the page says only that the rate table can't price it."""
SAID_IN = (*compute.WHY, UNSAID)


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


OWN_CHARGES_READERS = ("dhan_global", "dhan_joined")
"""Readers whose file states the broker's own charges row by row (``ParseResult.fill_charges``):
a trade they price is source "statement" from that file, not from a separate charges file."""
FETCHED_CHARGES_READER = "dhan_tradebook"
"""Dhan's trade-level reader: its rows state their own charges only where a connection fetched
them with Dhan's (``dhan_tradebook.CHARGED_HEADER``), so it is asked row by row."""


def own_charges(sess: Session, imp: m.Import | None) -> str | None:
    """Where this import's broker's own charges came from, as the record says: "connection"
    for a broker connection's fetch, "file" for the trader's own file that states them (Dhan's
    Global Transactions), None where none of its charges are the broker's own from the file it
    was read from: a tradebook with a charges column, a separate charges file, the rate table.
    The one question the charges step and "Where the money went" ask for their label."""
    if imp is None or not stated(sess, imp):
        return None
    adapter_id = imp.adapter_id or ""
    own_reader = adapter_id.startswith(OWN_CHARGES_READERS)
    if not own_reader and not (
        adapter_id.startswith(FETCHED_CHARGES_READER) and _rows_state_charges(sess, imp)
    ):
        return None
    return "connection" if imp.export_date_source == "connection" else "file"


def _rows_state_charges(sess: Session, imp: m.Import) -> bool:
    """Whether any row this import read states its trade's own charges: a Dhan connection's
    fetched trade (``dhan_tradebook.CHARGED_HEADER``), not a separate charges file's day."""
    from services.production.ctr.adapters import dhan_tradebook

    rows = sess.scalars(
        select(m.ImportRow.raw_text).where(
            m.ImportRow.import_id == imp.id, m.ImportRow.status == "PARSED"
        )
    )
    return any(dhan_tradebook.states_charges(line) for line in rows)


def broker_name(imp: m.Import) -> str | None:
    """The broker his record was read from, as its reader names it ("Dhan")."""
    from services.production.ctr.intake import outcomes

    adapter = outcomes.adapter_for(imp.adapter_id)
    return adapter.file_map().broker if adapter else None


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


def ours_by_default(sess: Session, imp: m.Import | None) -> bool:
    """Whether every charge on this import is ours, worked out for a file with no charges column.
    Never for trades a connected broker gave, nor a record any of whose charges his broker
    stated: those pages stay as they were before charges by default."""
    if imp is None or imp.export_date_source == "connection":
        return False
    return calculated(sess, imp) and not stated(sess, imp)


def changed_by_charges(sess: Session, trader: m.Trader, imp: m.Import | None) -> bool:
    """Whether his figures went from before charges to after charges we calculated, and he has
    not been told: this reading has calculated charges, and an earlier one of the same account
    had trades and no charges looked for at all. A trade the rate table can't price was looked
    for, so a record that always counted charges is never told."""
    if imp is None or trader.charges_told_at is not None or not ours_by_default(sess, imp):
        return False
    looked_for = select(m.TripCharge.import_id).where(
        m.TripCharge.import_id == m.Import.id, m.TripCharge.source != "none"
    )
    return (
        sess.scalar(
            select(m.Import.id)
            .where(
                m.Import.trader_id == trader.id,
                m.Import.source_account == imp.source_account,
                m.Import.id < imp.id,
                m.Import.fees_available.is_(False),
                select(m.Trip.id).where(m.Trip.import_id == m.Import.id).exists(),
                ~looked_for.exists(),
            )
            .limit(1)
        )
        is not None
    )


def told(trader: m.Trader) -> None:
    """He has been shown the line saying his figures changed. The caller commits."""
    trader.charges_told_at = datetime.now(UTC)


def not_priced_count(sess: Session, imp: m.Import) -> int:
    """How many trades the rate table does not price, for any reason: no charges counted."""
    return len(
        set(
            sess.scalars(
                select(m.TripCharge.trip_row_id).where(
                    m.TripCharge.import_id == imp.id, m.TripCharge.source == "not_priced"
                )
            )
        )
    )


def _first(whys: set[str | None]) -> str:
    """One reason for a trip or trade with several rows or legs: the first said."""
    said = {UNSAID if w is None else w for w in whys}
    return next((w for w in SAID_IN if w in said), UNSAID)


def _in_order(counts: dict[str, int]) -> tuple[tuple[str, int], ...]:
    return tuple((w, counts[w]) for w in SAID_IN if counts.get(w))


def not_priced_reasons(sess: Session, imp: m.Import) -> tuple[tuple[str, int], ...]:
    """How many trades the rate table does not price, by the reason the pricing step stored
    with each (``compute.WHY``, or ``UNSAID`` for one stored before it was kept), in the order
    the pages say them. They sum to ``not_priced_count``."""
    by_trip: dict[int, set[str | None]] = {}
    for trip_row_id, why in sess.execute(
        select(m.TripCharge.trip_row_id, m.TripCharge.component).where(
            m.TripCharge.import_id == imp.id, m.TripCharge.source == "not_priced"
        )
    ):
        by_trip.setdefault(trip_row_id, set()).add(why)
    counts: dict[str, int] = {}
    for whys in by_trip.values():
        why = _first(whys)
        counts[why] = counts.get(why, 0) + 1
    return _in_order(counts)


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
    the rate table can't price them (``not_priced``, counted by the stored reason, in the
    order the pages say them), or because nothing gave any (``none``). A trade is its
    position's legs together; one leg without charges leaves the trade out, as the waterfall
    reads it."""

    net: int
    not_priced: tuple[tuple[str, int], ...]
    gross: int

    @property
    def unpriced(self) -> int:
        return sum(n for _why, n in self.not_priced)

    @property
    def all_net(self) -> bool:
        return self.net > 0 and not (self.unpriced or self.gross)


def basis_of(sess: Session, imp: m.Import | None, rows: list[m.Trip]) -> Basis:
    """Read from what the import stored, the figures the page prints: never his charges file
    read on another page, which changes no stored net. An import stored before trip charges
    were kept counts as its file says."""
    if imp is None or not rows:
        return Basis(0, (), 0)
    stored: dict[int, str] = {}
    whys: dict[int, set[str | None]] = {}
    for trip_row_id, source, component in sess.execute(
        select(m.TripCharge.trip_row_id, m.TripCharge.source, m.TripCharge.component).where(
            m.TripCharge.import_id == imp.id, m.TripCharge.trip_row_id.in_([r.id for r in rows])
        )
    ):
        stored[trip_row_id] = source
        if source == "not_priced":
            whys.setdefault(trip_row_id, set()).add(component)
    old = "tradebook" if imp.fees_available else "none"
    trades: dict[object, set[str]] = {}
    trade_whys: dict[object, set[str | None]] = {}
    for row in rows:
        key = row.position_id or row.id
        trades.setdefault(key, set()).add(stored.get(row.id, old))
        trade_whys.setdefault(key, set()).update(whys.get(row.id, set()))
    net = gross = 0
    unpriced: dict[str, int] = {}
    for trade, sources in trades.items():
        if "none" in sources:
            gross += 1
        elif "not_priced" in sources:
            why = _first(trade_whys[trade])
            unpriced[why] = unpriced.get(why, 0) + 1
        else:
            net += 1
    return Basis(net, _in_order(unpriced), gross)


def calculated_total(sess: Session, imp: m.Import) -> Decimal:
    """What we worked out across the import's trades; a not-priced trade adds nothing."""
    return sum(sess.scalars(select(m.Trip.fees).where(m.Trip.import_id == imp.id)), Decimal(0))


def build(sess: Session, trader: m.Trader, imp: m.Import) -> ChargesView | None:
    """The line's figures. None when nothing applies, and then no page changes."""
    if imp.fees_available:
        return None  # the tradebook carries its own charges
    if cols.is_confirmed(imp.adapter_id):
        # Read from the columns he confirmed: before charges until a checked reader reads
        # his broker's file, so a charges file kept from an earlier record is not put here.
        return None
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
