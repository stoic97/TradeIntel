"""A record's unit set by one test never leaks into the next.

``loader.load_for`` makes a record's unit current with ``units.use``. In a request that lasts
for the request; called straight from a test it would stay set for every later test in the
worker, so a count of trades would read in contract-days. The two tests below run in file
order: the first leaves contract-days set, the second must still start from trades.
"""

from services.production.ctr.adapters import units


def test_a_test_may_set_contract_days():
    units.use(units.CONTRACT_DAY)
    assert units.noun(1) == "contract-day"


def test_the_next_test_starts_from_trades():
    assert units.current() is units.TRADE
    assert units.noun(1) == "trade"
