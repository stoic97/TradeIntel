"""Instrument profiles: the instrument-specific facts, as versioned data.

PRD v1.2 section 9 requires contract multiplier, tick size, currency per point,
expiry rule, session boundaries and timezone to be per instrument, versioned, and
never hard-coded, and requires every import to record the profile versions it used.

Nothing is defaulted. A profile missing a field, carrying a float where money
belongs, or naming an expiry rule the code does not implement raises
:class:`InvalidProfile` at load time -- at startup, where it is visible, rather than
inside a reconstruction where it would become a wrong rupee figure that looks right.

Money is ``Decimal`` and is read from YAML **strings**, because a YAML float has
already lost precision by the time this module sees it (``ctr_v1``: no float
arithmetic decides a trader-facing number).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, time, timedelta
from decimal import Decimal, InvalidOperation
from functools import cache
from pathlib import Path
from typing import Any, cast
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import yaml

from services.production.ctr.profiles import month_expiry as mx
from services.shared.market import closures

KNOWN_EXPIRY_RULES: frozenset[str] = frozenset(
    {
        # The contract's expiry is written in the instrument name in the export and is
        # parsed by the adapter; the profile records that this is how it arrives.
        "from_instrument_name",
        # Declared, not implemented: no caller may assume it. MCX's crude futures do not
        # keep to the 19th (2026's ran from the 16th to the 21st); the day a month-only
        # MCX contract expires is the profile's ``month_expiry`` rule (month_expiry.py).
        "monthly_day_19",
        # Cash equity and anything else with no expiry.
        "none",
    }
)

_REQUIRED = (
    "exchange",
    "symbol",
    "version",
    "contract_multiplier",
    "tick_size",
    "currency_per_point",
    "currency",
    "timezone",
    "session_start",
    "session_end",
    "expiry_rule",
)

_LOT_SWITCH_FIELDS = frozenset(
    {
        "through",
        "before",
        "after",
        "new_contracts_from",
        "quarterly_from",
        "source",
    }
)
_LOT_SIZE_FIELDS = frozenset(
    {
        "units",
        "from",
        "until",
        "expiries_from",
        "expiries_until",
        "source",
        "cycle",
        "listed_from",
        "listed_source",
    }
)

BY_EXPIRY = "by_expiry"
# The cycles an entry may name (only where two entries cover one expiry), and the wider set a
# row may report: a contract that lives longer than a month is quarterly or half yearly.
ENTRY_CYCLES: frozenset[str] = frozenset({"weekly", "monthly"})
KNOWN_CYCLES: frozenset[str] = ENTRY_CYCLES | {"quarterly", "half_yearly"}
_LONG_LIVED = frozenset({"quarterly", "half_yearly"})

MISS_EXPIRY_UNREADABLE = "expiry_unreadable"
MISS_BEFORE_EARLIEST = "expiry_before_earliest_entry"
MISS_NO_ENTRY = "no_entry_for_expiry"
MISS_CYCLE_UNREADABLE = "cycle_unreadable_in_overlap"
MISS_TRADE_DATE_NEEDED = "trade_date_needed"
MISS_KIND_UNREADABLE = "quarterly_or_monthly_unreadable"
MISS_TRADED_EARLY = "traded_before_contract_available"
MISS_NO_LOT_ALIVE = "no_lot_alive_on_day"
MISS_TWO_LOTS_ALIVE = "two_lots_alive_on_day"


class InvalidProfile(Exception):
    """A profile file the loader refuses. Raised at load time, never at use time."""


class UnknownInstrument(Exception):
    """No profile for this exchange and symbol. Never defaulted (PRD section 9)."""


# A profile whose symbol is this covers every instrument on its exchange in the
# segment it names. It is not a default: it is used only where the facts really are
# the segment's and not any one symbol's -- NSE cash equity, where every share is one
# unit, one rupee per point, no expiry, one IST session. A derivative never resolves
# to it, because its lot size and expiry are the contract's own.
SEGMENT_WILDCARD = "*"
KNOWN_SEGMENTS: frozenset[str] = frozenset({"EQ", "FUT", "OPT"})


@dataclass(frozen=True)
class LotSize:
    """One lot size and the dates it was in force.

    Exchanges revise lot sizes, and at a changeover both sizes trade at once for a
    while because existing expiries keep the old lot while new ones get the new. So
    windows may overlap, and a trade resolves to whichever in-force size divides
    its quantity. ``until`` is None for the size in force today.

    ``from`` and ``until`` are safe bounds on the trade date, not expiry boundaries.
    Which expiries a size covers is stated separately, and only where it is known:
    ``expiries_from`` and ``expiries_until`` are bounds on the calendar, not claims
    about any one contract's expiry day. Left out, nothing is known in that direction.

    A profile whose ``lot_rule`` is ``by_expiry`` states its series as the exchange does,
    by the contract's expiry (see :meth:`InstrumentProfile.lot_for_contract`). There every
    entry names its ``source`` (circular number and date) and where it starts
    (``expiries_from``), so nothing earlier is ever read as the nearest value. ``cycle``
    is read only where two entries cover the same expiry: it says which cycle that
    entry is the answer for inside the overlap.
    """

    units: Decimal
    from_day: date
    until_day: date | None
    expiries_from: date | None = None
    expiries_until: date | None = None
    source: str | None = None
    cycle: str | None = None
    # The first day a contract carrying this lot could trade, where that is not ``from_day``
    # (``from_day`` is where the read path starts the entry), and the NSE file or circular that
    # says so. Only :meth:`InstrumentProfile.lot_for_trading_day` reads them.
    listed_from: date | None = None
    listed_source: str | None = None

    @property
    def alive_from(self) -> date:
        """The first day a contract with this lot could have traded."""
        return self.listed_from or self.from_day

    def alive_on(self, day: date) -> bool:
        return self.alive_from <= day and (self.until_day is None or day <= self.until_day)

    def in_force_on(self, day: date) -> bool:
        return self.from_day <= day and (self.until_day is None or day <= self.until_day)

    def rules_out(self, expiry: date) -> bool:
        """True only when the profile states this size does not cover that expiry."""
        return (self.expiries_from is not None and expiry < self.expiries_from) or (
            self.expiries_until is not None and expiry > self.expiries_until
        )


@dataclass(frozen=True)
class LotSwitch:
    """Far-month contracts that change lot on a trade date, not on their own expiry.

    Existing weekly and monthly contracts keep their lot until they expire, but existing
    quarterly and half-yearly contracts change on a stated day (end of day), and contracts
    introduced from ``new_contracts_from`` carry the new lot from the start. The circular
    names the first existing quarterly expiry, ``quarterly_from``; nearer expiries are
    weeklies and monthlies and are decided by the table. For a contract expiring on or
    after it:

    * traded after ``through_day``: the new lot, whatever its cycle;
    * traded before ``new_contracts_from``: no new-lot contract exists yet, so it is an
      existing one and carries ``before``;
    * traded in between: an existing quarterly or half-yearly carries ``before`` and a new
      weekly or monthly carries ``after``. ``quarterly_from`` itself is named as a
      quarterly; for any other the row's cycle says which, and a row that cannot say is
      a named miss.
    """

    through_day: date
    before: Decimal
    after: Decimal
    new_contracts_from: date
    quarterly_from: date
    source: str


@dataclass(frozen=True)
class LotFound:
    """A lot size, with the circular it was taken from."""

    units: Decimal
    source: str


@dataclass(frozen=True)
class LotMiss:
    """No lot size can be named for this contract. ``reason`` says why."""

    reason: str
    detail: str = ""


@dataclass(frozen=True)
class InstrumentProfile:
    """One instrument's facts, at one version."""

    exchange: str
    symbol: str
    version: str
    contract_multiplier: Decimal
    tick_size: Decimal
    currency_per_point: Decimal
    currency: str
    timezone_name: str
    session_start: time
    session_end: time
    expiry_rule: str
    # Set only on a segment profile (symbol == SEGMENT_WILDCARD): which segment's
    # instruments it covers. None on an ordinary, single-instrument profile.
    segment: str | None = None
    # Every lot size the contract has had, with its dates. Empty when the lot size
    # has never changed; then ``contract_multiplier`` is the one size, always.
    lot_sizes: tuple[LotSize, ...] = ()
    lot_rule: str | None = None
    lot_switches: tuple[LotSwitch, ...] = ()
    # The exchange's rule for the day a contract named only by its month expires (futures and
    # options), each rule cited; None where no such rule is held. See ``month_expiry``.
    month_expiry: mx.MonthExpiry | None = None

    def lot_for_contract(
        self, expiry: date | None, traded: date | None = None, cycle: str | None = None
    ) -> LotFound | LotMiss:
        """The lot of the contract expiring on ``expiry``, or the named reason there is none.

        The expiry decides, except in two places the exchange's own table names:

        * a contract in :attr:`lot_switches` changes lot on a trade date, so ``traded`` is
          needed and decides between its two sizes;
        * where two entries cover the same expiry (weekly and monthly contracts expiring
          close together across a change) the ``cycle`` decides. A row that cannot say
          which cycle it is returns a miss: the cycle is never derived from the date.

        An expiry earlier than the earliest entry, or in a gap between entries, is a miss.
        """
        if self.lot_rule != BY_EXPIRY:
            raise ValueError(f"{self.exchange}:{self.symbol} is not keyed on expiry")
        if cycle is not None and cycle not in KNOWN_CYCLES:
            raise ValueError(f"cycle must be one of {sorted(KNOWN_CYCLES)}, got {cycle!r}")
        if expiry is None:
            return LotMiss(
                MISS_EXPIRY_UNREADABLE,
                "its lot size depends on the contract's expiry, and the row does not give one",
            )
        covering = [ls for ls in self.lot_sizes if not ls.rules_out(expiry)]
        if not covering:
            # a by_expiry profile's every entry has expiries_from (_lot_sizes refuses one without)
            earliest = min(cast(date, ls.expiries_from) for ls in self.lot_sizes)
            if expiry < earliest:
                return LotMiss(
                    MISS_BEFORE_EARLIEST,
                    f"no lot size is stated for a contract expiring {expiry:%d %b %Y}, "
                    "which is before the earliest this profile covers",
                )
            return LotMiss(
                MISS_NO_ENTRY,
                f"no lot size is stated for a contract expiring {expiry:%d %b %Y}",
            )
        if len(covering) > 1:
            covering = [ls for ls in covering if cycle is not None and ls.cycle == cycle]
            if len(covering) != 1:
                return LotMiss(
                    MISS_CYCLE_UNREADABLE,
                    f"a contract expiring {expiry:%d %b %Y} has one lot size if it is weekly "
                    "and another if it is monthly, and the row does not say which it is",
                )
        chosen = covering[0]
        for switch in sorted(self.lot_switches, key=lambda sw: sw.through_day):
            if (
                chosen.units == switch.after or self._first_lot_reaches(switch, chosen, traded)
            ) and expiry >= switch.quarterly_from:
                early = self._far_month(switch, expiry, traded, cycle)
                if early is not None:
                    return early
        if traded is not None and chosen.from_day > traded:
            return LotMiss(
                MISS_TRADED_EARLY,
                f"a contract expiring {expiry:%d %b %Y} was not yet listed with a stated "
                f"lot size on {traded:%d %b %Y}",
            )
        return LotFound(chosen.units, chosen.source or "")

    def _first_lot_reaches(self, switch: LotSwitch, chosen: LotSize, traded: date | None) -> bool:
        """True where the earliest switch's old lot, on its last day, holds for a far contract.

        A trade on or before the day the earliest switch's old lot gives way (``through_day``) is in
        a contract every one of which still carried that lot, whichever later entry the contract's
        expiry falls in; switches are read oldest first, so this one answers before a later one. No
        other switch reaches past its own ``after`` entry: a trade between two later switches stays
        the named miss the table gives. (The earliest switch, not the first entry: a table may state
        older lots, with no switch of their own, before it.)
        """
        return (
            traded is not None
            and switch == min(self.lot_switches, key=lambda sw: sw.through_day)
            and traded <= switch.through_day
            and chosen.from_day > switch.through_day
        )

    def lot_for_trading_day(self, day: date) -> LotFound | LotMiss:
        """The lot of every contract that could have traded on ``day``, only when there is one.

        For a trade whose expiry cannot be read. A miss is better than a wrong lot, so this
        names a lot only when every contract that could have traded that day carried the same
        one. A revised lot is alive from the day its first contract was listed (``listed_from``),
        not from its effective date, so far contracts already listed with it count. Two lots
        alive, or none, is a named miss.
        """
        if self.lot_rule != BY_EXPIRY:
            raise ValueError(f"{self.exchange}:{self.symbol} is not keyed on expiry")
        alive = [ls for ls in self.lot_sizes if ls.alive_on(day)]
        sizes = {ls.units for ls in alive}
        if not sizes:
            return LotMiss(
                MISS_NO_LOT_ALIVE,
                f"no lot size is stated as alive on {day:%d %b %Y}",
            )
        if len(sizes) > 1:
            return LotMiss(
                MISS_TWO_LOTS_ALIVE,
                f"more than one lot size was alive on {day:%d %b %Y}, and the row does not "
                "give the contract's expiry",
            )
        chosen = alive[0]
        return LotFound(chosen.units, chosen.source or "")

    def _far_month(
        self, switch: LotSwitch, expiry: date, traded: date | None, cycle: str | None
    ) -> LotFound | LotMiss | None:
        """The answer where a far-month contract is still on its old lot, else None.

        None means the table's own answer (the new lot) stands.
        """
        long_lived = expiry == switch.quarterly_from
        if traded is None:
            if long_lived:
                return LotMiss(
                    MISS_TRADE_DATE_NEEDED,
                    f"the contract expiring {expiry:%d %b %Y} changed lot size on a trade "
                    "date, and this trade has none",
                )
            return None
        if traded > switch.through_day:
            return None
        if traded >= switch.new_contracts_from and not long_lived:
            if cycle in _LONG_LIVED:
                long_lived = True
            elif cycle in ENTRY_CYCLES:
                return None  # a new weekly or monthly: the table's new lot stands
            else:
                return LotMiss(
                    MISS_KIND_UNREADABLE,
                    f"a contract expiring {expiry:%d %b %Y} traded on {traded:%d %b %Y} "
                    "has one lot size if it is quarterly and another if it is monthly, "
                    "and the row does not say which it is",
                )
        # The era of the old lot that the switch ends: the latest entry of that lot starting by
        # the switch day. An older era of the same lot (NIFTY's 75, before 50 and again after 25)
        # is other contracts', and a trade before this era's start is no answer of this switch.
        floor = max(
            (
                ls.from_day
                for ls in self.lot_sizes
                if ls.units == switch.before and ls.from_day <= switch.through_day
            ),
            default=date.max,
        )
        if traded < floor:
            return LotMiss(
                MISS_TRADED_EARLY,
                f"no lot size is stated for the contract expiring {expiry:%d %b %Y} "
                f"on {traded:%d %b %Y}",
            )
        return LotFound(switch.before, switch.source)

    def lot_sizes_on(self, day: date | None) -> tuple[Decimal, ...]:
        """The lot sizes in force on a day, largest first; today's when no day is given."""
        if day is None or not self.lot_sizes:
            return (self.contract_multiplier,)
        sizes = sorted({ls.units for ls in self.lot_sizes if ls.in_force_on(day)}, reverse=True)
        return tuple(sizes)

    def lot_sizes_for_expiry(self, day: date | None, expiry: date) -> tuple[Decimal, ...]:
        """The in-force sizes this expiry is not ruled out of, largest first.

        A size with no stated boundary stays in, because nothing rules it out. So with
        no boundaries this is every size in force, as it is by date alone.
        """
        if day is None:
            return ()
        sizes = {
            ls.units for ls in self.lot_sizes if ls.in_force_on(day) and not ls.rules_out(expiry)
        }
        return tuple(sorted(sizes, reverse=True))

    def states_expiries_on(self, day: date | None) -> bool:
        """Whether a stated boundary could decide between the sizes in force on a day."""
        if day is None:
            return False
        return any(
            ls.in_force_on(day) and (ls.expiries_from or ls.expiries_until) for ls in self.lot_sizes
        )

    @property
    def key(self) -> tuple[str, str]:
        return (self.exchange, self.symbol)

    @property
    def covers_segment(self) -> bool:
        return self.symbol == SEGMENT_WILDCARD

    def timezone(self) -> ZoneInfo:
        return ZoneInfo(self.timezone_name)


def _decimal_from_string(raw: Any, field: str, where: str) -> Decimal:
    if not isinstance(raw, str):
        raise InvalidProfile(
            f"{where}: {field} must be a quoted string, not {type(raw).__name__} -- "
            "a YAML float has already lost precision (ctr_v1: money is Decimal)"
        )
    try:
        value = Decimal(raw)
    except InvalidOperation as exc:
        raise InvalidProfile(f"{where}: {field} is not a number: {raw!r}") from exc
    if value <= 0:
        raise InvalidProfile(f"{where}: {field} must be positive, got {value}")
    return value


def _time_from_string(raw: Any, field: str, where: str) -> time:
    if not isinstance(raw, str):
        raise InvalidProfile(f"{where}: {field} must be a quoted HH:MM string")
    try:
        hour, minute = (int(part) for part in raw.split(":"))
        return time(hour, minute)
    except ValueError as exc:
        raise InvalidProfile(f"{where}: {field} is not HH:MM: {raw!r}") from exc


def _date_from(raw: Any, field: str, where: str) -> date:
    if isinstance(raw, date):
        return raw
    if isinstance(raw, str):
        try:
            return date.fromisoformat(raw)
        except ValueError as exc:
            raise InvalidProfile(f"{where}: {field} is not YYYY-MM-DD: {raw!r}") from exc
    raise InvalidProfile(f"{where}: {field} must be a date")


def _optional_date(entry: dict, key: str, field: str, where: str) -> date | None:
    return None if entry.get(key) is None else _date_from(entry[key], f"{field}.{key}", where)


def _lot_sizes(
    raw: Any, multiplier: Decimal, where: str, by_expiry: bool = False
) -> tuple[LotSize, ...]:
    """Parse ``lot_sizes``; the open-ended entry must agree with contract_multiplier.

    Under ``by_expiry`` each entry must also say where it came from and where its expiries
    start, and two entries that cover one expiry must each name a different cycle.
    """
    if raw is None:
        return ()
    if not isinstance(raw, list) or not raw:
        raise InvalidProfile(f"{where}: lot_sizes must be a non-empty list")
    out: list[LotSize] = []
    for i, entry in enumerate(raw):
        if not isinstance(entry, dict) or "units" not in entry or "from" not in entry:
            raise InvalidProfile(f"{where}: lot_sizes[{i}] needs units and from")
        unknown = set(entry) - _LOT_SIZE_FIELDS
        if unknown:
            raise InvalidProfile(f"{where}: lot_sizes[{i}] has unknown {sorted(unknown)}")
        units = _decimal_from_string(entry["units"], f"lot_sizes[{i}].units", where)
        from_day = _date_from(entry["from"], f"lot_sizes[{i}].from", where)
        until_day = None
        if entry.get("until") is not None:
            until_day = _date_from(entry["until"], f"lot_sizes[{i}].until", where)
            if until_day < from_day:
                raise InvalidProfile(f"{where}: lot_sizes[{i}] ends before it starts")
        expiries_from = _optional_date(entry, "expiries_from", f"lot_sizes[{i}]", where)
        expiries_until = _optional_date(entry, "expiries_until", f"lot_sizes[{i}]", where)
        if expiries_from and expiries_until and expiries_until < expiries_from:
            raise InvalidProfile(f"{where}: lot_sizes[{i}] covers no expiry")
        source = entry.get("source")
        cycle = entry.get("cycle")
        listed_from = _optional_date(entry, "listed_from", f"lot_sizes[{i}]", where)
        listed_source = entry.get("listed_source")
        if listed_from is not None and not by_expiry:
            raise InvalidProfile(
                f"{where}: lot_sizes[{i}].listed_from is only for a profile keyed by_expiry"
            )
        if listed_from is not None and until_day is not None and listed_from > until_day:
            raise InvalidProfile(f"{where}: lot_sizes[{i}] is listed after it ends")
        if (listed_from is None) != (listed_source is None) or (
            listed_source is not None
            and (not isinstance(listed_source, str) or not listed_source.strip())
        ):
            raise InvalidProfile(
                f"{where}: lot_sizes[{i}] states listed_from and listed_source together, "
                "the source being the NSE circular or file that names the day"
            )
        if source is not None and (not isinstance(source, str) or not source.strip()):
            raise InvalidProfile(f"{where}: lot_sizes[{i}].source must be text naming the circular")
        if cycle is not None and (not by_expiry or cycle not in ENTRY_CYCLES):
            raise InvalidProfile(
                f"{where}: lot_sizes[{i}].cycle is only for a profile keyed by_expiry, "
                f"and must be one of {sorted(ENTRY_CYCLES)}"
            )
        if by_expiry and not source:
            raise InvalidProfile(
                f"{where}: lot_sizes[{i}] needs a source: the circular and its date"
            )
        if by_expiry and expiries_from is None:
            raise InvalidProfile(
                f"{where}: lot_sizes[{i}] needs expiries_from, or it would cover every earlier "
                "expiry and read the nearest value"
            )
        out.append(
            LotSize(
                units=units,
                from_day=from_day,
                until_day=until_day,
                expiries_from=expiries_from,
                expiries_until=expiries_until,
                source=source,
                cycle=cycle,
                listed_from=listed_from,
                listed_source=listed_source,
            )
        )
    if by_expiry:
        _require_cycles_where_expiries_overlap(out, where)
    current = [ls for ls in out if ls.until_day is None]
    if len(current) != 1:
        raise InvalidProfile(f"{where}: exactly one lot_sizes entry may be open-ended (no until)")
    if current[0].units != multiplier:
        raise InvalidProfile(
            f"{where}: contract_multiplier {multiplier} must equal the open-ended "
            f"lot_sizes entry {current[0].units} -- one current lot size, stated once"
        )
    return tuple(out)


def _require_cycles_where_expiries_overlap(entries: list[LotSize], where: str) -> None:
    """Where two entries cover one expiry, each must say which cycle it answers for."""
    for i, first in enumerate(entries):
        for second in entries[i + 1 :]:
            # only called for by_expiry entries, each of which has expiries_from (checked above)
            starts = max(cast(date, first.expiries_from), cast(date, second.expiries_from))
            ends = [e for e in (first.expiries_until, second.expiries_until) if e is not None]
            if ends and starts > min(ends):
                continue
            if not first.cycle or not second.cycle or first.cycle == second.cycle:
                raise InvalidProfile(
                    f"{where}: the {first.units} and {second.units} entries cover some of the "
                    "same expiries, so each must name a different cycle (weekly or monthly)"
                )


def _lot_switches(raw: Any, sizes: tuple[LotSize, ...], where: str) -> tuple[LotSwitch, ...]:
    """Parse ``lot_switches``: far-month contracts that change lot on a trade date."""
    if raw is None:
        return ()
    if not isinstance(raw, list) or not raw:
        raise InvalidProfile(f"{where}: lot_switches must be a non-empty list")
    known = {ls.units for ls in sizes}
    out: list[LotSwitch] = []
    for i, entry in enumerate(raw):
        label = f"lot_switches[{i}]"
        if not isinstance(entry, dict):
            raise InvalidProfile(f"{where}: {label} must be a mapping")
        unknown = set(entry) - _LOT_SWITCH_FIELDS
        missing = _LOT_SWITCH_FIELDS - set(entry)
        if unknown or missing:
            raise InvalidProfile(
                f"{where}: {label} has unknown {sorted(unknown)} and lacks {sorted(missing)}"
            )
        before = _decimal_from_string(entry["before"], f"{label}.before", where)
        after = _decimal_from_string(entry["after"], f"{label}.after", where)
        if before == after or not {before, after} <= known:
            raise InvalidProfile(
                f"{where}: {label} must name two different sizes that lot_sizes has"
            )
        source = entry["source"]
        if not isinstance(source, str) or not source.strip():
            raise InvalidProfile(f"{where}: {label}.source must be text naming the circular")
        through = _date_from(entry["through"], f"{label}.through", where)
        new_from = _date_from(entry["new_contracts_from"], f"{label}.new_contracts_from", where)
        if new_from > through + timedelta(days=1):
            raise InvalidProfile(f"{where}: {label} has new contracts after the switch day")
        out.append(
            LotSwitch(
                through_day=through,
                before=before,
                after=after,
                new_contracts_from=new_from,
                quarterly_from=_date_from(
                    entry["quarterly_from"], f"{label}.quarterly_from", where
                ),
                source=source,
            )
        )
    return tuple(out)


_READ: dict[Path, tuple[tuple[int, int], InstrumentProfile]] = {}
"""Each profile file as last read, with the file's (modified time, size) when it was read."""


def load_one(path: Path) -> InstrumentProfile:
    """One profile file, read again only when the file has changed since it was last read.

    A profile is frozen, so every caller can share the one read: pages that list every profile
    on each request (Home reads them several times) no longer parse every file each time."""
    path = Path(path)
    stat = path.stat()
    stamp = (stat.st_mtime_ns, stat.st_size)
    hit = _READ.get(path)
    if hit is not None and hit[0] == stamp:
        return hit[1]
    profile = _read_one(path)
    _READ[path] = (stamp, profile)
    return profile


def _read_one(path: Path) -> InstrumentProfile:
    """Parse one profile file, refusing anything incomplete or imprecise."""
    where = path.name
    try:
        raw = yaml.safe_load(path.read_text())
    except yaml.YAMLError as exc:
        raise InvalidProfile(f"{where}: not valid YAML") from exc
    if not isinstance(raw, dict):
        raise InvalidProfile(f"{where}: expected a mapping")

    missing = [field for field in _REQUIRED if field not in raw]
    if missing:
        raise InvalidProfile(f"{where}: missing {', '.join(missing)}")

    expiry_rule = raw["expiry_rule"]
    if expiry_rule not in KNOWN_EXPIRY_RULES:
        raise InvalidProfile(
            f"{where}: expiry_rule {expiry_rule!r} is not implemented; "
            f"known rules are {sorted(KNOWN_EXPIRY_RULES)}"
        )

    timezone_name = raw["timezone"]
    try:
        ZoneInfo(timezone_name)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise InvalidProfile(f"{where}: timezone {timezone_name!r} is not an IANA zone") from exc

    session_start = _time_from_string(raw["session_start"], "session_start", where)
    session_end = _time_from_string(raw["session_end"], "session_end", where)
    if session_start >= session_end:
        raise InvalidProfile(f"{where}: session_start must precede session_end")

    version = raw["version"]
    if not isinstance(version, str) or not version:
        raise InvalidProfile(f"{where}: version must be a non-empty quoted string")

    symbol = str(raw["symbol"])
    segment = raw.get("segment")
    if symbol == SEGMENT_WILDCARD:
        if segment not in KNOWN_SEGMENTS:
            raise InvalidProfile(
                f"{where}: a profile for every symbol on an exchange must name the "
                f"segment it covers, one of {sorted(KNOWN_SEGMENTS)}"
            )
        if segment == "EQ" and expiry_rule != "none":
            raise InvalidProfile(f"{where}: cash equity has no expiry; expiry_rule must be none")
    elif segment is not None:
        raise InvalidProfile(
            f"{where}: segment is only for a profile whose symbol is {SEGMENT_WILDCARD!r}; "
            "a named instrument's segment comes from the trade, not the profile"
        )

    multiplier = _decimal_from_string(raw["contract_multiplier"], "contract_multiplier", where)
    lot_rule = raw.get("lot_rule")
    if lot_rule is not None and lot_rule != BY_EXPIRY:
        raise InvalidProfile(
            f"{where}: lot_rule {lot_rule!r} is not implemented; use {BY_EXPIRY!r}"
        )
    if raw.get("lot_switches") is not None and lot_rule != BY_EXPIRY:
        raise InvalidProfile(
            f"{where}: lot_switches belong to a profile whose lot_rule is {BY_EXPIRY}"
        )
    lot_sizes = _lot_sizes(raw.get("lot_sizes"), multiplier, where, by_expiry=lot_rule == BY_EXPIRY)
    if lot_rule == BY_EXPIRY and not lot_sizes:
        raise InvalidProfile(f"{where}: a profile keyed {BY_EXPIRY} needs lot_sizes")
    return InstrumentProfile(
        exchange=str(raw["exchange"]),
        symbol=symbol,
        version=version,
        contract_multiplier=multiplier,
        tick_size=_decimal_from_string(raw["tick_size"], "tick_size", where),
        currency_per_point=_decimal_from_string(
            raw["currency_per_point"], "currency_per_point", where
        ),
        currency=str(raw["currency"]),
        timezone_name=str(timezone_name),
        session_start=session_start,
        session_end=session_end,
        expiry_rule=str(expiry_rule),
        segment=None if segment is None else str(segment),
        lot_sizes=lot_sizes,
        lot_rule=lot_rule,
        lot_switches=_lot_switches(raw.get("lot_switches"), lot_sizes, where),
        month_expiry=_month_expiry(raw.get("month_expiry"), where),
    )


def _month_expiry(raw: Any, where: str) -> mx.MonthExpiry | None:
    if raw is None:
        return None
    try:
        return mx.parse(raw, where)
    except mx.InvalidRule as exc:
        raise InvalidProfile(str(exc)) from exc


SHIPPED = Path(__file__).resolve().parent
"""Where the shipped profiles live."""


@cache
def shipped() -> dict[tuple[str, str], InstrumentProfile]:
    """The shipped profiles, read once."""
    return load_all(SHIPPED)


def load_all(directory: Path) -> dict[tuple[str, str], InstrumentProfile]:
    """Every profile in a directory, keyed by (exchange, symbol)."""
    profiles: dict[tuple[str, str], InstrumentProfile] = {}
    for path in sorted(Path(directory).glob("*.yaml")):
        profile = load_one(path)
        if profile.key in profiles:
            raise InvalidProfile(f"{path.name}: duplicate profile for {profile.key}")
        profiles[profile.key] = profile
    return profiles


def get(
    profiles: dict[tuple[str, str], InstrumentProfile], exchange: str, symbol: str
) -> InstrumentProfile:
    try:
        return profiles[(exchange, symbol)]
    except KeyError:
        raise UnknownInstrument(
            f"no instrument profile for {exchange}:{symbol} -- add one rather than "
            "defaulting a multiplier (PRD section 9)"
        ) from None


def lookup(
    profiles: dict[tuple[str, str], InstrumentProfile],
    exchange: str,
    symbol: str,
    segment: object,
) -> InstrumentProfile | None:
    """The profile for a trade, or None when there is none to be had.

    The instrument's own profile first. Failing that, the exchange's segment
    profile, and only when the trade's segment is the one it covers: an NSE share
    resolves to NSE cash equity, an NSE option with no file of its own does not.
    ``segment`` may be the enum or its value; the stored row carries the value.
    """
    segment_value = getattr(segment, "value", segment)
    exact = profiles.get((exchange, symbol))
    # A named share's profile is its options' and futures' (RELIANCE, lot 500). A share
    # bought outright is not that contract: it is cash equity, so it goes to the
    # segment profile below (TICKET-895: 10 RELIANCE shares are not 1/50th of a lot).
    if exact is not None and not (segment_value == "EQ" and exact.expiry_rule != "none"):
        return exact
    wildcard = profiles.get((exchange, SEGMENT_WILDCARD))
    if wildcard is None:
        return None
    if wildcard.segment == segment_value:
        return wildcard
    return None


def exchange_timezone(
    profiles: dict[tuple[str, str], InstrumentProfile], exchange: str
) -> ZoneInfo | None:
    """The exchange's own clock, for a contract on it that has no profile of its own.

    A stock option without a profile still trades on its exchange's clock, so its trading day
    and times can be read; nothing else is taken (no lot, multiplier or tick: those are the
    contract's own, and its size is then in units). Only where every profile on the exchange
    keeps one timezone; an exchange with none, or with two, has no clock to lend.
    """
    zones = {p.timezone_name for p in profiles.values() if p.exchange == exchange}
    return ZoneInfo(next(iter(zones))) if len(zones) == 1 else None


def versions_used(used: list[InstrumentProfile]) -> dict[str, str]:
    """What an import records, so its reconstruction can be reproduced later."""
    return {f"{p.exchange}:{p.symbol}": p.version for p in used}


def month_only_expiry(
    profile: InstrumentProfile, kind: str, year: int, month: int, is_open: mx.IsOpen | None = None
) -> date:
    """The day ``profile``'s ``kind`` (``futures`` or ``options``) contract of a month expires.

    For a contract written with its month and no day. Worked out from the profile's cited rule
    and the exchange's own days (``services.shared.market.closures.calendars``), never guessed:
    :class:`month_expiry.NotHeld` says why when it cannot be.
    """
    if profile.month_expiry is None:
        raise mx.NotHeld(
            f"no rule is held for the day a {profile.exchange} {profile.symbol} contract "
            "named only by its month expires"
        )
    if is_open is not None:
        return mx.expiry(profile.month_expiry, kind, (year, month), is_open)
    calendar = closures.calendars().get(profile.exchange)
    if calendar is None:
        raise mx.NotHeld(f"{profile.exchange}'s trading days are not held")
    first = _first_whole_month(calendar.first)
    if (year, month) < first:
        raise mx.NotHeld(
            f"{profile.exchange}'s expiry days before {_month_words(first)} aren't held in "
            "Scope yet"
        )
    try:
        return mx.expiry(profile.month_expiry, kind, (year, month), _business_day(calendar))
    except mx.DayNotHeld as exc:
        if exc.day <= calendar.through:
            raise
        after = calendar.through + timedelta(days=1)
        raise mx.NotHeld(
            f"{profile.exchange}'s {exc.day.year} holiday list isn't held in Scope yet, so its "
            f"trading days from {after.day} {after:%b %Y} aren't known"
        ) from exc


def _first_whole_month(first: date) -> tuple[int, int]:
    """The first contract month whose every day the calendar speaks for."""
    if first.day == 1:
        return first.year, first.month
    return (first.year + 1, 1) if first.month == 12 else (first.year, first.month + 1)


def _month_words(month: tuple[int, int]) -> str:
    """``2026`` for a January (a trader reads "before 2026"), else ``March 2026``."""
    return str(month[0]) if month[1] == 1 else f"{date(*month, 1):%B %Y}"


def _business_day(calendar: closures.Calendar) -> mx.IsOpen:
    """A weekday the exchange held a session. A weekend session (a budget day, muhurat) is
    not a business day: MCX's Gold Mini January 2026 option expired on 29 Jan 2026, three
    business days before 3 Feb, not counting the budget-day session of Sunday 1 Feb 2026."""

    def is_open(day: date) -> bool | None:
        known = calendar.is_open(day)
        return known if known is None or day.weekday() < 5 else False

    return is_open
