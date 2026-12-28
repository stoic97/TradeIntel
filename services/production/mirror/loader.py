"""Load a trader's trips out of the database and into the metric functions' shape.

The metrics know nothing about SQLAlchemy and the database knows nothing about
Appendix A. This is the one place the two meet.

Trips come from the trader's **current** import versions only: a superseded import
is history, not his record, and showing both would double-count a re-upload.
"""

from __future__ import annotations

import hashlib
from dataclasses import replace
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import cast

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from services.production.accounts import day_limit as dl
from services.production.accounts import risk_budget as rb
from services.production.ctr import reconstruct as rc
from services.production.ctr.adapters import units
from services.production.ctr.intake import confirmed as cf
from services.production.ctr.intake import outcomes
from services.production.ctr.profiles import registry as profiles
from services.production.db import models as m
from services.production.mirror.metrics import LOT_IN_UNITS, Leg, TradeLine, Trip
from services.shared.schemas import scope_v1 as s

PROFILE_DIR = Path(__file__).resolve().parents[1] / "ctr" / "profiles"


class UnknownAdapter(Exception):
    """An import read by an adapter this code no longer carries."""


class MisdeclaredQuantityUnit(Exception):
    """A quantity that cannot be whole lots under the declared unit.

    ``instrument`` is the symbol it was raised on, so a page can name it without ever
    reading the message, which carries the quantity, the date and the lot size.
    """

    def __init__(self, message: str, *, instrument: str | None = None):
        super().__init__(message)
        self.instrument = instrument


class LotDataFault(MisdeclaredQuantityUnit):
    """Scope's own lot data cannot size this trade: no lot size in force on its date, a lot
    size of zero or less, or a contract the profile cannot name a lot for.

    His quantity is not the problem, so a page must not say it is. This is the one place the
    loader tells it apart from a quantity that is not a whole number of lots, which stays a
    plain :class:`MisdeclaredQuantityUnit`. It is a subclass so every place that already
    answers the parent answers this too; ``instrument`` names the symbol as before.
    """


class LotSizeNotReady(LotDataFault, profiles.UnknownInstrument):
    """A contract whose lot size the profile cannot name (a named miss).

    It is both a lot-data fault and a gap in the instrument's profile, so every place
    that already answers either one (the "not ready yet" page, an upload that writes no
    Journal rather than failing) answers this the same way. No new path is added.
    """

    def __init__(
        self, message: str, miss: profiles.LotMiss, *, instrument: str | None = None
    ) -> None:
        super().__init__(message, instrument=instrument)
        self.miss = miss


def _number_in_force(
    trading_day: str, declarations: list[m.RiskBudgetDeclaration]
) -> Decimal | None:
    """His number on this day in rupees, a percentage converted; none before its date."""
    return rb.rupees(rb.in_force(declarations, trading_day))


def _measured_against(
    row: m.Trip, trading_day: str, declarations: list[m.RiskBudgetDeclaration]
) -> s.RiskUnitSourceV1:
    """Which denominator this trip is counted under, decided as it is read.

    The row carries what was knowable when the file was imported. The declared
    budget usually is not: PRD section 4 asks for it after the import, and trips
    are insert-only, so a trip written before the question was answered would
    report `premium_paid` forever. The first walkthrough showed exactly that --
    forty trades against premium paid, none against the budget, with a declaration
    covering every one of them.

    PRD 5.5 puts the declared budget first in the hierarchy, so it wins here too,
    over a stop and over the premium.
    """
    if _number_in_force(trading_day, declarations) is not None:
        return s.RiskUnitSourceV1.DECLARED_BUDGET
    return row.risk_unit_source


LOT_FROM_CONTRACT = "contract"
LOT_FROM_TRADING_DAY = "trading_day"


def lots_for(
    quantity: int,
    profile: profiles.InstrumentProfile,
    quantity_unit: str,
    on: date | None = None,
    expiry: date | None = None,
    cycle: str | None = None,
) -> int:
    """The trader's size in lots (see :func:`lots_and_how_read`, which also says how it was
    read)."""
    return lots_and_how_read(quantity, profile, quantity_unit, on, expiry, cycle)[0]


def lots_and_how_read(
    quantity: int,
    profile: profiles.InstrumentProfile,
    quantity_unit: str,
    on: date | None = None,
    expiry: date | None = None,
    cycle: str | None = None,
) -> tuple[int, str]:
    """The trader's size in lots, from the count his broker exported.

    Appendix A defines lots as "quantity in the instrument profile's lot unit", and
    the export's column is named "Quantity/Lot" -- which of the two it holds is not
    among the facts verified against real rows, so it is declared in the file map
    (TD-029) rather than assumed here.

    A count that is not a whole number of lots is refused. It means the declared
    unit is wrong, and the alternative is printing a trader a fractional lot he
    cannot have held.

    Lot sizes change, and at a changeover two are live at once for different
    expiries, so the profile may carry dated sizes and ``on`` picks the ones in
    force that day. The largest one that divides the quantity wins; with no date,
    or no history, the current size is the only candidate.

    A lot size is really the expiry's, so where the profile states which expiries a
    size covers, the sizes that cover this ``expiry`` go first. That settles a tie and
    nothing else: with no readable expiry, no stated boundary, or a quantity only
    another live size divides, the answer is the one the date alone gives.

    A profile keyed ``by_expiry`` has no such tie to settle: the contract's expiry names
    its lot, and ``cycle`` (weekly or monthly) is read only where two lots cover one
    expiry. Where the profile cannot name the lot the answer is a named miss
    (:class:`LotSizeNotReady`), never the nearest or the largest size.

    The second part of the answer says how the size was found: ``contract`` for every size
    read from the quantity unit, the contract's expiry or the profile's dated sizes, and
    ``trading_day`` only where a ``by_expiry`` profile had no readable expiry and exactly one
    lot could be alive that day, so the day alone named it.
    """
    if quantity_unit == "lots":
        return quantity, LOT_FROM_CONTRACT
    if profile.lot_rule == profiles.BY_EXPIRY:
        return _lots_by_contract(quantity, profile, on, expiry, cycle)
    candidates = profile.lot_sizes_on(on)
    if not candidates:
        raise LotDataFault(
            f"{profile.exchange}:{profile.symbol} has no lot size in force on {on}",
            instrument=profile.symbol,
        )
    covering = profile.lot_sizes_for_expiry(on, expiry) if expiry is not None else ()
    for lot_size in (*covering, *candidates):
        if lot_size <= 0:
            raise LotDataFault(
                f"{profile.exchange}:{profile.symbol} has a lot size of {lot_size}",
                instrument=profile.symbol,
            )
        lots, remainder = divmod(Decimal(quantity), lot_size)
        if remainder == 0:
            return int(lots), LOT_FROM_CONTRACT
    sizes = ", ".join(str(c) for c in candidates)
    raise MisdeclaredQuantityUnit(
        f"{quantity} units of {profile.exchange}:{profile.symbol} is not a whole "
        f"number of lots at any lot size in force"
        f"{f' on {on}' if on else ''} ({sizes}) -- not a position anyone can "
        "hold, so either the declared quantity unit or the profile's lot history is wrong",
        instrument=profile.symbol,
    )


def _lots_by_contract(
    quantity: int,
    profile: profiles.InstrumentProfile,
    on: date | None,
    expiry: date | None,
    cycle: str | None,
) -> tuple[int, str]:
    found = profile.lot_for_contract(expiry, on, cycle)
    how = LOT_FROM_CONTRACT
    if (
        isinstance(found, profiles.LotMiss)
        and found.reason == profiles.MISS_EXPIRY_UNREADABLE
        and on is not None
    ):
        # No expiry to read: the day names the lot only when one lot can be alive on it. Any
        # other answer leaves today's miss, so a switch window stays as it was.
        by_day = profile.lot_for_trading_day(on)
        if isinstance(by_day, profiles.LotFound):
            found, how = by_day, LOT_FROM_TRADING_DAY
    if isinstance(found, profiles.LotMiss):
        raise LotSizeNotReady(
            f"{profile.exchange}:{profile.symbol}: {found.detail}",
            found,
            instrument=profile.symbol,
        )
    lots, remainder = divmod(Decimal(quantity), found.units)
    if remainder != 0:
        raise MisdeclaredQuantityUnit(
            f"{quantity} units of {profile.exchange}:{profile.symbol} is not a whole number "
            "of lots at the lot size of the contract"
            f"{f' expiring {expiry:%d %b %Y}' if expiry else ''}"
            " -- not a position anyone can hold, so either the declared quantity unit or the "
            "profile's lot history is wrong",
            instrument=profile.symbol,
        )
    return int(lots), how


def _two_sizes_divide(quantity: int, profile: profiles.InstrumentProfile, on: date) -> bool:
    """A tie the date cannot settle. With one divisor, the expiry would change nothing."""
    return sum(Decimal(quantity) % size == 0 for size in profile.lot_sizes_on(on)) > 1


def _leg_label(leg: m.Trip) -> str:
    side = "Bought" if leg.direction == "LONG" else "Sold"
    return f"{side} {leg.strike:f} {leg.option_type}"


def _line(leg: m.Trip) -> TradeLine:
    # a stored trip came from a checked round trip, which always has a symbol and segment
    return TradeLine(
        symbol=cast(str, leg.symbol),
        segment=cast(str, leg.segment),
        side="Buy" if leg.direction == "LONG" else "Sell",
        quantity=leg.quantity,
        entry_price=leg.entry_price,
        exit_price=leg.exit_price,
        net=leg.net,
        strike=leg.strike,
        option_type=leg.option_type,
        entry_ts=leg.entry_ts,
    )


def expiry_key(line: TradeLine) -> tuple:
    """What ties a leg to the fill that opened it: the contract's name and that instant."""
    return (line.symbol, line.strike, line.option_type, line.entry_ts)


_EXPIRIES: dict[tuple[str, str, str], dict[tuple, date | None]] = {}
"""The last few parses ``expiries_for`` made, by reader and the rows' own text."""
_EXPIRIES_KEPT = 16


def expiries_for(sess: Session, imp: m.Import) -> dict[tuple, date | None]:
    """Each opening fill's expiry, read from the rows the import kept (TICKET-822).

    A trip row does not store its expiry and trip rows are insert-only, so a column would
    leave every import already made without one. The raw row has it, for every import, so
    this reads it there and needs no migration. Only the trade list and a size the date
    cannot settle ask: parsing a whole file on each page would be waste.

    The same contract at the same instant under two expiries cannot be told apart, so it
    has no expiry here rather than a guessed one.
    """
    adapter = cf.reader_of(sess, imp)
    if adapter is None:
        return {}
    raw = sess.scalars(
        select(m.ImportRow.raw_text)
        .where(m.ImportRow.import_id == imp.id, m.ImportRow.status == "PARSED")
        .order_by(m.ImportRow.row_no)
    ).all()
    header = ",".join(adapter.header)
    # The same rows under the same reader always give the same expiries, so a page that asks
    # again (Home does, on every visit) reads them from the last parse of those very rows.
    key = (type(adapter).__name__, header, hashlib.sha256("\n".join(raw).encode()).hexdigest())
    hit = _EXPIRIES.get(key)
    if hit is not None:
        return dict(hit)
    parsed = adapter.parse([header, *raw], trader_id="expiry", raw_hash="0" * 64)  # read, not kept
    expiries: dict[tuple, date | None] = {}
    for fill in parsed.fills:
        if fill.expiry is None:
            continue
        kind = fill.option_type.value if fill.option_type else None
        at = (fill.symbol, fill.strike, kind, fill.ts)
        expiries[at] = fill.expiry if expiries.get(at, fill.expiry) == fill.expiry else None
    if len(_EXPIRIES) >= _EXPIRIES_KEPT:
        _EXPIRIES.pop(next(iter(_EXPIRIES)))
    _EXPIRIES[key] = expiries
    return dict(expiries)


def open_entries_for(sess: Session, imp: m.Import) -> list[tuple[str, datetime]]:
    """The day and the moment each position still open at the end of the file was entered
    (TICKET-974), in the instrument's zone, as a trip's own are.

    A stored open position keeps no time, and rows are insert-only, so a column would leave
    every import already made without one. The kept raw rows have it, so this reads it there
    as ``expiries_for`` does and needs no migration. An import with no open position never
    parses. A position whose instrument has no profile has no zone to say its day in, so it
    is left out here rather than given a guessed one.
    """
    if (
        sess.scalars(
            select(m.OpenPosition.id).where(m.OpenPosition.import_id == imp.id).limit(1)
        ).first()
        is None
    ):
        return []
    adapter = cf.reader_of(sess, imp)
    if adapter is None:
        return []
    raw = sess.scalars(
        select(m.ImportRow.raw_text)
        .where(m.ImportRow.import_id == imp.id, m.ImportRow.status == "PARSED")
        .order_by(m.ImportRow.row_no)
    ).all()
    parsed = adapter.parse([",".join(adapter.header), *raw], trader_id="open", raw_hash="0" * 64)
    result = rc.reconstruct(parsed.fills, fees_available=parsed.fees_available, short_options=True)
    fill_of = {f.fill_id: f for f in parsed.fills}
    profile_map = profiles.load_all(PROFILE_DIR)
    entries: list[tuple[str, datetime]] = []
    # An option held to expiry was entered that day too, settled or not: read here without the
    # closes, it is held unsettled rather than open, and its entry counts the same.
    still_on: list[rc.OpenPosition | rc.HeldToExpiry] = [*result.open_positions]
    for position in [*still_on, *result.held_unsettled]:
        fill = fill_of[position.fill_ids[0]]
        profile = profiles.lookup(profile_map, fill.exchange, fill.symbol, fill.segment)
        if profile is None:
            continue
        entered = position.opened_at.astimezone(profile.timezone())
        entries.append((entered.date().isoformat(), entered))
    return entries


def first_entries(
    trips: list[Trip], open_entries: list[tuple[str, datetime]]
) -> dict[str, datetime]:
    """Each trading day's first entry: the earliest entry of anything entered that day, a
    position still open included (TICKET-974). Trips are read in (entry_ts, trip_id) order, so
    the answer is the same whichever of two trips at one moment came first."""
    first: dict[str, datetime] = {}
    for t in sorted(trips, key=lambda t: (t.entry_ts, t.trip_id)):
        first.setdefault(t.trading_day, t.entry_ts)
    for day, entered in open_entries:
        if day not in first or entered < first[day]:
            first[day] = entered
    return first


def current_import(sess: Session, trader: m.Trader) -> m.Import | None:
    """The most recent import that actually has trips.

    Asks for the trips rather than trusting the ``trips_reconstructed`` counter on
    the import row: the counter is a convenience for the review page, and a figure
    the trader reads should never depend on two things agreeing. A rejected import
    has no trips and is skipped by the same condition.
    """
    return sess.scalars(
        select(m.Import)
        .join(m.Trip, m.Trip.import_id == m.Import.id)
        .where(m.Import.trader_id == trader.id)
        .order_by(m.Import.id.desc())
        .limit(1)
    ).first()


def upload_number(sess: Session, trader: m.Trader, imp: m.Import) -> int:
    """How many of his own uploads, this one included, have trips: "Upload 3" is his third.

    Counted from his imports only, so another trader's uploads never move it (the import id
    is the site's, one sequence for everyone). Counted by the files he sent, not by readings:
    a file read again, or sent again to make it his record, is not another upload."""
    return (
        sess.scalar(
            select(func.count(func.distinct(m.Import.raw_file_id)))
            .join(m.Trip, m.Trip.import_id == m.Import.id)
            .where(m.Import.trader_id == trader.id, m.Import.id <= imp.id)
        )
        or 1
    )


def first_trading_day(sess: Session, trader: m.Trader) -> str | None:
    """The first day of his current history, as the import stored it (the instrument's own day).

    None with nothing uploaded, or when the first trade's instrument has no profile:
    the Mirror refuses and says why, and this caller only needs a starting date.
    """
    imp = current_import(sess, trader)
    if imp is None:
        return None
    # current_import only returns an import that has trips, so there is a first row
    row = cast(
        m.Trip,
        sess.scalars(
            select(m.Trip).where(m.Trip.import_id == imp.id).order_by(m.Trip.entry_ts).limit(1)
        ).first(),
    )
    profile = profiles.lookup(
        profiles.load_all(PROFILE_DIR),
        cast(str, row.exchange),  # a stored trip always has its exchange, symbol and segment
        cast(str, row.symbol),
        cast(str, row.segment),
    )
    if profile is None:
        return None
    return row.trading_day


def _premium(legs: list[m.Trip]) -> Decimal | None:
    """What one bought option cost. A spread's cost isn't a premium, a sold option took money
    in, and shares have none, so only a single bought option has one."""
    if len(legs) != 1:
        return None
    row = legs[0]
    if row.segment != "OPT" or row.direction != "LONG" or not row.entry_price or not row.quantity:
        return None
    return row.entry_price * row.quantity


def load_for(
    sess: Session, trader: m.Trader, imp: m.Import | None = None, *, current: bool = True
) -> tuple[list[Trip], m.Import | None]:
    """His trips and the import that produced them, for the lineage stamp.

    The current import unless one is named: an earlier reading is read the same way, so
    the figures it gave can be set beside today's. ``current=False`` reads a record that is not
    the page's own (an earlier reading, another broker's): its unit is then not made the page's.
    """
    imp = imp or current_import(sess, trader)
    if imp is None:
        return [], None
    # What a line of this record counts, current from here on, so every count a page builds
    # says its noun (ctr.adapters.units): trades, or contract-days.
    if current:
        units.use(outcomes.unit_of(imp))
    rows = sess.scalars(
        select(m.Trip).where(m.Trip.import_id == imp.id).order_by(m.Trip.entry_ts)
    ).all()

    # Timestamps are stored in UTC, which is right: a stored instant must be
    # unambiguous (ctr_v1 section 4.3). But every figure a trader reads is about HIS
    # day -- the hour he opened a trade, the day it belongs to -- so they are
    # converted here, once, as the trips enter the metric layer. Converting later,
    # in a template, would let the hour buckets and the displayed times disagree:
    # that is exactly how the clock section first reported hours 03 to 06 for a day
    # that ran 09 to 12 (TD-026).
    profile_map = profiles.load_all(PROFILE_DIR)

    def zone_for(row: m.Trip):
        """The instrument's own timezone. A missing one is refused, not guessed.

        Falling back to UTC here would be the silent default PRD section 9 forbids,
        wearing different clothes: every time on the page would be wrong by the
        instrument's offset and nothing would say so. A contract with no profile of its own
        (a stock option) keeps its exchange's clock, which every profile on that exchange
        states; its size is then in units. An exchange Scope has no clock for is refused.
        """
        profile = profile_for(row)
        if profile is not None:
            return profile.timezone()
        zone = profiles.exchange_timezone(profile_map, cast(str, row.exchange))
        if zone is None:
            raise profiles.UnknownInstrument(
                f"no instrument profile for {row.exchange}:{row.symbol} -- the "
                "Mirror cannot show a time or a trading day without one"
            )
        return zone

    def profile_for(row: m.Trip) -> profiles.InstrumentProfile | None:
        # a stored trip always has its exchange, symbol and segment (a checked round trip)
        return profiles.lookup(
            profile_map, cast(str, row.exchange), cast(str, row.symbol), cast(str, row.segment)
        )

    quantity_unit = "lots"
    if imp is not None:
        adapter = cf.reader_of(sess, imp)
        if adapter is None:
            raise UnknownAdapter(
                f"import {imp.id} was read with {imp.adapter_id!r}, which this "
                "code no longer has a file map for, so the size figures cannot "
                "be read in a known unit (TD-027)"
            )
        quantity_unit = adapter.file_map().quantity_unit

    declarations = rb.for_trader(sess, trader)
    day_limits = dl.for_trader(sess, trader)

    read_expiries: dict[tuple, date | None] | None = None

    def lots_of(leg: m.Trip, day: date) -> tuple[int, str]:
        """A leg's size and how it was found, reading the raw file only when its contract's
        expiry can decide it. Where no lot is known for the contract (no profile of its own,
        or a gap in Scope's lot data) it is its quantity in units, never an error."""
        nonlocal read_expiries
        quantity = leg.quantity or 1
        profile = profile_for(leg)
        if profile is None:
            # A broker that counts lots has said the size in lots already.
            return (
                (quantity, LOT_FROM_CONTRACT)
                if quantity_unit == "lots"
                else (quantity, LOT_IN_UNITS)
            )
        expiry = None
        # Weekly or monthly is not carried past parsing, so no cycle is passed here: inside
        # an overlap window the profile answers with a named miss.
        by_contract = profile.lot_rule == profiles.BY_EXPIRY and quantity_unit != "lots"
        if by_contract or (
            profile.states_expiries_on(day) and _two_sizes_divide(quantity, profile, day)
        ):
            if read_expiries is None:
                read_expiries = expiries_for(sess, imp)
            expiry = read_expiries.get(expiry_key(_line(leg)))
        try:
            return lots_and_how_read(quantity, profile, quantity_unit, on=day, expiry=expiry)
        except LotDataFault:
            # Our lot data cannot name this contract's lot: its size is said in units.
            return quantity, LOT_IN_UNITS

    # A position is one decision, so the record reads it as one trade: its legs added up,
    # first in to last out (Annex H section 3). Rows arrive in entry order.
    positions: dict[object, list[m.Trip]] = {}
    for row in rows:
        positions.setdefault(row.position_id or row.id, []).append(row)

    trips = []
    for legs in positions.values():
        first = legs[0]
        zone = zone_for(first)
        # The day the import stored: one rule decides it (pipeline._trading_day), never re-derived
        # here.
        trading_day = first.trading_day
        sized = [lots_of(leg, date.fromisoformat(trading_day)) for leg in legs]
        # One leg whose lot is not known sizes the whole position in units.
        in_units = any(how == LOT_IN_UNITS for _, how in sized)
        profile = profile_for(first)
        # a stored trip always has both times (a checked round trip)
        entry_ts = min(cast(datetime, leg.entry_ts) for leg in legs)
        exit_ts = max(cast(datetime, leg.exit_ts) for leg in legs)
        trips.append(
            Trip(
                trip_id=first.position_id or first.trip_id,
                symbol=cast(str, first.symbol),
                trading_day=trading_day,
                entry_ts=entry_ts.astimezone(zone),
                exit_ts=exit_ts.astimezone(zone),
                holding_seconds=int((exit_ts - entry_ts).total_seconds()),
                net=sum((leg.net for leg in legs), Decimal(0)),
                gross=sum((leg.gross for leg in legs), Decimal(0)),
                lots=0 if in_units else max(lots for lots, _ in sized),
                lot_read=LOT_IN_UNITS
                if in_units
                else LOT_FROM_TRADING_DAY
                if any(how == LOT_FROM_TRADING_DAY for _, how in sized)
                else LOT_FROM_CONTRACT,
                units=max(leg.quantity or 1 for leg in legs) if in_units else None,
                risk_unit_source=_measured_against(first, trading_day, declarations),
                is_option=first.segment == "OPT",
                legs=tuple(Leg(_leg_label(leg), leg.net) for leg in legs) if len(legs) > 1 else (),
                lines=tuple(_line(leg) for leg in legs),
                uncapped=any(leg.uncapped for leg in legs),
                premium=_premium(legs),
                point_value=profile.currency_per_point if profile is not None else None,
                held_to_expiry=any(leg.held_to_expiry for leg in legs),
            )
        )
    # A day's first entry is the earliest entry of anything entered that day, counted or not,
    # a position still open at the end of the file included (TICKET-974).
    first_entry = first_entries(trips, open_entries_for(sess, imp) if day_limits else [])
    # Read off each trip's own day, so it holds for whatever trips were built above.
    return [
        replace(
            t,
            number_in_force=_number_in_force(t.trading_day, declarations),
            day_limit=dl.rupees(dl.in_force(day_limits, t.trading_day, first_entry[t.trading_day])),
        )
        for t in trips
    ], imp
