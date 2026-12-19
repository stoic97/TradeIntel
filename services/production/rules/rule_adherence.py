"""Rule adherence and P&L on rule breaches, from his own rules only (definitions_v1.md 11).

Both figures are counted from the rules he set by tapping (``rules.chips``) and the kept or
broken check per trade in ``rules.adherence``: a trade is governed by the newest rule of each
kind declared before it opened, and a rule set later never reaches back. Nothing here scores
against a rule Scope chose, compares him with anyone, or names a cause.

- **Rule adherence:** of the governed trades, how many kept every rule that governed them, per
  100 governed trades, rounded half up. None before ``MINIMUM`` governed trades.
- **P&L on rule breaches:** the signed net of the governed trades that broke at least one rule. It
  can be a gain, so it is never called a cost. Each trade's net is the one every page prints
  (``nets``, from ``scope_map.trade_nets``: after the charges his file states or Scope worked out,
  where it has them), never a second net. The page says whether that net is after charges or
  before them, as the rest of the report does.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from services.production.rules import adherence as A

MINIMUM = A.VERDICT_AT
"""Governed trades before a score is said: the framework's own minimum, as the rules page uses."""


@dataclass(frozen=True)
class Governed:
    """One trade at least one of his rules governed, with the rules it broke (none if kept)."""

    trip_id: str
    trading_day: str
    opened: str
    instrument: str
    net: Decimal
    broke: tuple[str, ...]

    @property
    def kept(self) -> bool:
        return not self.broke


@dataclass(frozen=True)
class Adherence:
    rules_set: bool
    trades: tuple[Governed, ...]  # in the order they opened

    @property
    def governed(self) -> int:
        return len(self.trades)

    @property
    def kept(self) -> int:
        return sum(g.kept for g in self.trades)

    @property
    def broke(self) -> int:
        return self.governed - self.kept

    @property
    def adherence(self) -> int | None:
        """Kept every rule, per 100 governed trades, rounded half up; None before the minimum."""
        if self.governed < MINIMUM:
            return None
        share = Decimal(self.kept) * 100 / Decimal(self.governed)
        return int(share.quantize(Decimal(1), rounding=ROUND_HALF_UP))

    @property
    def breach_pnl(self) -> Decimal:
        """The signed net of the trades that broke at least one rule: a gain or a loss."""
        return sum((g.net for g in self.trades if not g.kept), Decimal(0))

    @property
    def governed_ids(self) -> frozenset[str]:
        """The trades the score and the governed count are counted over, for the trade list."""
        return frozenset(g.trip_id for g in self.trades)


def reckon(rules: list[A.Rule], trips: list, nets: Mapping[str, Decimal]) -> Adherence:
    """Every trade a rule governed, kept or broken, from ``adherence.count``'s own checks.

    ``nets`` is each trade's net as every page prints it (``scope_map.trade_nets`` of the whole
    record), so a row and the breach sum print the figure the trade prints everywhere else."""
    broke: dict[str, list[str]] = defaultdict(list)
    governed: set[str] = set()
    for count in A.count(rules, trips):
        for checked in count.trades:
            governed.add(checked.trip_id)
            if not checked.kept:
                broke[checked.trip_id].append(count.rule.text)
    rows = tuple(
        Governed(
            trip_id=t.trip_id,
            trading_day=t.trading_day,
            opened=t.entry_ts.strftime("%H:%M"),
            instrument=getattr(t, "instrument", t.trip_id),
            net=nets[t.trip_id],
            broke=tuple(sorted(broke.get(t.trip_id, ()))),
        )
        for t in sorted(trips, key=lambda t: (t.entry_ts, t.trip_id))
        if t.trip_id in governed
    )
    return Adherence(rules_set=bool(rules), trades=rows)
