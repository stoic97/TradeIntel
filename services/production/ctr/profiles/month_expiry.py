"""The day a contract named only by its month expires, by the exchange's own rule.

Some brokers write a contract with its month and no day: Fyers writes an MCX option as
underlying, year, month, strike and side (``CRUDEOIL26DEC7900CE``). The day it expires is set
by the exchange, per commodity, in its contract specification. A profile carries that rule in
its ``month_expiry`` block, each rule cited with the exchange's document and the day it was
read, and this module works the day out from it.

**The exchange's days are read, never assumed.** A business day is a weekday MCX holds a
session, from the calendar ``services.shared.market.closures.calendars`` keeps (MCX's own
holiday circulars and the sessions file); the registry passes it in. A partial holiday, one
session shut and the other open, is a business day: MCX's crude options of January 2026 expired
on 14 Jan, two business days before the future's 16 Jan counting 15 Jan, a day MCX's morning
session was shut. A day the calendar cannot speak for is never taken as open or shut: the
contract is refused with that reason.

**Nothing is guessed.** A month outside every rule's held months, a month the exchange's listing
does not name, or a day outside the calendar is a :class:`NotHeld` with its reason.

Rules (``rule:`` in the block):

* ``day_of_month``: the given day of the contract month, or the business day before it when
  MCX holds no session then; only in the months listed (``months``), when listed.
* ``last_day_of_month``: the month's last calendar day, or the business day before it.
* ``business_days_before_futures``: ``business_days`` business days before the expiry of the
  underlying future (``underlying: same_month`` or ``next_futures_month``).
* ``business_days_before_tender``: ``business_days`` business days before the first business
  day of the underlying future's tender period, which is its last ``tender_days`` business
  days, the expiry day included.
* ``nth_last_business_day``: the month's ``n``-th last business day.
* ``listed``: the exchange lists each contract's day; only a listed month is held.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

FUTURES, OPTIONS = "futures", "options"
KINDS = (FUTURES, OPTIONS)

DAY_OF_MONTH = "day_of_month"
LAST_DAY_OF_MONTH = "last_day_of_month"
BEFORE_FUTURES = "business_days_before_futures"
BEFORE_TENDER = "business_days_before_tender"
NTH_LAST = "nth_last_business_day"
LISTED = "listed"
RULES = frozenset(
    {DAY_OF_MONTH, LAST_DAY_OF_MONTH, BEFORE_FUTURES, BEFORE_TENDER, NTH_LAST, LISTED}
)
FUTURES_RULES = frozenset({DAY_OF_MONTH, LAST_DAY_OF_MONTH, LISTED})

SAME_MONTH, NEXT_FUTURES_MONTH = "same_month", "next_futures_month"
UNDERLYINGS = frozenset({SAME_MONTH, NEXT_FUTURES_MONTH})

IsOpen = Callable[[date], "bool | None"]
"""Whether the exchange held a session that day, or None for a day nobody has said."""


class InvalidRule(ValueError):
    """A ``month_expiry`` block that cannot be read: refused at load time."""


class NotHeld(Exception):
    """The contract's day cannot be worked out from what Scope holds; the message says why."""


class DayNotHeld(NotHeld):
    """A day the exchange's calendar cannot speak for: the caller, who knows the calendar's
    span, can say which end it fell off."""

    def __init__(self, day: date) -> None:
        super().__init__(f"MCX's trading days are not held for {day.isoformat()}")
        self.day = day


Month = tuple[int, int]


def _month(raw: Any, where: str) -> Month:
    text = str(raw)
    try:
        year, month = (int(p) for p in text.split("-"))
        date(year, month, 1)
    except ValueError as exc:
        raise InvalidRule(f"{where}: {text!r} is not a month written YYYY-MM") from exc
    return year, month


def _day(raw: Any, where: str) -> date:
    if isinstance(raw, date):
        return raw
    try:
        return date.fromisoformat(str(raw))
    except ValueError as exc:
        raise InvalidRule(f"{where}: {raw!r} is not a date written YYYY-MM-DD") from exc


def _positive(raw: Any, name: str, where: str) -> int:
    if not isinstance(raw, int) or isinstance(raw, bool) or raw < 1:
        raise InvalidRule(f"{where}: {name} must be a whole number above zero")
    return raw


@dataclass(frozen=True)
class Rule:
    """One kind of contract's rule (futures or options), as the exchange states it."""

    rule: str
    held_from: Month
    source: str
    read_on: date
    held_until: Month | None = None
    day: int | None = None
    months: frozenset[int] | None = None
    business_days: int | None = None
    tender_days: int | None = None
    n: int | None = None
    underlying: str | None = None
    listed: dict[Month, date] = field(default_factory=dict)

    def holds(self, month: Month) -> bool:
        return self.held_from <= month and (self.held_until is None or month <= self.held_until)


@dataclass(frozen=True)
class MonthExpiry:
    """A profile's ``month_expiry`` block: each kind's rules, by the months they hold for."""

    rules: dict[str, tuple[Rule, ...]]

    def rule_for(self, kind: str, month: Month) -> Rule | None:
        found = [r for r in self.rules.get(kind, ()) if r.holds(month)]
        return found[0] if len(found) == 1 else None


_FIELDS = frozenset(
    {
        "rule",
        "held_from",
        "held_until",
        "source",
        "read_on",
        "day",
        "months",
        "business_days",
        "tender_days",
        "n",
        "underlying",
        "listed",
    }
)


def _rule(raw: Any, kind: str, where: str) -> Rule:
    if not isinstance(raw, dict):
        raise InvalidRule(f"{where}: each {kind} rule is a mapping")
    unknown = set(raw) - _FIELDS
    if unknown:
        raise InvalidRule(f"{where}: unknown field(s) {sorted(unknown)}")
    name = raw.get("rule")
    allowed = FUTURES_RULES if kind == FUTURES else RULES
    if name not in allowed:
        raise InvalidRule(f"{where}: {kind} rule {name!r} is not one of {sorted(allowed)}")
    source = raw.get("source")
    if not isinstance(source, str) or not source.strip():
        raise InvalidRule(f"{where}: every rule cites its source (the exchange's document)")
    if "read_on" not in raw:
        raise InvalidRule(f"{where}: every rule says the day its source was read (read_on)")
    if "held_from" not in raw:
        raise InvalidRule(f"{where}: every rule says the first contract month it holds for")
    held_from = _month(raw["held_from"], where)
    held_until = _month(raw["held_until"], where) if "held_until" in raw else None
    if held_until is not None and held_until < held_from:
        raise InvalidRule(f"{where}: held_until comes before held_from")
    out: dict[str, Any] = {
        "rule": name,
        "held_from": held_from,
        "held_until": held_until,
        "source": " ".join(source.split()),
        "read_on": _day(raw["read_on"], where),
    }
    if name == DAY_OF_MONTH:
        day = _positive(raw.get("day"), "day", where)
        if day > 28:
            raise InvalidRule(f"{where}: a day past the 28th is not in every month")
        out["day"] = day
    if name in (DAY_OF_MONTH, LAST_DAY_OF_MONTH) and "months" in raw:
        months = raw["months"]
        if (
            not isinstance(months, list)
            or not months
            or not all(isinstance(m, int) and 1 <= m <= 12 for m in months)
        ):
            raise InvalidRule(f"{where}: months lists calendar months, 1 to 12")
        out["months"] = frozenset(months)
    if name in (BEFORE_FUTURES, BEFORE_TENDER):
        out["business_days"] = _positive(raw.get("business_days"), "business_days", where)
        if raw.get("underlying") not in UNDERLYINGS:
            raise InvalidRule(f"{where}: underlying must be one of {sorted(UNDERLYINGS)}")
        out["underlying"] = raw["underlying"]
    if name == BEFORE_TENDER:
        out["tender_days"] = _positive(raw.get("tender_days"), "tender_days", where)
    if name == NTH_LAST:
        out["n"] = _positive(raw.get("n"), "n", where)
    if name == LISTED:
        listed = raw.get("listed")
        if not isinstance(listed, dict) or not listed:
            raise InvalidRule(f"{where}: a listed rule lists each contract month's day")
        days = {_month(m, where): _day(d, where) for m, d in listed.items()}
        for year, month in days:
            if not held_from <= (year, month) <= (held_until or (year, month)):
                raise InvalidRule(f"{where}: {year}-{month:02d} is outside the rule's months")
        out["listed"] = days
    return Rule(**out)


def parse(raw: Any, where: str) -> MonthExpiry:
    """Read a profile's ``month_expiry`` block, refusing anything incomplete."""
    if not isinstance(raw, dict):
        raise InvalidRule(f"{where}: month_expiry is a mapping")
    unknown = set(raw) - set(KINDS)
    if unknown:
        raise InvalidRule(f"{where}: month_expiry has unknown key(s) {sorted(unknown)}")
    if FUTURES not in raw:
        raise InvalidRule(f"{where}: month_expiry needs the futures rule options are read from")
    rules: dict[str, tuple[Rule, ...]] = {}
    for kind in KINDS:
        entries = raw.get(kind)
        if entries is None:
            continue
        if not isinstance(entries, list) or not entries:
            raise InvalidRule(f"{where}: month_expiry.{kind} is a list of rules")
        parsed = tuple(_rule(e, kind, f"{where} {kind}") for e in entries)
        spans = sorted((r.held_from, r.held_until) for r in parsed)
        for (_, until), (start, _) in zip(spans, spans[1:], strict=False):
            if until is None or until >= start:
                raise InvalidRule(f"{where}: two {kind} rules hold for the same month")
        rules[kind] = parsed
    return MonthExpiry(rules)


# ---------- working the day out ----------


def _open(is_open: IsOpen, day: date) -> bool:
    known = is_open(day)
    if known is None:
        raise DayNotHeld(day)
    return known


def _on_or_before(is_open: IsOpen, day: date) -> date:
    while not _open(is_open, day):
        day -= timedelta(days=1)
    return day


def _business_days_before(is_open: IsOpen, day: date, count: int) -> date:
    while count:
        day -= timedelta(days=1)
        if _open(is_open, day):
            count -= 1
    return day


def _last_day(month: Month) -> date:
    year, m = month
    following = date(year + (m == 12), m % 12 + 1, 1)
    return following - timedelta(days=1)


def _next_month(month: Month) -> Month:
    year, m = month
    return (year + 1, 1) if m == 12 else (year, m + 1)


def _name(month: Month) -> str:
    return f"{date(*month, 1):%b %Y}"


def expiry(spec: MonthExpiry, kind: str, month: Month, is_open: IsOpen) -> date:
    """The day the ``kind`` contract of ``month`` expires, or :class:`NotHeld` with why."""
    rule = spec.rule_for(kind, month)
    if rule is None:
        raise NotHeld(f"no {kind} expiry rule is held for the {_name(month)} contract")
    if rule.rule == LISTED:
        if month not in rule.listed:
            raise NotHeld(f"the exchange's listing of the {_name(month)} {kind} is not held")
        return rule.listed[month]
    if rule.rule in (DAY_OF_MONTH, LAST_DAY_OF_MONTH):
        if rule.months is not None and month[1] not in rule.months:
            raise NotHeld(f"no {kind} contract expires in {_name(month)}")
        named = _last_day(month) if rule.day is None else date(*month, rule.day)
        return _on_or_before(is_open, named)
    if rule.rule == NTH_LAST:
        assert rule.n is not None
        last = _on_or_before(is_open, _last_day(month))
        return _business_days_before(is_open, last, rule.n - 1)
    future = expiry(spec, FUTURES, _underlying(spec, rule, month), is_open)
    assert rule.business_days is not None
    if rule.rule == BEFORE_TENDER:
        assert rule.tender_days is not None
        tender_start = _business_days_before(is_open, future, rule.tender_days - 1)
        return _business_days_before(is_open, tender_start, rule.business_days)
    return _business_days_before(is_open, future, rule.business_days)


def _underlying(spec: MonthExpiry, rule: Rule, month: Month) -> Month:
    """The futures month an option of ``month`` is written on."""
    if rule.underlying == SAME_MONTH:
        return month
    candidate = _next_month(month)
    for _ in range(12):
        futures = spec.rule_for(FUTURES, candidate)
        if futures is None:
            break
        if futures.rule == LISTED and candidate in futures.listed:
            return candidate
        if futures.rule != LISTED and (futures.months is None or candidate[1] in futures.months):
            return candidate
        candidate = _next_month(candidate)
    raise NotHeld(f"the future the {_name(month)} option is written on is not held")
