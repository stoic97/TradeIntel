"""What one line of a record counts: a trade, or one contract's whole day.

Most files give one line per trade, so a count of lines is a count of trades. Dhan's Global
Transactions file gives one line per contract per day, with that day's buys and sells added
together, so eight round trips in one contract on one day are one line. A count of its lines
is a count of contract-days, and a page that said "trades" for it would be wrong
(definitions_v1.md, "What a record counts").

The unit is decided once, by the reader that read the file (``outcomes.Adapter.unit``), and
every page that counts reads it from there: its noun, and the one line saying why.
"""

from __future__ import annotations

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
