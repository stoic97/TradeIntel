# ruff: noqa: DTZ001 - the series are naive IST by convention; so are these bars
"""TICKET-1267: a mapping with no stocks section, a bare one or an empty one means "no stock
underlyings", to the price layer and to the market sync.

The mappings and every price are made up.
"""

from __future__ import annotations

from datetime import date, datetime

import pytest
from sqlalchemy import select

from services.production.db import models as m
from services.production.market import fyers, sync
from services.production.prices import layer as L
from tests.unit.market.test_market_sync import (
    CAL,
    CLOSED,
    CRUDE,
    NOW,
    TODAY,
    Clock,
    FakeFyers,
    crude_session,
    db,
    nse_session,
    seed,
)

ENTRIES = """version: "9"
underlyings:
  NIFTY: {profiles: ["NSE:NIFTY"], folder: NIFTY}
  BANKNIFTY: {profiles: ["NSE:BANKNIFTY"], folder: BANKNIFTY}
  SENSEX: {profiles: ["BSE:SENSEX"], folder: SENSEX}
  CRUDEOIL: {profiles: ["MCX:CRUDEOIL"], folder: CRUDEOIL}
  GOLD: {profiles: ["MCX:GOLD"], folder: GOLD}
  SILVER: {profiles: ["MCX:SILVERM"], folder: SILVER}
  RELIANCE: {profiles: ["NSE:RELIANCE"], folder: RELIANCE}
"""
SECTIONS = {"missing": "", "bare": "stocks:\n", "empty": "stocks: {}\n"}
HELD, NEXT = date(2026, 3, 2), date(2026, 3, 3)


@pytest.fixture(params=SECTIONS)
def prices(request, tmp_path) -> L.Prices:
    mapping = tmp_path / "underlyings.yaml"
    mapping.write_text(ENTRIES + SECTIONS[request.param], encoding="utf-8")
    seed(tmp_path, "NIFTY", nse_session(HELD))
    seed(tmp_path, "CRUDEOIL", crude_session(HELD))
    return L.Prices(data_dir=tmp_path, mapping_path=mapping)


def test_indices_and_commodities_resolve(prices):
    assert prices.underlying_of("NSE", "NIFTY") == "NIFTY"
    assert prices.underlying_of("MCX", "CRUDEOIL") == "CRUDEOIL"
    for name, minute in (("NIFTY", (9, 15)), ("CRUDEOIL", (9, 0))):
        got = prices.lookup(name, datetime(2026, 3, 2, *minute))
        assert got.kind is L.Kind.BAR
    assert sync.folder_of(prices, "NIFTY") == "NIFTY"
    assert prices.exchange("CRUDEOIL") == "MCX"


def test_a_stock_with_no_entry_has_no_series(prices):
    assert prices.underlying_of("NSE", "ACME") is None
    assert prices.series("ACME") is None
    got = prices.lookup("ACME", datetime(2026, 3, 2, 9, 15))
    assert got.kind is L.Kind.NO_SERIES and "no stock underlyings" in got.why


@pytest.mark.parametrize("ask", ["session", "exchange"])
def test_the_price_layer_says_why_a_stock_has_no_session_or_exchange(prices, ask):
    with pytest.raises(L.Unusable, match="no stock underlyings"):
        getattr(prices, ask)("ACME")


def test_the_market_sync_says_why_a_stock_has_no_folder(prices):
    with pytest.raises(L.Unusable, match="no stock underlyings"):
        sync.folder_of(prices, "ACME")


def test_a_run_fetches_the_rest_and_records_no_stock_days_requested(prices):
    """A stock day asked for before the section went is left as it was; a stock with an entry of
    its own does not come from that section, so its day is still fetched."""
    broker = FakeFyers(
        {
            "NSE:NIFTY50-INDEX": nse_session(NEXT),
            CRUDE: crude_session(NEXT),
            "NSE:RELIANCE-EQ": nse_session(NEXT),
        }
    )
    clock = Clock()

    def run(sess):
        return sync.run(
            sess,
            fyers.Paced(broker, clock=clock.now, sleep=clock.sleep),
            root=prices.data_dir,
            today=TODAY,
            prices=prices,
            calendar=CAL,
            closures=CLOSED,
            now=NOW,
        )

    def ask(sess, name):
        sess.add(
            m.MarketDayRequest(
                underlying=name,
                trading_day=NEXT.isoformat(),
                requested_at=NOW,
                status=sync.WAITING,
                tries=0,
            )
        )
        sess.flush()

    with db() as sess:
        ask(sess, "ACME")
        report = run(sess)
        assert report["NIFTY"]["added"] == 1 and report["CRUDEOIL"]["added"] == 1
        assert report["stocks"] == {"fetched": 0, "gave up": 0, "waiting": 0}
        left = sess.scalars(select(m.MarketDayRequest)).one()
        assert (left.status, left.tries, left.reason) == (sync.WAITING, 0, None)
        assert not any("ACME" in a["symbol"] for a in broker.asked)

        ask(sess, "RELIANCE")
        assert run(sess)["stocks"] == {"fetched": 1, "gave up": 0, "waiting": 0}
