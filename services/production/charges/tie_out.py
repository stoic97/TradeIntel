"""His broker's own charges beside the ones Scope works out from the published rates.

Some broker files state what the broker charged, row by row (Dhan's Global Transactions:
brokerage, GST, STT, SEBI fees, stamp duty, transaction charges and other charges). Where his
record was read from such a file, the charges page sets the file's totals beside the rate
table's for the same trades, one row per charge, with the difference: the file's figure less
Scope's. Within one rupee a row reads "matches". Nothing here says why two figures differ.

**What each side covers.** The file's side is every row the reader read (a row it refused is
in no figure). Scope's side is every trade the record closed, priced by ``compute.trip_charges``
on the published rates, each side one executed order, as at import. A position still open at
the end of the file was charged by the broker on its opening side and is in no closed trade,
so the page says what each side covers rather than leaving it to be guessed.

**Rows.** STT and CTT are one row: the file has one STT column for both, and Scope prices
NSE's STT and MCX's CTT apart. The exchange's transaction charge and NSE's IPFT are one row for
the same reason. "Other charges" has no rate of Scope's own: it is shown with no figure of
Scope's and no difference.

A new reader plugs in by adding its format to ``READERS``: its broker, its parse function and
which of its columns is which charge.
"""

from __future__ import annotations

import csv
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from decimal import Decimal

from services.production.charges import compute
from services.production.ctr.adapters import dhan_global, table
from services.production.ctr.adapters.base import ParseResult
from services.production.ctr.intake import pipeline as pl

ZERO = Decimal(0)
MATCH_WITHIN = Decimal(1)
"""A row whose two figures are this close or closer reads "matches"."""


@dataclass(frozen=True)
class Reader:
    """A file format that states its charges."""

    broker: str  # the key the rate table prices brokerage by
    broker_name: str  # as the page names it
    parse: Callable[..., ParseResult]
    columns: Mapping[str, str]  # the file's column -> the row it is added to


READERS: dict[str, Reader] = {
    dhan_global.FORMAT_ID: Reader(
        broker="dhan",
        broker_name="Dhan",
        parse=dhan_global.parse,
        columns={
            "Brokerage": "BROKERAGE",
            "GST": "GST",
            "STT": "STT",
            "SEBI Fees": "SEBI",
            "Stamp Duty": "STAMP",
            "Txn. Charges": "EXCHANGE",
            "Oth. Charges": "OTHER",
        },
    ),
}

ROWS: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("BROKERAGE", "Brokerage", ("BROKERAGE",)),
    ("STT", "STT / CTT", ("STT", "CTT")),
    ("EXCHANGE", "Exchange transaction charges", ("EXCHANGE", "IPFT")),
    ("SEBI", "SEBI fee", ("SEBI",)),
    ("STAMP", "Stamp duty", ("STAMP",)),
    ("GST", "GST", ("GST",)),
    ("OTHER", "Other charges", ()),
)
"""Each row: its key, its name as a contract note writes it, and the rate table's components
added up into it (none for a charge Scope has no rate for)."""


@dataclass(frozen=True)
class Row:
    key: str
    name: str
    stated: Decimal  # the file's figure
    ours: Decimal | None  # Scope's, from the rates; None where Scope has no rate for it
    difference: Decimal | None  # stated - ours

    @property
    def matches(self) -> bool:
        return self.difference is not None and abs(self.difference) <= MATCH_WITHIN

    @property
    def gap(self) -> Decimal | None:
        """The difference's size, as the page prints it beside its sign."""
        return None if self.difference is None else abs(self.difference)

    @property
    def gap_sign(self) -> str:
        """The difference's sign as the page prints it: a minus or a plus."""
        return "\u2212" if self.difference is not None and self.difference < 0 else "+"


def reader_for(format_id: str) -> Reader | None:
    return READERS.get(format_id)


def stated(format_id: str, content: bytes, *, raw_hash: str) -> dict[str, Decimal] | None:
    """The file's own charges, one total per row key, over the rows its reader reads; None
    for a format that states no charges."""
    reader = READERS.get(format_id)
    if reader is None:
        return None
    # Lines, never the text itself: a reader takes a lone string for a path first.
    lines = pl.text_of(content).splitlines()
    refused = {r.row for r in reader.parse(lines, trader_id="tie-out", raw_hash=raw_hash).rejected}
    rows = csv.reader(lines)
    header = [h.strip().lstrip("\ufeff") for h in next(rows)]
    totals = {key: ZERO for key in dict.fromkeys(reader.columns.values())}
    offset = 1  # the header; a row's number counts the lines that hold something, as the reader's
    for values in rows:
        if not any(v.strip() for v in values):
            continue
        offset += 1
        if offset in refused:
            continue
        cells = dict(zip(header, values, strict=False))
        for column, key in reader.columns.items():
            totals[key] += table.number(cells[column], column)
    return totals


def ours(trips: list, broker: str, own: Decimal | None = None) -> dict[str, Decimal]:
    """The rate table's charges on these closed trades, by component, priced as at import
    (each side one executed order). A trade the rate table doesn't reach adds nothing."""
    totals: dict[str, Decimal] = {}
    for t in trips:
        if t.entry_ts is None or t.exit_ts is None or not t.quantity:
            continue
        got = compute.trip_charges(
            broker=broker,
            exchange=t.exchange,
            segment=t.segment,
            direction=t.direction,
            entry_ts=t.entry_ts,
            exit_ts=t.exit_ts,
            quantity=t.quantity,
            entry_price=t.entry_price,
            exit_price=t.exit_price,
            own=own,
            settled_at_expiry=bool(t.held_to_expiry),
        )
        if got.covered:
            for component, amount in got.by_component.items():
                totals[component] = totals.get(component, ZERO) + amount
    return totals


def tie_out(stated: Mapping[str, Decimal], ours: Mapping[str, Decimal]) -> tuple[Row, ...]:
    """One row per charge either side has, in a contract note's order."""
    out: list[Row] = []
    for key, name, components in ROWS:
        has_ours = any(c in ours for c in components)
        if key not in stated and not has_ours:
            continue
        mine = sum((ours.get(c, ZERO) for c in components), ZERO) if components else None
        theirs = stated.get(key, ZERO)
        out.append(Row(key, name, theirs, mine, None if mine is None else theirs - mine))
    return tuple(out)
