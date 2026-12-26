"""A record's unit made current by one test is never the next test's.

``loader.load_for`` makes its record's unit current for the rest of the request reading it
(``units.use``). A request runs in a context of its own, so in the app that is all it does. A test
that calls the loader directly runs in the test's own context, so a Global record's
contract-days stayed current for whichever test ran next on that worker, and a trade record's
page said "contract-days" (seen in CI as a different failing page on each run).
"""

from __future__ import annotations

import pytest

from services.production.ctr.adapters import units


@pytest.mark.xdist_group("record-unit-isolation")
def test_a_test_that_reads_a_global_record_makes_contract_days_current():
    units.use(units.CONTRACT_DAY)
    assert units.current() is units.CONTRACT_DAY


@pytest.mark.xdist_group("record-unit-isolation")
def test_the_next_test_counts_trades_again():
    assert units.current() is units.TRADE
