"""Where the money went: from what his trades made, through each charge, to what he kept
(TICKET-995).

Read back from what the import stored (``trip_charge``), never worked out again here. Which
step a trade's charges sit in depends on where they came from:

* **calculated** (912's rate table): each component its own step, named as a contract note
  writes it.
* **tradebook** (his file carried them): one step, "Charges in your tradebook".
* **his broker's own, from the file he uploaded or his connection** (Dhan's Global
  Transactions, ``record.own_charges``): one step, "Dhan's own charges, from your file" (or
  "from your connection"), the broker named from the record.
* **his charges file**: one step, "Charges from your charges file". Where his own file covers
  a day (828, read on the page), its day total outranks anything else for that day and is
  shared across the day's trades with ``compute.share_day``, so a day sums to his figure.
  A trade the import shared his total onto (``statement``) is in the same step.
* **not_priced** (before the rate table starts) and **none**: no charge of their own, so no
  step. Money figures count every closed trade (definitions §1), so they are in Before and After
  charges with nothing taken off, and the page says how many they are (``left_out``).

An import stored before this ticket has no ``trip_charge`` rows: it reads as tradebook where
the file carried charges, otherwise as none, and the charges file then applies to the days it
covers. Reading the file again stores the rows.

Everything is Decimal. Before charges less the steps is after charges, exactly; rounding is for
display only.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from decimal import Decimal
from typing import cast

from sqlalchemy import select
from sqlalchemy.orm import Session

from services.production.charges import compute
from services.production.charges import record as statement_record
from services.production.db import models as m
from services.production.mirror import metrics as mx

ZERO = Decimal(0)

NAMES = {
    "BROKERAGE": "Brokerage",
    "STT": "STT",
    "CTT": "CTT",
    "EXCHANGE": "Exchange transaction charges",
    "SEBI": "SEBI fee",
    "STAMP": "Stamp duty",
    "GST": "GST",
    "IPFT": "IPFT (investor protection fund charge)",
    "tradebook": "Charges in your tradebook",
    "file": "Charges from your charges file",
}
"""Each step's name, as a contract note writes it."""

OWN_NAMES = {
    "file": "{broker}'s own charges, from your file",
    "connection": "{broker}'s own charges, from your connection",
}
"""His broker's own charges, by where the record says they came from (``record.own_charges``).
New words, for D9 on the ticket. With ``NAMES``, the one table every charges label is read from."""


def own_name(broker: str, via: str) -> str:
    """The step name of his broker's own charges, from his file or his connection."""
    return OWN_NAMES[via].format(broker=broker)


LEFT_OUT = frozenset({"not_priced", "none"})


@dataclass(frozen=True)
class TripCharge:
    """One trade's charges as stored: by position, the way the report reads a trade."""

    trip_id: str  # as the report's Trip names it (a position's id, or the leg's)
    trading_day: str
    gross: Decimal
    source: str  # calculated, tradebook, file, or a left-out source
    components: dict[str, Decimal] = field(default_factory=dict)
    own_label: str | None = None
    """The "own" step's name, his broker's own charges, where it has one (``own_name``)."""
    why: str | None = None
    """Why the rate table can't price a left-out trade, as the pricing step stored it
    (``compute.WHY`` or ``record.UNSAID``); None where nothing gave it any charge."""

    @property
    def total(self) -> Decimal:
        return sum(self.components.values(), ZERO)


@dataclass(frozen=True)
class NoCharge:
    """The trades with no calculated charge: those the rate table can't price, by reason in the
    order the pages say them, and those nothing gave any charge."""

    not_priced: tuple[tuple[str, int], ...]
    none: int

    @property
    def total(self) -> int:
        return sum(n for _why, n in self.not_priced) + self.none


def no_charge(entries: Iterable[TripCharge], trips: list[mx.Trip] | None = None) -> NoCharge:
    """How many trades have no calculated charge, over the trades shown (every trade of the
    import where ``trips`` is None). The one count: the charges page, Home's See before charges
    and every line on what the rate table leaves out read it. A trade is its
    position's legs together, as every money figure reads it, never a leg on its own."""
    entries = list(entries)
    shown = {e.trip_id for e in entries} if trips is None else {t.trip_id for t in trips}
    whys: dict[str, int] = {}
    none = 0
    for e in entries:
        if e.trip_id not in shown or e.source not in LEFT_OUT:
            continue
        if e.why is None:
            none += 1
        else:
            whys[e.why] = whys.get(e.why, 0) + 1
    return NoCharge(statement_record.in_order(whys), none)


@dataclass(frozen=True)
class Step:
    key: str
    name: str
    amount: Decimal
    trip_ids: frozenset[str]


@dataclass(frozen=True)
class Waterfall:
    before: Decimal
    steps: tuple[Step, ...]
    after: Decimal
    included: tuple[str, ...]  # one id per charged trade, a repeated identical trade twice
    left_out: int
    """Trades with no charge of their own: in Before and After charges, in no step."""
    uncharged_gross: Decimal = ZERO
    """Their result, the same before and after charges."""

    @property
    def charges(self) -> Decimal:
        return sum((s.amount for s in self.steps), ZERO)

    @property
    def per_trade(self) -> Decimal | None:
        return self.charges / len(self.included) if self.included else None


EMPTY = Waterfall(ZERO, (), ZERO, (), 0)


def _legs(sess: Session, imp: m.Import) -> dict[object, list[m.Trip]]:
    """The import's trips grouped as the loader groups them: a position's legs are one trade."""
    rows = sess.scalars(select(m.Trip).where(m.Trip.import_id == imp.id).order_by(m.Trip.entry_ts))
    out: dict[object, list[m.Trip]] = {}
    for row in rows:
        out.setdefault(row.position_id or row.id, []).append(row)
    return out


def load(sess: Session, trader: m.Trader, imp: m.Import | None) -> list[TripCharge]:
    """Every trade's charges for this import, by source, read from what was stored."""
    if imp is None:
        return []
    stored: dict[int, list[m.TripCharge]] = {}
    for c in sess.scalars(select(m.TripCharge).where(m.TripCharge.import_id == imp.id)):
        stored.setdefault(c.trip_row_id, []).append(c)
    old = not stored
    via = statement_record.own_charges(sess, imp)
    broker = statement_record.broker_name(imp) if via else None
    own_label = own_name(broker, via) if via and broker else None
    out: list[TripCharge] = []
    for legs in _legs(sess, imp).values():
        first = legs[0]
        sources: set[str] = set()
        parts: dict[str, Decimal] = {}
        whys: set[str | None] = set()
        for leg in legs:
            rows = stored.get(leg.id, [])
            source = (
                ("tradebook" if imp.fees_available else "none")
                if old or not rows
                else rows[0].source
            )
            sources.add(source)
            if source == "not_priced":
                whys.update(r.component for r in rows)
            if source == "calculated":
                for r in rows:
                    # a calculated row is one component with its amount (models.TripCharge)
                    component, amount = cast(str, r.component), cast(Decimal, r.amount)
                    parts[component] = parts.get(component, ZERO) + amount
            elif source in ("tradebook", "statement"):
                key = "tradebook" if source == "tradebook" else "own" if own_label else "file"
                parts[key] = parts.get(key, ZERO) + leg.fees
        why = None
        if sources & LEFT_OUT:
            # One leg nothing charged leaves the trade with none; else the rate table's reason,
            # one for the trade (record.basis_of reads a trade the same way).
            if "none" not in sources:
                why = statement_record.first_reason(whys)
            source, parts = "none", {}
        elif sources == {"calculated"}:
            source = "calculated"
        elif "tradebook" in sources:
            source = "tradebook"
        else:
            source = "file"
        out.append(
            TripCharge(
                trip_id=first.position_id or first.trip_id,
                trading_day=first.trading_day,
                gross=sum((leg.gross for leg in legs), ZERO),
                source=source,
                components=parts,
                own_label=own_label if "own" in parts else None,
                why=why,
            )
        )
    return _his_file(sess, trader, imp, out)


def _his_file(
    sess: Session, trader: m.Trader, imp: m.Import, trips: list[TripCharge]
) -> list[TripCharge]:
    """His own charges file outranks the rest on every day it covers (828)."""
    if imp.fees_available:
        return trips
    stated = statement_record.statement_days(sess, trader)
    if not stated:
        return trips
    out = list(trips)
    days: dict[str, list[int]] = {}
    for i, t in enumerate(trips):
        if t.trading_day in stated:
            days.setdefault(t.trading_day, []).append(i)
    for day, at in days.items():
        ours = [trips[i].total if trips[i].source == "calculated" else None for i in at]
        for i, share in zip(at, compute.share_day(stated[day], ours), strict=True):
            t = trips[i]
            out[i] = TripCharge(t.trip_id, t.trading_day, t.gross, "file", {"file": share})
    return out


def build(entries: Iterable[TripCharge], trips: list[mx.Trip] | None) -> Waterfall:
    """The waterfall over the trades shown (the report filter's), largest step first; over every
    trade of the import where ``trips`` is None."""
    entries = list(entries)
    shown = {e.trip_id for e in entries} if trips is None else {t.trip_id for t in trips}
    mine = [e for e in entries if e.trip_id in shown]
    kept = [e for e in mine if e.source not in LEFT_OUT]
    left_out = no_charge(mine).total  # the one count of the trades with no calculated charge
    if not kept:
        return Waterfall(ZERO, (), ZERO, (), left_out)
    totals: dict[str, Decimal] = {}
    charged: dict[str, set[str]] = {}
    names = dict(NAMES)
    for e in kept:
        if e.own_label:
            names["own"] = e.own_label
        for key, amount in e.components.items():
            totals[key] = totals.get(key, ZERO) + amount
            if amount:
                charged.setdefault(key, set()).add(e.trip_id)
    steps = tuple(
        sorted(
            (Step(k, names.get(k, k), a, frozenset(charged.get(k, ()))) for k, a in totals.items()),
            key=lambda s: (-s.amount, s.name),
        )
    )
    # Every closed trade shown, the ones with no charge included: each trade's gross less its
    # charges, added up where every whole-period result is (``mx.period_result``), so After
    # charges is Home's Net P&L and Scope's result. Before charges less the steps, exactly.
    uncharged = [e for e in mine if e.source in LEFT_OUT]
    return Waterfall(
        before=sum((e.gross for e in mine), ZERO),
        steps=steps,
        after=mx.period_result(e.gross - (ZERO if e.source in LEFT_OUT else e.total) for e in mine),
        included=tuple(e.trip_id for e in kept),
        left_out=left_out,
        uncharged_gross=sum((e.gross for e in uncharged), ZERO),
    )
