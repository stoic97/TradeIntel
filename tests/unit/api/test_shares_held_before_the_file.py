"""A delivery share sold in the file but bought before it starts is a holding from before.

Found on a real Global file: with share rows read, a few shares were sold in the file with no
buy before them, because they were bought before the file's first day. FIFO had no lot to close,
so the sale opened a short position: an open short that never existed, which a later buy of the
same share would have closed as a made-up short trade. A delivery sale of shares can't be a
short (shares sold short must be bought back the same day), so the units sold with nothing
bought before them are counted as held before the file: never a short, never a trade, and no
price is guessed for the buy the file doesn't have. An intraday share sold first and bought back
the same day is a real short and still reads as one.

Every row is made up, in the real rows' shape, and every figure was worked by hand beside it
before the run.
"""

from __future__ import annotations

import re
from decimal import Decimal

from sqlalchemy import select

from scripts import make_dhan_global_fixture as fixture
from services.production.ctr import reconstruct as rc
from services.production.ctr.adapters import dhan_tradebook
from services.production.ctr.intake import pipeline as pl
from services.production.db import models as m
from services.production.db.session import make_session
from services.shared.schemas.ctr_v1 import Direction, Segment, Side
from tests.helpers.form_token import token_for
from tests.helpers.reconstruction import fill
from tests.helpers.upload import upload_client

SHARE = {"exchange": "NSE", "segment": Segment.EQ, "symbol": "Made Up Cement Ltd"}
DAY = 24 * 60
DELIVERY, INTRADAY = "DELIVERY", "INTRADAY"


def share(side, qty, price, minutes, product):
    return fill(side, qty, price, minutes, **SHARE, product=product)


def held_before(result) -> list[tuple[str, int]]:
    found = getattr(result, "held_before_file", None)
    assert found is not None, "the reading counts no shares held before the file yet"
    return [(h.symbol, h.quantity) for h in found]


def shorts(result) -> list:
    return [o for o in result.open_positions if o.direction is Direction.SHORT]


# ---------- gate 1: a sell with no earlier buy is a holding from before, not a short ----------


def test_a_delivery_sale_with_no_buy_before_it_is_not_an_open_short():
    # 15 sold at 200 on day 0, nothing bought in the file: 15 held before it.
    result = rc.reconstruct([share(Side.SELL, 15, 200, 0, DELIVERY)])
    assert shorts(result) == []
    assert result.open_positions == []
    assert result.round_trips == []
    assert held_before(result) == [("Made Up Cement Ltd", 15)]


def test_a_sale_larger_than_what_the_file_bought_sells_the_rest_from_before():
    # 10 bought at 100 on day 0, 15 sold at 120 on day 2: the 10 make one held trip of
    # 10 x (120 - 100) = +200; the other 5 were held before the file, never a short.
    result = rc.reconstruct(
        [share(Side.BUY, 10, 100, 0, DELIVERY), share(Side.SELL, 15, 120, 2 * DAY, DELIVERY)]
    )
    assert [(t.quantity, t.gross_pnl) for t in result.round_trips] == [(10, Decimal(200))]
    assert shorts(result) == []
    assert held_before(result) == [("Made Up Cement Ltd", 5)]


def test_a_later_buy_is_a_new_holding_never_the_close_of_a_short():
    # 15 sold on day 0 from before the file, 5 bought on day 3 and still held at its end:
    # one open long of 5, no trade, no short.
    result = rc.reconstruct(
        [share(Side.SELL, 15, 200, 0, DELIVERY), share(Side.BUY, 5, 190, 3 * DAY, DELIVERY)]
    )
    assert result.round_trips == []
    assert [(o.direction, o.quantity) for o in result.open_positions] == [(Direction.LONG, 5)]
    assert held_before(result) == [("Made Up Cement Ltd", 15)]


def test_every_unit_is_still_accounted_for():
    # 10 in a trip (20 units, both sides), 5 held before, 5 open: 30 units in.
    result = rc.reconstruct(
        [
            share(Side.BUY, 10, 100, 0, DELIVERY),
            share(Side.SELL, 15, 120, DAY, DELIVERY),
            share(Side.BUY, 5, 110, 2 * DAY, DELIVERY),
        ]
    )
    assert result.quantity_in == 30
    assert held_before(result) == [("Made Up Cement Ltd", 5)]
    assert [o.quantity for o in result.open_positions] == [5]


# ---------- gate 3: a real intraday short still reads as a short ----------


def test_an_intraday_share_sold_first_and_bought_back_that_day_is_still_a_short():
    # Sold 6 at 110 at 9:15, bought back 6 at 105 at 10:15: a short trip of 6 x 5 = +30.
    result = rc.reconstruct(
        [share(Side.SELL, 6, 110, 0, INTRADAY), share(Side.BUY, 6, 105, 60, INTRADAY)]
    )
    assert [(t.direction, t.quantity, t.gross_pnl) for t in result.round_trips] == [
        (Direction.SHORT, 6, Decimal(30))
    ]
    assert held_before(result) == []


# ---------- gate 2: both Dhan readers, each with a made-up file of its own ----------

CEMENT, STEEL = "Made Up Cement Ltd", "Made Up Steel Ltd"
NO_CHARGE = ("0.00",) * 7
# Global: 15 Cement sold on 8 Apr for 3000.00 with no buy in the file (held before it);
# 4 Steel bought for 4000.00 and sold for 4100.00 on 9 Apr, in and out that day (+100.00).
GLOBAL_ROWS = [
    ("08 Apr 2026 00:00:00", CEMENT, "NSE", "910001", "0", "0.00", "15", "3000.00",
     *NO_CHARGE, "3000.00"),
    ("09 Apr 2026 00:00:00", STEEL, "BSE", "910002", "4", "4000.00", "4", "4100.00",
     *NO_CHARGE, "100.00"),
]  # fmt: skip
# TRADE_HISTORY: 15 Cement sold for delivery on 8 Apr with no buy before it (held before the
# file); 6 Steel sold intraday at 110 at 10:00 and bought back at 105 at 11:00 (a short, +30).
TRADE_ROWS = [
    f"2026-04-08,10:00:00,{CEMENT},SELL,DELIVERY,NSE,Equity,15,200.00,3000.00,Traded",
    f"2026-04-09,10:00:00,{STEEL},SELL,INTRADAY,BSE,Equity,6,110.00,660.00,Traded",
    f"2026-04-09,11:00:00,{STEEL},BUY,INTRADAY,BSE,Equity,6,105.00,630.00,Traded",
]
TRADE_TEXT = "\n".join([",".join(dhan_tradebook.HEADER), *TRADE_ROWS]) + "\n"
GLOBAL_TEXT = pl.text_of(fixture.build(rows=GLOBAL_ROWS))


def _plan(text: str) -> pl.ImportPlan:
    return pl.plan_import(
        text,
        production=True,
        context=pl.ImportContext(trader_id="t", source_account="A", code_version="test"),
    )


def test_the_global_reader_reads_a_sale_with_no_buy_as_held_before_the_file():
    plan = _plan(GLOBAL_TEXT)
    assert getattr(plan, "held_before", None) == 1, "the plan counts no share held before"
    assert plan.open_positions == 0
    assert [(t.symbol, t.direction) for t in plan.trips] == [(STEEL, Direction.LONG)]


def test_the_trade_history_reader_reads_it_the_same_way_and_keeps_the_real_short():
    plan = _plan(TRADE_TEXT)
    assert getattr(plan, "held_before", None) == 1, "the plan counts no share held before"
    assert plan.open_positions == 0
    assert [(t.symbol, t.direction, t.gross_pnl) for t in plan.trips] == [
        (STEEL, Direction.SHORT, Decimal(30))
    ]


# ---------- the record and the held page ----------

HELD_WORDS = (
    "1 stock you sold in this file was bought before the file starts. Scope reads it as a "
    "holding you already had, not a short, and leaves it out of your figures. The file "
    "doesn't say what you paid for it."
)
HELD_WORDS_TWO = (
    "2 stocks you sold in this file were bought before the file starts. Scope reads them as "
    "holdings you already had, not shorts, and leaves them out of your figures. The file "
    "doesn't say what you paid for them."
)
# The count is of stock names, not of share units: never "1 share you sold".
UNIT_WORDS = "share you sold"


def _upload(engine, name: str, text: str):
    client = upload_client(engine)
    response = client.post(
        "/upload",
        data={"csrf_token": token_for(client), "broker": "dhan"},
        files=[("file", (name, text.encode(), "text/csv"))],
        follow_redirects=False,
    )
    assert response.status_code == 303, response.text[:400]
    return client


def _plain(html: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", html))


def _kept(engine) -> list[str]:
    with make_session(engine) as sess:
        return list(sess.scalars(select(m.OpenPosition.description)).all())


def test_a_global_record_keeps_no_open_short_and_the_held_page_says_why(engine):
    client = _upload(engine, "global.csv", GLOBAL_TEXT)
    assert _kept(engine) == [getattr(rc, "HELD_BEFORE_FILE", "no words for it yet")]
    page = _plain(client.get("/mirror/fact/held").text)
    assert HELD_WORDS in page
    assert UNIT_WORDS not in page


def test_a_trade_history_record_says_it_on_the_held_page_too(engine):
    client = _upload(engine, "TRADE_HISTORY_CSV_made_up.csv", TRADE_TEXT)
    assert _kept(engine) == [getattr(rc, "HELD_BEFORE_FILE", "no words for it yet")]
    page = _plain(client.get("/mirror/fact/held").text)
    assert HELD_WORDS in page
    assert UNIT_WORDS not in page


def test_two_stocks_from_before_are_counted_by_name_in_the_plural(engine):
    # 15 Cement and 7 Steel sold for delivery with no buy before either: 2 stocks, 22 shares.
    # Steel's intraday short beside them keeps its own trip.
    two = (
        "\n".join(
            [
                ",".join(dhan_tradebook.HEADER),
                TRADE_ROWS[0],
                f"2026-04-09,10:00:00,{STEEL},SELL,DELIVERY,BSE,Equity,7,110.00,770.00,Traded",
                *TRADE_ROWS[1:],  # the intraday short, so the record has a trade to show
            ]
        )
        + "\n"
    )
    client = _upload(engine, "TRADE_HISTORY_CSV_made_up.csv", two)
    page = _plain(client.get("/mirror/fact/held").text)
    assert HELD_WORDS_TWO in page
    assert "shares you sold" not in page


def test_a_record_with_nothing_held_before_says_nothing_of_it(engine):
    only_steel = "\n".join([",".join(dhan_tradebook.HEADER), *TRADE_ROWS[1:]]) + "\n"
    client = _upload(engine, "TRADE_HISTORY_CSV_made_up.csv", only_steel)
    assert "bought before the file starts" not in _plain(client.get("/mirror/fact/held").text)
