"""A trade opened with a SELL is in the total, and every rupee is accounted for [TICKET-790].

Worked by hand, on invented figures:
  sold option   SELL 65 @ 30, BUY 65 @ 10     +1,300
  sold shares   SELL 10 @ 100, BUY 10 @ 95       +50
  bought option BUY 65 @ 20, SELL 65 @ 15       -325
  shares open   BUY 2 @ 350                  700 at cost, not a result
  total +1,025. Cash from every fill is +325, and 325 + 700 = 1,025.
"""

from __future__ import annotations

from collections import deque
from decimal import Decimal

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from services.production.ctr.reconstruct import reconstruct
from services.shared.schemas.ctr_v1 import Direction, Side
from tests.unit.test_reconstruction import EQ, NIFTY, fill, prices, qtys, sides

SOLD_OPTION = [fill(Side.SELL, 65, 30, 0, **NIFTY), fill(Side.BUY, 65, 10, 60, **NIFTY)]
SOLD_SHARES = [fill(Side.SELL, 10, 100, 1, **EQ), fill(Side.BUY, 10, 95, 61, **EQ)]
OTHER_NIFTY = {**NIFTY, "strike": Decimal(5600)}
BOUGHT_OPTION = [
    fill(Side.BUY, 65, 20, 2, **OTHER_NIFTY),
    fill(Side.SELL, 65, 15, 62, **OTHER_NIFTY),
]
OPEN_SHARES = {**EQ, "symbol": "INFY"}
STILL_OPEN = [fill(Side.BUY, 2, 350, 3, **OPEN_SHARES)]
BOOK = SOLD_OPTION + SOLD_SHARES + BOUGHT_OPTION + STILL_OPEN


def cash(fills) -> Decimal:
    return sum(
        ((f.price * f.quantity) * (1 if f.side is Side.SELL else -1) for f in fills), Decimal(0)
    )


def total(result) -> Decimal:
    return sum((t.gross_pnl for t in result.round_trips), Decimal(0))


def test_no_sold_trade_is_left_out():
    r = reconstruct(BOOK, short_options=True)
    assert r.skipped == []
    assert sum(t.direction is Direction.SHORT for t in r.round_trips) == 2


def test_each_sold_trade_keeps_its_result():
    r = reconstruct(BOOK, short_options=True)
    assert sorted(t.gross_pnl for t in r.round_trips if t.direction is Direction.SHORT) == [
        Decimal(50),
        Decimal(1300),
    ]


def test_the_total_reconciles_to_the_cash_and_what_is_open():
    r = reconstruct(BOOK, short_options=True)
    assert total(r) == Decimal(1025)
    assert cash(BOOK) == Decimal(325)
    assert [(o.symbol, o.quantity) for o in r.open_positions] == [("INFY", 2)]
    assert total(r) == cash(BOOK) + Decimal(700)


def test_a_sold_trade_is_valued_at_the_brokers_trade_value():
    """Why Scope reads a few rupees from a price-times-quantity total: 1,950.30 - 650 = 1,300.30."""
    fills = [
        fill(Side.SELL, 65, 30, 0, **NIFTY).model_copy(update={"trade_value": Decimal("1950.30")}),
        fill(Side.BUY, 65, 10, 60, **NIFTY).model_copy(update={"trade_value": Decimal(650)}),
    ]
    assert reconstruct(fills, short_options=True).round_trips[0].gross_pnl == Decimal("1300.30")


def _open_value(fills) -> Decimal:
    """What FIFO leaves open, worked separately from the code under test: cost if bought,
    minus the proceeds if sold."""
    book: deque = deque()
    for f in fills:
        sign = 1 if f.side is Side.BUY else -1
        left = f.quantity
        while left and book and book[0][0] != sign:
            taken = min(left, book[0][1])
            left -= taken
            book[0][1] -= taken
            if not book[0][1]:
                book.popleft()
        if left:
            book.append([sign, left, f.price])
    return sum((sign * qty * price for sign, qty, price in book), Decimal(0))


@given(st.lists(st.tuples(sides, qtys, prices), min_size=0, max_size=14))
@settings(max_examples=400, deadline=None)
def test_no_rupee_is_lost_with_sold_options_and_open_positions(seq):
    fills = [fill(s, q, p, i, **NIFTY) for i, (s, q, p) in enumerate(seq)]
    r = reconstruct(fills, short_options=True)
    assert r.skipped == []
    assert abs(total(r) - (cash(fills) + _open_value(fills))) <= Decimal("0.01")


# The Mirror's own figures. The sold trade goes in as a tradebook, through the upload the app
# uses, and is read back by the loader and metrics.py, which decide every figure the page shows.
# Worked by hand on invented prices, 100 a lot, one day:
#   sold option   SELL 100 @ 30, BUY 100 @ 10   +2,000
#   bought option BUY 100 @ 20, SELL 100 @ 15     -500
#   gross +1,500 over 2 trades; the app takes charges off each, so net = gross - fees.
MIRROR_ROWS = [
    ("2026-10-14", "09:30:00", 5000, "SELL", "30.00"),
    ("2026-10-14", "10:30:00", 5000, "BUY", "10.00"),
    ("2026-10-14", "11:00:00", 5100, "BUY", "20.00"),
    ("2026-10-14", "12:00:00", 5100, "SELL", "15.00"),
]


@pytest.fixture()
def engine():
    from tests.helpers.upload import upload_engine

    return upload_engine()


@pytest.fixture()
def uploaded(engine):
    from tests.helpers.upload import DUPES, upload, upload_client

    header = (DUPES / "clean.csv").read_text().splitlines()[0]
    lines = [
        f"{day},{time},WIDGETOIL 19 NOV {strike} CALL,{side},INTRADAY,MCX,Commodity,100,"
        f"{price},{Decimal(price) * 100:.2f},Traded"
        for day, time, strike, side, price in MIRROR_ROWS
    ]
    client = upload_client(engine)
    assert upload(client, content=("\n".join([header, *lines]) + "\n").encode()).status_code == 303
    return client


def test_the_mirror_counts_sold_trades(uploaded, engine):
    """The figures the app shows count a trade opened with a SELL: two trades, +1,500 before
    charges, and the sold one keeps its +2,000."""
    from sqlalchemy import select

    from services.production.db import models as m
    from services.production.db.session import make_session
    from services.production.mirror import loader, metrics

    with make_session(engine) as sess:
        imp = sess.scalars(select(m.Import)).one()
        assert (imp.trips_reconstructed, imp.trips_refused) == (2, 0)
        rows = sess.scalars(select(m.Trip)).all()
        trips, _ = loader.load_for(sess, sess.scalars(select(m.Trader)).one())

    assert len(trips) == 2
    assert sorted(t.gross for t in trips) == [Decimal(-500), Decimal(2000)]
    sold = next(t for t in trips if t.gross == Decimal(2000))
    assert [line.side for line in sold.lines] == ["Sell"]
    assert sum((t.gross for t in trips), Decimal(0)) == Decimal(1500)

    result = metrics.option_result(trips)
    assert result.count == 2
    assert result.net == sum((r.gross - r.fees for r in rows), Decimal(0))
    assert sum(d.trips for d in metrics.daily_series(trips)) == 2
