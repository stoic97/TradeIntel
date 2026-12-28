"""Fills -> round trips, FIFO, per contract.

Brokers export fills; every research test needs round trips (ADR 001). This module
is the transformation between them, and it is a pure function of its input: the same
fills in the same order always produce the same trips, with the same ids
(Methodology s2 Rule 2).

**A round trip is a matched entry-exit parcel**, not a flat-to-flat cycle. A fill in
the same direction as the open position adds a lot; a fill in the opposite direction
closes lots oldest-first and emits one trip for the quantity it matched. A partial
close therefore produces a trip immediately and leaves the rest open. That is the
unit the research tests need -- one R per closed trade -- and it keeps the accounting
local, so matched units cannot go unrecorded. (The first draft of this module defined
a trip as flat-to-flat; the conservation assertion below caught it on the first run.)
When a closing fill is larger than the position, the position flips and the excess
opens a new one in the other direction.

**An intraday day keeps to itself** (TICKET-789). Plain FIFO lets a share held from an
earlier day take the first intraday sell, and every later pairing shifts by a unit, so
one day's loss lands on an earlier day. So when a contract's INTRADAY fills net flat on a
day, they pair only with each other. When they do not, an intraday order really is
closing or opening a held position, so the books cannot simply be split by product: an
intraday close takes that day's lots first and reaches back only when none are left. Any
other close, and a file with no product column, is plain FIFO. Only the pairing changes:
the same units are matched, so a total does not move.

**Values are apportioned, never prices.** A broker reports an exact total per fill and
a rounded average price. Deriving the price and multiplying it back loses the exactness
the broker handed us: a 30-unit fill totalling 4595.50 has a per-unit price of
153.18333..., and 153.18333... x 30 is not 4595.50. So each fill's exact value is drawn
down across the parcels it is matched into, proportionally, with the residue given to
the slice that exhausts it (:class:`_Apportion`). A fill consumed in one piece therefore
contributes its value untouched, and the slices always sum to the broker's figure.

Gross is then ``sum(sell values) - sum(buy values)``, and the weighted-average prices
ride along for display only. Found by the golden fixture: ``risk_unit`` -- the premium
paid, a figure a trader may see -- read 4595.4999... for a value known exactly.

**Sold options are refused unless asked for.** Under ``ctr_v1`` a sold option has no R
convention, so its trip is skipped. ``short_options=True`` builds it as a ``ctr_v2`` leg
instead (Annex H); no other trip changes, ids included.

**A delivery share sold with nothing bought before it was held before the file.** Shares can't
be sold short past their day, so a delivery sale the file's own buys don't cover sold shares
bought before the file starts. Those units are counted as held before the file: never an open
short, never a trade, and no price is guessed for the buy the file doesn't have. A later buy of
the same share is a new holding. An intraday sale is untouched: sold first and bought back the
same day, it is a real short.

**Nothing is forced.** A position still open when the history ends is reported as an
open position, not closed at an invented price (Research Spec s4.2). A trip the schema
refuses -- a short option, whose R convention is undecided -- is recorded with its
reason and its quantity, so the counts stay honest (s4.5).

**An option held to expiry is closed by the exchange, not by a fill**. A
broker's tradebook has no row for it. When an option's expiry is before the last day the
file covers and no fill closed it, the exchange settled it on its expiry day: the exit is
that day at 15:30 IST, at the settlement value per unit -- a call max(0, close - strike), a
put max(0, strike - close) -- from the underlying's official close that day. Direction is
kept, so a sold option pays the same settlement. The closes are handed in (``closes``);
nothing here fetches or reads one. Where the close is not handed in, the position is
``held_unsettled``: counted apart, never open, and never priced at 0 by assumption. An
expiry on or after the file's last day stays open: the file can't say it was not closed.

The invariant, asserted by :class:`ReconstructionResult` itself:

    2*sum(trip.quantity) - sum(held trip.quantity) + sum(open.quantity)
        + sum(held unsettled.quantity) + sum(held before.quantity)
        + 2*sum(skipped.quantity) == sum(fill.quantity)

Every unit that arrived is matched into a trip (consuming one unit on each side, or one
for a trip the exchange closed), still open, held unsettled, sold from a holding from before
the file, or inside a refused trip. If
that breaks, a unit was invented or lost.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime, time
from decimal import Decimal
from typing import cast
from zoneinfo import ZoneInfo

from services.shared.schemas.ctr_v1 import (
    Direction,
    Fill,
    OptionType,
    RiskUnitSource,
    RoundTrip,
    Segment,
    Side,
    UnsupportedInV1,
)
from services.shared.schemas.ctr_v2 import RiskUnitSource as RiskUnitSourceV2
from services.shared.schemas.ctr_v2 import RoundTrip as RoundTripV2

RECONSTRUCTION_VERSION = "4"
"""What a stored import's reading is compared with, to say it is out of date (TICKET-844).

Bump this in the same change, and only then, when the SAME file would now be read to
different stored output: its trips, positions, refused trades, open positions, rows or
day counts. That means a change here, in ``services.shared.positions``, in an adapter's
parsing, in duplicate classification, or in what ``pipeline.plan_import`` asks of them, or a
profile's timezone. A bump offers every trader whose current import is older a re-read.

Do not bump for a deploy, new wording, a page, or a figure worked out when a page is drawn,
lot sizes included: the page already reads the new code, and a re-read would change nothing.
``Import.code_version`` moves every deploy, and ``ctr_v2.SCHEMA_VERSION`` names the record's
shape and did not move when pairing changed, so neither can do this.

2: a row the trader confirmed as a duplicate leaves before pairing (TICKET-851).
3: an option held past its expiry is settled there, or held unsettled, never open.
4: a delivery share sold with nothing bought before it in the file is held before the file,
   never an open short.
"""

BEFORE_CONFIRMED_ROWS_LEFT = (None, "1")
"""The versions whose trips still hold the rows he confirmed, so no page may say otherwise."""

_ZERO = Decimal(0)
_SOURCE_OF = {RoundTrip: RiskUnitSource, RoundTripV2: RiskUnitSourceV2}
"""Each schema takes its own enum, strictly."""

IST = ZoneInfo("Asia/Kolkata")
SETTLED_AT = time(15, 30)
"""When an option held to expiry leaves: its expiry day's close, in IST."""
HELD_UNSETTLED = "held to expiry, settlement not known yet"
HELD_BEFORE_FILE = "sold from shares held before the file starts"
DELIVERY = "DELIVERY"

Closes = Mapping[tuple[str, date], Decimal]
"""The underlying's official close, by (symbol as the fill names it, day). Plain values."""


def settlement_value(option_type: OptionType, strike: Decimal, close: Decimal) -> Decimal:
    """What one unit of an option is worth at expiry: never below nothing."""
    if option_type is OptionType.CE:
        return max(Decimal(0), close - strike)
    return max(Decimal(0), strike - close)


@dataclass(frozen=True)
class OpenPosition:
    """Quantity still open when the history ended. Never closed at a guessed price."""

    contract_key: str
    symbol: str
    direction: Direction
    quantity: int
    opened_at: datetime
    fill_ids: list[str]
    reason: str = "open at the end of the history"


@dataclass(frozen=True)
class HeldToExpiry:
    """An option held past its expiry whose underlying's close was not handed in.

    The exchange closed it; what it was worth is not known yet. Never open, never 0."""

    contract_key: str
    symbol: str
    direction: Direction
    quantity: int
    opened_at: datetime
    expiry: date
    fill_ids: list[str]
    reason: str = HELD_UNSETTLED


@dataclass(frozen=True)
class HeldBeforeFile:
    """Shares the file sells with no buy before them: bought before it starts. Never a short,
    never a trade, and never given a price for the buy the file doesn't have."""

    contract_key: str
    symbol: str
    quantity: int
    sold_at: datetime
    fill_ids: list[str]
    reason: str = HELD_BEFORE_FILE


@dataclass(frozen=True)
class SkippedTrip:
    """A matched trip the schema refused, with the reason and the quantity involved."""

    contract_key: str
    symbol: str
    direction: Direction
    quantity: int
    reason: str
    fill_ids: list[str]
    held_to_expiry: bool = False


@dataclass(frozen=True)
class ReconstructionResult:
    quantity_in: int
    round_trips: list[RoundTrip] = field(default_factory=list)
    open_positions: list[OpenPosition] = field(default_factory=list)
    skipped: list[SkippedTrip] = field(default_factory=list)
    fees_available: bool = False
    held_unsettled: list[HeldToExpiry] = field(default_factory=list)
    held_before_file: list[HeldBeforeFile] = field(default_factory=list)

    def __post_init__(self) -> None:
        matched = sum(t.quantity * (1 if t.held_to_expiry else 2) for t in self.round_trips)
        refused = sum(s.quantity * (1 if s.held_to_expiry else 2) for s in self.skipped)
        still_open = sum(o.quantity for o in self.open_positions) + sum(
            h.quantity for h in self.held_unsettled
        )
        from_before = sum(h.quantity for h in self.held_before_file)
        accounted = matched + refused + still_open + from_before
        if accounted != self.quantity_in:
            raise AssertionError(
                f"{self.quantity_in} units in but {accounted} accounted for "
                f"(matched {matched}, refused {refused}, open {still_open}, "
                f"held before the file {from_before}) -- "
                "a unit was invented or lost"
            )


@dataclass
class _Apportion:
    """Draws a fill's exact value down across the parcels it is matched into.

    Allocates proportionally, and gives the residue to the slice that exhausts the
    fill, so the slices always sum to ``total_value`` exactly. A fill consumed in one
    piece yields its value untouched -- the common case, and the one where the
    broker's figure is known exactly.
    """

    total_value: Decimal
    total_quantity: int
    taken_quantity: int = 0
    taken_value: Decimal = _ZERO

    def take(self, quantity: int) -> Decimal:
        self.taken_quantity += quantity
        if self.taken_quantity == self.total_quantity:
            portion = self.total_value - self.taken_value  # exact residue
        else:
            portion = self.total_value * quantity / self.total_quantity
        self.taken_value += portion
        return portion

    @property
    def remaining_value(self) -> Decimal:
        return self.total_value - self.taken_value

    @property
    def remaining_quantity(self) -> int:
        return self.total_quantity - self.taken_quantity


@dataclass
class _Lot:
    """One open parcel: quantity still live, with its share of the fill's value."""

    quantity: int
    value: _Apportion
    ts: datetime
    fill_id: str


@dataclass
class _Leg:
    """One side of a trip being assembled: matched quantity and its exact value."""

    quantity: int = 0
    value: Decimal = _ZERO
    fill_ids: list[str] = field(default_factory=list)
    first_ts: datetime | None = None
    last_ts: datetime | None = None

    def add(self, quantity: int, value: Decimal, ts: datetime, fill_id: str) -> None:
        self.quantity += quantity
        self.value += value
        if fill_id not in self.fill_ids:
            self.fill_ids.append(fill_id)
        self.first_ts = ts if self.first_ts is None else min(self.first_ts, ts)
        self.last_ts = ts if self.last_ts is None else max(self.last_ts, ts)

    @property
    def average_price(self) -> Decimal:
        return self.value / self.quantity


def _build_trip(
    sample: Fill,
    direction: Direction,
    entry: _Leg,
    exit_: _Leg,
    trip_type: type[RoundTrip] = RoundTrip,
    held_to_expiry: bool = False,
) -> RoundTrip:
    """Assemble one trip. ``sample`` supplies the contract fields; both legs are closed."""
    assert entry.quantity == exit_.quantity, "legs must match before a trip is built"
    assert entry.first_ts is not None and exit_.last_ts is not None

    # Exact: value in minus value out, by direction. Not derived from average
    # prices, and NOT multiplied by the instrument's contract multiplier.
    #
    # The broker reports Trade Value in rupees and it is authoritative (the Dhan
    # adapter established that against 3,828 real rows), so whatever lot
    # convention the file uses, the value already carries it. Applying the
    # profile's multiplier here would multiply every figure a trader reads by the
    # lot size. The multiplier belongs where money is derived from POINTS -- the
    # inferred risk unit from a stop distance or an ATR (TD-013) -- and nowhere
    # else. tests/unit/intake/test_quantity_unit.py pins this.
    if direction is Direction.LONG:
        gross = exit_.value - entry.value
    else:
        gross = entry.value - exit_.value

    risk_unit: Decimal | None = None
    risk_unit_source = RiskUnitSource.UNKNOWN
    if sample.segment is Segment.OPT and direction is Direction.LONG:
        # The exact premium paid, not entry_price * quantity, which would carry the
        # truncation of the weighted average.
        risk_unit = entry.value
        risk_unit_source = RiskUnitSource.PREMIUM_PAID

    return trip_type(
        trader_id=sample.trader_id,
        broker=sample.broker,
        exchange=sample.exchange,
        segment=sample.segment,
        symbol=sample.symbol,
        expiry=sample.expiry,
        option_type=sample.option_type,
        strike=sample.strike,
        direction=direction,
        entry_ts=entry.first_ts,
        exit_ts=exit_.last_ts,
        quantity=entry.quantity,
        entry_price=entry.average_price,
        exit_price=exit_.average_price,
        gross_pnl=gross,
        fees=_ZERO,  # no charges column in any adapter yet; fees_available says so
        risk_unit=risk_unit,
        risk_unit_source=_SOURCE_OF[trip_type][risk_unit_source.value],
        fill_ids=[*entry.fill_ids, *exit_.fill_ids],
        held_to_expiry=held_to_expiry,
    )


def _next_lot(lots: list[_Lot], closing: Fill) -> int:
    """Which open lot this fill closes next: oldest, or oldest from today if intraday."""
    if closing.product == "INTRADAY":
        today = closing.ts.date()
        for i, lot in enumerate(lots):
            if lot.ts.date() == today:
                return i
    return 0


def _sold_from_before(f: Fill) -> bool:
    """A delivery sale of shares: what the file's own buys don't cover was held before it."""
    return f.segment is Segment.EQ and f.side is Side.SELL and f.product == DELIVERY


def _flat_intraday_days(fills: list[Fill]) -> list[list[Fill]]:
    """Each day's INTRADAY fills, for the days on which they net to nothing."""
    days: dict[object, list[Fill]] = defaultdict(list)
    for f in fills:
        if f.product == "INTRADAY":
            days[f.ts.date()].append(f)
    return [
        day
        for day in days.values()
        if sum(f.quantity if f.side is Side.BUY else -f.quantity for f in day) == 0
    ]


@dataclass
class _Out:
    """Where a walk puts what it finds, and what it needs to know about the whole file."""

    trips: list[RoundTrip]
    skipped: list[SkippedTrip]
    opens: list[OpenPosition]
    held: list[HeldToExpiry]
    before: list[HeldBeforeFile]
    trip_type: type[RoundTrip]
    last_day: date
    closes: Closes


def _reconstruct_contract(fills: list[Fill], out: _Out) -> None:
    """Walk one contract's fills: each self-contained intraday day, then the rest."""
    isolated = _flat_intraday_days(fills)
    taken = {id(f) for day in isolated for f in day}
    for day in isolated:
        _walk(day, out)
    rest = [f for f in fills if id(f) not in taken]
    if rest:
        _walk(rest, out)


def _settled_exit(sample: Fill, quantity: int, out: _Out, last_entry: datetime) -> _Leg | None:
    """The exchange's close of an option held to expiry, or None where it does not apply.

    None when the contract is not an option, its expiry is not before the file's last day, or
    a lot was opened after the expiry's close (a file that says so is not ours to correct). An
    applicable one whose close was not handed in is returned with no value (``quantity`` 0).
    """
    if sample.segment is not Segment.OPT or sample.expiry is None:
        return None
    if not sample.expiry < out.last_day:
        return None
    at = datetime.combine(sample.expiry, SETTLED_AT, tzinfo=IST)
    if last_entry > at:
        return None
    close = out.closes.get((sample.symbol, sample.expiry))
    leg = _Leg(first_ts=at, last_ts=at)
    if close is None:
        return leg
    assert sample.option_type is not None and sample.strike is not None  # an option's identity
    leg.quantity = quantity
    leg.value = settlement_value(sample.option_type, sample.strike, close) * quantity
    return leg


def _walk(fills: list[Fill], out: _Out) -> None:
    """Walk these fills in time order, maintaining a FIFO lot queue."""
    sample = fills[0]
    lots: list[_Lot] = []
    position: Direction | None = None
    before: list[tuple[int, Fill]] = []

    def emit(direction: Direction, entry: _Leg, exit_: _Leg, held: bool = False) -> None:
        try:
            out.trips.append(
                _build_trip(sample, direction, entry, exit_, out.trip_type, held_to_expiry=held)
            )
        except UnsupportedInV1 as exc:
            out.skipped.append(
                SkippedTrip(
                    contract_key=sample.contract_key,
                    symbol=sample.symbol,
                    direction=direction,
                    quantity=entry.quantity,
                    reason=str(exc),
                    fill_ids=[*entry.fill_ids, *exit_.fill_ids],
                    held_to_expiry=held,
                )
            )

    for f in fills:
        incoming = Direction.LONG if f.side is Side.BUY else Direction.SHORT
        remaining = f.quantity
        # The broker's exact total where the export gives one; otherwise the only
        # figure available. Hand-built fills in tests carry no trade_value.
        fill_total = f.trade_value if f.trade_value is not None else f.price * f.quantity
        share = _Apportion(fill_total, f.quantity)

        if _sold_from_before(f) and (not lots or position is Direction.SHORT):
            before.append((remaining, f))  # no bought share in the file for it to sell
            continue

        if not lots:
            position = incoming

        if incoming is position:
            lots.append(_Lot(remaining, share, f.ts, f.fill_id))
            continue

        # Opposite side: close lots oldest-first, then emit one trip for what matched.
        entry, exit_ = _Leg(), _Leg()
        while remaining and lots:
            index = _next_lot(lots, f)
            lot = lots[index]
            take = min(remaining, lot.quantity)
            entry.add(take, lot.value.take(take), lot.ts, lot.fill_id)
            exit_.add(take, share.take(take), f.ts, f.fill_id)
            lot.quantity -= take
            remaining -= take
            if lot.quantity == 0:
                lots.pop(index)

        if entry.quantity:
            assert position is not None
            emit(position, entry, exit_)

        if remaining and _sold_from_before(f):
            before.append((remaining, f))
        elif remaining:
            # The closing fill was larger than the position: it flips. The new lot
            # carries whatever value the fill has not yet given away.
            position = incoming
            lots.append(
                _Lot(
                    remaining,
                    _Apportion(share.remaining_value, remaining),
                    f.ts,
                    f.fill_id,
                )
            )

    if before:
        out.before.append(
            HeldBeforeFile(
                contract_key=sample.contract_key,
                symbol=sample.symbol,
                quantity=sum(q for q, _ in before),
                sold_at=before[0][1].ts,
                fill_ids=list(dict.fromkeys(f.fill_id for _, f in before)),
            )
        )

    if not lots:
        return
    assert position is not None
    quantity = sum(lot.quantity for lot in lots)
    settled = _settled_exit(sample, quantity, out, max(lot.ts for lot in lots))
    if settled is not None and settled.quantity:
        entry = _Leg()
        for lot in lots:
            entry.add(lot.quantity, lot.value.take(lot.quantity), lot.ts, lot.fill_id)
        emit(position, entry, settled, held=True)
    elif settled is not None:
        out.held.append(
            HeldToExpiry(
                contract_key=sample.contract_key,
                symbol=sample.symbol,
                direction=position,
                quantity=quantity,
                opened_at=min(lot.ts for lot in lots),
                expiry=cast(date, sample.expiry),
                fill_ids=[lot.fill_id for lot in lots],
            )
        )
    else:
        out.opens.append(
            OpenPosition(
                contract_key=sample.contract_key,
                symbol=sample.symbol,
                direction=position,
                quantity=quantity,
                opened_at=min(lot.ts for lot in lots),
                fill_ids=[lot.fill_id for lot in lots],
            )
        )


def last_day(fills: Iterable[Fill]) -> date | None:
    """The last day the file covers: its latest fill's date in IST. None for no fills."""
    days = [f.ts.astimezone(IST).date() for f in fills]
    return max(days) if days else None


def closes_needed(fills: Iterable[Fill]) -> set[tuple[str, date]]:
    """Every (underlying, expiry day) whose close could settle an option in these fills: each
    option whose expiry is before the file's last day. A superset, so a caller can read just
    these from what it holds before reconstructing."""
    fills = list(fills)
    end = last_day(fills)
    return {
        (f.symbol, f.expiry)
        for f in fills
        if f.segment is Segment.OPT and f.expiry is not None and end is not None and f.expiry < end
    }


def reconstruct(
    fills: Iterable[Fill],
    *,
    fees_available: bool = False,
    short_options: bool = False,
    closes: Closes | None = None,
) -> ReconstructionResult:
    """Turn fills into round trips, FIFO, per (trader, contract).

    Fills are sorted by timestamp before matching, so the caller need not rely on the
    export's own order -- Dhan's, for one, is newest-first. ``closes`` are the underlyings'
    closes the caller holds; an option held to expiry without one is held unsettled.
    """
    ordered = sorted(fills, key=lambda f: (f.ts, f.contract_key, f.side.value, f.fill_id))

    by_contract: dict[tuple[str, str], list[Fill]] = defaultdict(list)
    for f in ordered:
        by_contract[(f.trader_id, f.contract_key)].append(f)

    trips: list[RoundTrip] = []
    skipped: list[SkippedTrip] = []
    opens: list[OpenPosition] = []
    held: list[HeldToExpiry] = []
    before: list[HeldBeforeFile] = []
    out = _Out(
        trips=trips,
        skipped=skipped,
        opens=opens,
        held=held,
        before=before,
        trip_type=RoundTripV2 if short_options else RoundTrip,
        last_day=last_day(ordered) or date.min,
        closes=closes or {},
    )
    for group in by_contract.values():
        _reconstruct_contract(group, out)

    trips.sort(key=lambda t: (t.exit_ts, t.contract_key))
    opens.sort(key=lambda o: (o.opened_at, o.contract_key))
    skipped.sort(key=lambda s: (s.contract_key, s.quantity))
    held.sort(key=lambda h: (h.opened_at, h.contract_key))
    before.sort(key=lambda h: (h.sold_at, h.contract_key))

    return ReconstructionResult(
        quantity_in=sum(f.quantity for f in ordered),
        round_trips=trips,
        open_positions=opens,
        skipped=skipped,
        fees_available=fees_available,
        held_unsettled=held,
        held_before_file=before,
    )
