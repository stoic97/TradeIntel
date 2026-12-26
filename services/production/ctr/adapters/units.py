"""What one line of a record counts: a trade, or one contract's whole day.

Most files give one line per trade, so a count of lines is a count of trades. Dhan's Global
Transactions file gives one line per contract per day, with that day's buys and sells added
together, so eight round trips in one contract on one day are one line. A count of its lines
is a count of contract-days, and a page that said "trades" for it would be wrong
(definitions_v1.md, "What a record counts").

The unit is decided once, from the record's days (``outcomes.unit_of``, ``of_days``): a day
whose lines have no times is one line per contract per day. Every page that counts reads it from
there: its noun, and the one line saying why.

The record's unit is made ``current`` where its trips are loaded (``loader.load_for``, which
every record page reads through), and a page is drawn under ``counting`` its record's unit
(``routes_identity.page``). So every count a sentence builder or a template writes takes its
noun from ``noun``, inside a macro too. No rendered text is rewritten afterwards: a trader's own
words (a note, a journal answer, a rule's name) are printed exactly as he wrote them.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass


@dataclass(frozen=True)
class Unit:
    one: str
    """The noun for one: "trade"."""
    many: str
    """The noun for any other count: "trades"."""
    single_trades: bool
    """Whether each line is one trade. Where it isn't, a figure that needs single trades (time
    of day, back-in times, the after-a-loss sequence, holding time, losing runs) is left out."""
    line: str = ""
    """Said once on a page that counts, where the unit isn't a trade: why it isn't."""
    days: int = 0
    """For a record that mixes the two: how many of its days are day-level, said before
    ``line`` (``of_days``)."""

    def noun(self, n: int) -> str:
        return self.one if n == 1 else self.many


TRADE = Unit("trade", "trades", single_trades=True)

CONTRACT_DAY = Unit(
    "contract-day",
    "contract-days",
    single_trades=False,
    # D9-signed on the ticket (the founder's ruling of 19 Dec 2026).
    line=(
        "Your Dhan Global Transactions file gives one line per contract per day, so Scope "
        "counts contract-days here, not single trades. A Trade History file gives every trade."
    ),
)


MIXED_ONE = (
    "day comes from your Global Transactions file, one line per contract per day, so Scope "
    "counts contract-days on that day."
)
MIXED_MANY = (
    "days come from your Global Transactions file, one line per contract per day, so Scope "
    "counts contract-days on those days."
)
"""After the count of a record's day-level days, where its other days give single trades. The
ticket's own words, extended; pending D9."""


def of_days(day_level: int, every: int) -> Unit:
    """What a record counts, from its days: a day whose lines have no times is a day-level day
    (one line per contract per day). None, trades; every one, contract-days; some, trades, with
    the line naming how many days are contract-days."""
    if day_level == 0:
        return TRADE
    if day_level >= every:
        return CONTRACT_DAY
    line = MIXED_ONE if day_level == 1 else MIXED_MANY
    return Unit("trade", "trades", single_trades=False, line=line, days=day_level)


_CURRENT: ContextVar[Unit] = ContextVar("record_unit", default=TRADE)


def current() -> Unit:
    """The unit of the record the page being drawn counts: a trade, unless set."""
    return _CURRENT.get()


def use(unit: Unit) -> None:
    """Make a record's unit current for the rest of the request reading it (``loader.load_for``).
    A request runs in a context of its own, so the unit is never another request's."""
    _CURRENT.set(unit)


@contextmanager
def counting(unit: Unit) -> Iterator[Unit]:
    """Draw a page with its record's unit current, and put the last one back after."""
    token = _CURRENT.set(unit)
    try:
        yield unit
    finally:
        _CURRENT.reset(token)


def noun(n: object = None) -> str:
    """The current unit's noun for a count of ``n``: "trade" or "trades", "contract-day" or
    "contract-days". With no count, the noun a figure's kind is named by (the plural)."""
    unit = current()
    if n is None:
        return unit.many
    value = getattr(n, "value", n)  # a Figure counts by its value
    return unit.one if value == 1 else unit.many
