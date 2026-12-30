"""One key prints one value, on every page that prints it (TICKET-1445, rikk's first property).

The registry (``figure_registry.ENTRIES``, TICKET-1497) says where each figure is printed
(``printed_at``). For the keys below, different pages read the same figure through different code:
Home's KPI, Home's tile, the charges page. This holds them equal, as the trader reads them, over
generated records, and holds the test to the registry: every template the registry lists for the
key must have a reader here, so a page added to ``printed_at`` fails until its reader is added.

Held for ``net-pnl`` and ``before-charges``. The other keys that print on more than one page
(win rate, break-even, the averages, the medians) have no reader here yet, and are not claimed.
Nothing in this module reads the registry except ``printed_at``.
"""

from __future__ import annotations

from decimal import Decimal

from hypothesis import HealthCheck, given, settings

from services.production.api import charges_view as cv
from services.production.api import formatting
from services.production.api import home_numbers as hn
from services.production.api import home_progress as hp
from services.production.api import scope_facts as sf
from services.production.api import scope_map as sm
from services.production.charges import waterfall as W
from tests.helpers import oracle_reading as reading


def printed_at(key: str) -> set[str]:
    """The one place this test reads the registry: the templates that print ``key``."""
    from services.production.mirror import figure_registry

    entry = next(e for e in figure_registry.ENTRIES if e.key == key)
    return {place.split(": ")[0] for place in entry.printed_at}


def _record(trades: list[dict]):
    """The record's trips, its charges waterfall (each trade's charges as the file states them),
    and the context the Scope pages read."""
    trips = reading.trips_of(trades)
    entries = [
        W.TripCharge(
            trip_id=t["id"],
            trading_day=t["entry"][:10],
            gross=Decimal(t["gross"]),
            source="tradebook",
            components={"own": Decimal(t["charges"])},
        )
        for t in trades
    ]
    wf = W.build(entries, trips)
    return trips, wf, sf.record_context(trips, wf)


def _tile(trips, wf, label: str):
    shown = hn.numbers(trips, sm.trade_nets(trips), wf, gross_only=False)
    return next(t["fig"].value for t in shown["general"] if t["label"] == label)


# key -> the readers, by the template that prints it: each gives the figure as a page writes it.
READERS = {
    "net-pnl": {
        "home/_account_progress.html": lambda trips, wf, ctx: formatting.rupees(
            hp.kpis(trips)["net"]
        ),
        "home/_numbers.html": lambda trips, wf, ctx: formatting.rupees(_tile(trips, wf, "Net P&L")),
        "scope/cards/charges.html": lambda trips, wf, ctx: formatting.rupees(
            cv.view(wf, ctx)["after"]
        ),
        "scope/facts/charges.html": lambda trips, wf, ctx: formatting.rupees(cv.ends(wf)[2]),
    },
    "before-charges": {
        "scope/cards/charges.html": lambda trips, wf, ctx: formatting.rupees(
            cv.view(wf, ctx)["before"]
        ),
        "scope/facts/charges.html": lambda trips, wf, ctx: formatting.rupees(cv.ends(wf)[0]),
    },
}


def test_every_page_the_registry_lists_for_a_key_has_a_reader_here():
    for key, readers in READERS.items():
        listed = printed_at(key)
        assert listed <= set(readers), f"{key}: no reader for {sorted(listed - set(readers))}"


def test_each_key_prints_one_value_on_every_page():
    @settings(max_examples=100, deadline=None, suppress_health_check=list(HealthCheck))
    @given(reading.books())
    def check(trades):
        trips, wf, ctx = _record(trades)
        for key, readers in READERS.items():
            printed = {page: read(trips, wf, ctx) for page, read in readers.items()}
            assert len(set(printed.values())) == 1, f"{key} prints {printed}"

    check()
