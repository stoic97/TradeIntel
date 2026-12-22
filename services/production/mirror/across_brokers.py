"""One review across every broker he has: the record that spans his brokers.

The definitions are the founder's ruling, written into docs/product/definitions_v1.md section 18:
a day is one IST trading day across all his brokers, and its result is the sum of each broker's
net for that day. The day, the whole and the books read each broker's same-day trades, as that
broker's own review reads them, and the positions held past the day are said on their own line.
Each trip keeps the charges its own broker's rate table gave it when that broker's record was
read, so combining never works charges out again and never mixes two brokers' rates. Every book
is named by its broker, "{broker} · {book}".

Each broker's own review stays as it is. This module only reads trips each broker's own record
already holds and puts them side by side; it changes none of them and none of the figures a
single broker's review shows. The day rule is the Mirror's own (``metrics.daily_series``), so a
combined day is worked out the same way as any other.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from decimal import Decimal

from services.production.mirror import metrics as mx

ALL_BROKERS = "All my brokers"
"""The Manage menu's entry for the combined review. D9-signed on the ticket."""

SEPARATOR = " · "


def book_name(broker: str, book: str) -> str:
    """A book named by its broker: "Zerodha · NIFTY options"."""
    return f"{broker}{SEPARATOR}{book}"


@dataclass(frozen=True)
class BrokerRecord:
    """One broker's own record: its key (``zerodha``), its name as a trader reads it, its trips."""

    key: str
    name: str
    trips: tuple[mx.Trip, ...]


@dataclass(frozen=True)
class AcrossBrokers:
    """The trips of each broker's own record, together, and nothing else.

    A trip's id is prefixed with its broker's key, so two brokers' trips with the same id stay
    two trips. Its net, gross and every other field are its own broker's, unchanged.
    """

    trips: tuple[mx.Trip, ...]
    _broker: dict[str, str] = field(repr=False)
    _source: dict[str, str] = field(repr=False)
    _held: frozenset[str] = field(default=frozenset(), repr=False)

    @property
    def counted(self) -> tuple[mx.Trip, ...]:
        """The trips the day, the whole and the books add up: each broker's same-day trades, the
        ones its own review counts (``counted_of``)."""
        return tuple(t for t in self.trips if t.trip_id not in self._held)

    @property
    def held(self) -> tuple[mx.Trip, ...]:
        """The positions held past the day that a broker's own review sets apart: said on their
        own line, in no figure."""
        return tuple(t for t in self.trips if t.trip_id in self._held)

    def broker_of(self, trip: mx.Trip) -> str:
        return self._broker[trip.trip_id]

    def source_id(self, trip: mx.Trip) -> str:
        """The trip's id in its own broker's record."""
        return self._source[trip.trip_id]

    def book(self, trip: mx.Trip) -> str:
        return book_name(self.broker_of(trip), mx.trade_book(trip))

    def books(self) -> dict[str, list[mx.Trip]]:
        """Every book, named by its broker, with its counted trips in entry order."""
        out: dict[str, list[mx.Trip]] = {}
        for trip in self.counted:
            out.setdefault(self.book(trip), []).append(trip)
        return out

    def days(self) -> list[mx.DayNet]:
        """Each IST trading day across his brokers: the sum of each broker's same-day net that
        day, so a day is each broker's own day, added."""
        return mx.daily_series(list(self.counted))

    def whole(self) -> Decimal:
        """The result across his brokers: the counted trips' net."""
        return sum((t.net for t in self.counted), Decimal(0))

    def charges_by_broker(self) -> dict[str, Decimal | None]:
        """Each broker's charges, from every trip of its own record, a position held past the
        day included, as its own review's charges are: gross minus net, as its record has them.
        A broker with a trip whose record gives no gross has no charges figure (None), never a
        sum that leaves that trip out. A stored record always gives a trip's gross."""
        out: dict[str, Decimal | None] = {}
        for trip in self.trips:
            name = self.broker_of(trip)
            so_far = out.get(name, Decimal(0))
            if trip.gross is None or so_far is None:
                out[name] = None
                continue
            out[name] = so_far + (trip.gross - trip.net)
        return out


def combined_id(key: str, trip_id: str) -> str:
    """A trip's id across his brokers: its broker's key, then its own id."""
    return f"{key}:{trip_id}"


def counted_of(trips: Sequence[mx.Trip]) -> list[mx.Trip]:
    """The trips a broker's own review counts: its same-day trades when some were held past the
    day; when every trade was, every trade, as there is nothing to set apart (the rule its own
    figures and calendar read)."""
    return mx.same_day_trips(list(trips)) or list(trips)


def combine(records: Sequence[BrokerRecord]) -> AcrossBrokers:
    """Put each broker's own record side by side. Refuses the same broker given twice."""
    keys = [r.key for r in records]
    if len(set(keys)) != len(keys):
        raise ValueError("each broker's record can be given once")
    trips: list[mx.Trip] = []
    broker: dict[str, str] = {}
    source: dict[str, str] = {}
    held: set[str] = set()
    for record in records:
        counted = {id(t) for t in counted_of(record.trips)}
        for trip in record.trips:
            one = combined_id(record.key, trip.trip_id)
            trips.append(replace(trip, trip_id=one))
            broker[one] = record.name
            source[one] = trip.trip_id
            if id(trip) not in counted:
                held.add(one)
    trips.sort(key=lambda t: (t.entry_ts, t.trip_id))
    return AcrossBrokers(trips=tuple(trips), _broker=broker, _source=source, _held=frozenset(held))
