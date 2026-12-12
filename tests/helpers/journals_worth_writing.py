"""Moved out of tests/unit/api/test_journals_worth_writing.py by TICKET-945, so that no test file imports another."""

from __future__ import annotations

import re

from sqlalchemy import select

from services.production.db import models as m
from services.production.db.session import make_session

HEADER = (
    "Date,Time,Name,Buy/Sell,Order,Exchange,Segment,Quantity/Lot,Trade Price,Trade Value,Status"
)


OPTION = "WIDGETOIL 28 FEB 5000 CALL"


LOT = 100


# TICKET-1111: every upload now works out its charges, and every figure the report shows is
# net, so a designed net below is the trade's GROSS result (what the tradebook says). What
# the pages say is gross less the trade's charges. By hand, a 1-lot trade bought at 50.00
# (paid 5,000) and sold for G = 5,000 + designed gross, MCX option, Dhan:
#   buy side   5,000 x (0.000418 exchange + 0.000001 SEBI + 0.00003 stamp)         = 2.2450
#              + GST 0.18 x 5,000 x (0.000418 + 0.000001)                            = 0.3771
#   sell side  G x (0.0005 CTT + 0.000418 exchange + 0.000001 SEBI)                 = G x 0.000919
#              + GST 0.18 x G x 0.000419                                            = G x 0.00007542
#   brokerage  2 orders x 20 = 40, GST on it 7.20                                  = 47.2000
#   charges = 47.2 + 2.6221 + 0.00099442 x G.  e.g. gross +50: G = 5,050, 47.2 + 2.6221 + 5.0218
#   = 54.8439, so net = 50 - 54.8439 = -4.84.  A 3-lot trade pays the statutory part three times
#   (paid 15,000) and the brokerage once: gross -30: G = 14,970, 47.2 + 7.8663 + 14.8865 = 69.9528.
#
# The after-charges history (gross -> charges -> net, then the day):
#   day    trades (gross, was where changed)          charges per trade         day net
#   02-03  +50 +50                                    54.84 54.84               -9.69
#   02-04  -100  +70 (was +10)                        54.69 54.86               -139.56
#   02-05  -200  +10                                  54.60 54.80               -299.40
#   02-06  -300  +70 (was +10)                        54.50 54.86               -339.36
#   02-07  -400  +10                                  54.40 54.80               -499.20
#   02-10  -500  +70 (was +10)                        54.30 54.86               -539.16
#   02-11  -46 (was -40)  -10  -10  3 lots -30  +100  54.75 54.78 54.78 69.95 54.89   -285.16
#   02-12  +5 -20 +5 +70 (was +5) +5 +5               54.80 54.77 54.80 54.86 54.80 54.80   -258.83
#   02-13  +50 +60                                    54.84 54.85               +0.30
#   02-14  +50 +50                                    54.84 54.84               -9.69
# A trade wins after charges only when its gross is above about 55. The five edits (marked
# "was") are the fewest that keep what these tests exist to cover:
#   * 04-02, 06-02, 10-02 second trade +10 -> +70 and 12-02 fourth trade +5 -> +70: each is a
#     winner after charges, so the losing runs are broken into 3, 3, 3, then 4 (all of 11 Feb,
#     bounded by 10 Feb's winner and its own last trade) and 3 on 12 Feb. Without them every
#     trade loses and the longest run is 16 trades across ten days, never one day's four.
#   * 11 Feb first trade -40 -> -46: after charges it nets -100.75, below the 3-lot trade's
#     -99.95, so the first trade is again the day's biggest loss.
# No tie decides a ranking: 3 Feb and 14 Feb tie at -9.69 only at ninth and tenth worst, and
# 13 Feb's +0.30 is no assertion's business (nothing reads its made/lost wording).
HISTORY = {
    "2025-02-03": [(1, 50), (1, 50)],
    "2025-02-04": [(1, -100), (1, 70)],
    "2025-02-05": [(1, -200), (1, 10)],
    "2025-02-06": [(1, -300), (1, 70)],
    "2025-02-07": [(1, -400), (1, 10)],
    "2025-02-10": [(1, -500), (1, 70)],
    "2025-02-11": [(1, -46), (1, -10), (1, -10), (3, -30), (1, 100)],
    "2025-02-12": [(1, 5), (1, -20), (1, 5), (1, 70), (1, 5), (1, 5)],
    "2025-02-13": [(1, 50), (1, 60)],
    "2025-02-14": [(1, 50), (1, 50)],
}


def _rows(day: str, trades: list[tuple[int, int]]) -> list[str]:
    rows = []
    for n, (lots, net) in enumerate(trades):
        quantity = lots * LOT
        paid = quantity * 50
        got = paid + net
        hour, opened, closed = 10 + n, f"{10 + n}:00:00", f"{10 + n}:05:00"
        assert hour < 23
        rows.append(
            f"{day},{opened},{OPTION},BUY,INTRADAY,MCX,Commodity,{quantity},50.00,{paid:.2f},Traded"
        )
        rows.append(
            f"{day},{closed},{OPTION},SELL,INTRADAY,MCX,Commodity,{quantity},"
            f"{got / quantity:.2f},{got:.2f},Traded"
        )
    return rows


FILE = (
    "\n".join([HEADER, *[row for day, trades in HISTORY.items() for row in _rows(day, trades)]])
    + "\n"
)


def _journal_ids(engine) -> dict[str, int]:
    with make_session(engine) as sess:
        rows = sess.scalars(select(m.Journal).order_by(m.Journal.version_no)).all()
        return {j.period_start: j.id for j in rows}


def _readable(html: str) -> str:
    return " ".join(re.sub(r"<[^>]+>", " ", html).split())
