"""TICKET-1385: the public counts plusev.in shows, "{N} tradebooks · {M} trades read so far".

N is TICKET-1307's count, unchanged. M counts each trade once: for every trader, the trades in
his current record (his latest reading that has trades, which already holds his earlier files
with duplicates removed), summed. Left out, as N leaves them out: the sample's invented trader
and a demo record. Team accounts count (rikk's rule of 19 Dec 2026, kept on 22 Dec).

Hand-worked fixture (written from the rule, before the code):
    trader A: first upload read 2 trades; his second upload overlaps it, so the
              second reading holds those 2 and 1 new                     -> 3 (not 2 + 3)
    trader B: one file of 4 trades, read again with newer code (4 again) -> 4 (not 8)
    trader B: a rejected file, no trades                                 -> 0
    development trader D: one file of 1 trade                            -> 1
    trader E: only the demo record, 5 trades                             -> 0
    the sample's invented trader: 6 trades                               -> 0
    total: 3 + 4 + 1 = 8
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

import pytest

from services.production import demo
from services.production.api import public_count
from services.production.db import models as m
from services.production.db.session import make_session
from services.shared.schemas import scope_v1 as s
from tests.helpers import worlds
from tests.helpers.admin_page import add_import, add_trader

THEN = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)


@pytest.fixture(autouse=True)
def _fresh_count():
    public_count.forget()
    yield
    public_count.forget()


def _trades(sess, imp: m.Import, n: int) -> m.Import:
    for k in range(n):
        sess.add(
            m.Trip(
                import_id=imp.id,
                trip_id=f"t{imp.id}-{k}",
                trading_day="2026-10-15",
                exchange="MCX",
                symbol="WIDGETOIL",
                segment="OPT",
                direction="LONG",
                entry_ts=THEN,
                exit_ts=THEN,
                quantity=1,
                entry_price=Decimal(100),
                exit_price=Decimal(100),
                gross=Decimal(0),
                fees=Decimal(0),
                net=Decimal(0),
                fees_available=False,
                risk_unit_source=s.RiskUnitSourceV1.UNAVAILABLE,
            )
        )
    imp.trips_reconstructed = n
    return imp


def _world(engine) -> None:
    a = add_trader(engine, "count-a")
    b = add_trader(engine, "count-b")
    d = add_trader(engine, "count-dev", dev=True)
    e = add_trader(engine, "count-demo")
    sample = add_trader(engine, public_count.SAMPLE_LOGIN, dev=True)
    with make_session(engine) as sess:
        _trades(sess, add_import(sess, a, version="first"), 2)
        _trades(sess, add_import(sess, a, version="second"), 3)
        once = add_import(sess, b, version="v1")
        _trades(sess, once, 4)
        _trades(sess, add_import(sess, b, raw_file_id=once.raw_file_id, version="newer"), 4)
        add_import(
            sess,
            b,
            version="rejected",
            outcome=s.ImportOutcome.REJECTED,
            rejection="not a tradebook",
        )
        _trades(sess, add_import(sess, d, version="dev"), 1)
        _trades(sess, add_import(sess, e, version="demo", source=demo.ACCOUNT), 5)
        _trades(sess, add_import(sess, sample, version="sample"), 6)
        sess.commit()


def test_the_trades_count_is_the_hand_worked_eight(engine):
    _world(engine)
    with make_session(engine) as sess:
        assert public_count.trades_read(sess) == 8


def test_no_trades_counts_zero(engine):
    with make_session(engine) as sess:
        assert public_count.trades_read(sess) == 0


def test_the_public_address_says_both_numbers_and_nothing_else(engine):
    _world(engine)
    visitor = worlds.signed_out()
    answer = visitor.get("/public/tradebooks-read")
    assert answer.status_code == 200
    assert answer.headers["content-type"].startswith("application/json")
    assert answer.headers["cache-control"] == "public, max-age=3600"
    with make_session(engine) as sess:
        tradebooks = public_count.tradebooks_read(sess)
    assert answer.json() == {"tradebooks_read": tradebooks, "trades_read": 8}
    for private in ("count-a", "count-b", "count-dev", "WIDGETOIL"):
        assert private not in answer.text


def test_both_numbers_are_worked_out_at_most_once_an_hour(engine, monkeypatch):
    _world(engine)
    now = [1000.0]
    monkeypatch.setattr(public_count, "_now", lambda: now[0])
    visitor = worlds.signed_out()
    first = visitor.get("/public/tradebooks-read").json()
    with make_session(engine) as sess:
        c = add_trader(engine, "count-later")
        _trades(sess, add_import(sess, c, version="later"), 10)
        sess.commit()
    assert visitor.get("/public/tradebooks-read").json() == first
    now[0] += public_count.KEEP_SECONDS
    later = visitor.get("/public/tradebooks-read").json()
    assert later["trades_read"] == first["trades_read"] + 10
    assert later["tradebooks_read"] == first["tradebooks_read"] + 1


def test_the_pages_that_show_the_tradebook_count_still_show_it(engine):
    _world(engine)
    visitor = worlds.signed_out()
    with make_session(engine) as sess:
        tradebooks = public_count.tradebooks_read(sess)
    assert public_count.cached(visitor.app.state.engine) == tradebooks
