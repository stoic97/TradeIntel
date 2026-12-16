"""The contract a hand-built trip of a lot-by-expiry instrument would have come from [TICKET-966].

A NIFTY lot is read from the expiry of the contract (profile ``lot_rule: by_expiry``), and a
trip stores no expiry: it is read back from the raw Dhan row the import kept. A real upload
keeps that row; a test that inserts ``m.Trip`` by hand has none, so no expiry can be read and
the lot is a named miss (``LotSizeNotReady``). ``give_trips_their_contracts`` writes, for each
such trip, the opening row a real upload would have kept, with an expiry its trading day's lot
entry covers, so the trip's lot is read from the same rule production uses.
"""

from __future__ import annotations

from datetime import date, timedelta, timezone
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from services.production.ctr.profiles import registry as reg
from services.production.db import models as m
from services.production.mirror import loader

IST = timezone(timedelta(hours=5, minutes=30))
_MONTHS = ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC")
_WEEK = timedelta(days=7)
_YEAR = timedelta(days=365)


def by_expiry_profile(exchange: str, symbol: str) -> reg.InstrumentProfile | None:
    """The profile for this instrument if its lot is keyed on expiry, else None."""
    profile = reg.load_all(loader.PROFILE_DIR).get((exchange, symbol))
    return profile if profile is not None and profile.lot_rule == reg.BY_EXPIRY else None


def expiry_for(profile: reg.InstrumentProfile, day: date) -> date:
    """An expiry, a week or more after ``day``, that only ``day``'s own lot entry covers.

    An expiry two entries cover (weekly and monthly contracts across a change) needs a cycle a
    Dhan row never names, so its lot is a named miss; the helper steps past such days.
    """
    live = [
        ls
        for ls in profile.lot_sizes
        if ls.from_day <= day and (ls.until_day is None or day <= ls.until_day)
    ]
    if not live:
        raise ValueError(f"{profile.symbol}: no lot entry is live on {day}")
    # An entry for one named contract (the January 2025 monthly) is not a day's series.
    series = [ls for ls in live if ls.expiries_from != ls.expiries_until] or live
    entry = series[-1]
    expiry = max(day + _WEEK, entry.expiries_from)
    last = entry.expiries_until or expiry + _YEAR
    while expiry <= last:
        if [ls for ls in profile.lot_sizes if not ls.rules_out(expiry)] == [entry]:
            return expiry
        expiry += timedelta(days=1)
    raise ValueError(f"{profile.symbol}: no expiry only the {entry.units} entry covers after {day}")


def expiry_text(exchange: str, symbol: str, day: date) -> str:
    """The ``DD MON`` a Dhan row names for a contract such a trade on ``day`` would be in."""
    profile = by_expiry_profile(exchange, symbol)
    if profile is None:
        raise ValueError(f"{exchange}:{symbol} has no lot keyed on expiry")
    expiry = expiry_for(profile, day)
    return f"{expiry.day:02d} {_MONTHS[expiry.month - 1]}"


def raw_opening_row(trip: m.Trip, profile: reg.InstrumentProfile) -> str:
    """The Dhan tradebook row ``trip`` was opened by: its contract, instant and quantity."""
    local = trip.entry_ts.astimezone(IST)
    when = expiry_text(trip.exchange, trip.symbol, date.fromisoformat(trip.trading_day))
    kind = "CALL" if trip.option_type == "CE" else "PUT"
    name = f"{trip.symbol} {when} {int(trip.strike)} {kind}"
    price = Decimal(trip.entry_price)
    value = price * trip.quantity
    return (
        f"{local:%Y-%m-%d},{local:%H:%M:%S},{name},BUY,INTRADAY,{trip.exchange},Derivative,"
        f"{trip.quantity},{price:.2f},{value:.2f},Traded"
    )


def give_trips_their_contracts(sess: Session, imp: m.Import) -> int:
    """Add the opening row for every hand-built trip of ``imp`` whose lot is keyed on expiry.

    Call after the trips are added. Returns how many rows were written. Trips of an instrument
    whose lot is not keyed on expiry are left alone: they need no contract.
    """
    sess.flush()
    next_no = (
        sess.scalar(select(func.max(m.ImportRow.row_no)).where(m.ImportRow.import_id == imp.id))
        or 0
    ) + 1
    trips = sess.scalars(
        select(m.Trip).where(m.Trip.import_id == imp.id).order_by(m.Trip.entry_ts, m.Trip.trip_id)
    ).all()
    written = 0
    for trip in trips:
        profile = by_expiry_profile(trip.exchange, trip.symbol)
        if profile is None or trip.option_type is None:
            continue
        sess.add(
            m.ImportRow(
                import_id=imp.id,
                row_no=next_no + written,
                status="PARSED",
                raw_text=raw_opening_row(trip, profile),
            )
        )
        written += 1
    sess.flush()
    return written
