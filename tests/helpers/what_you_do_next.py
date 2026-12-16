"""Moved out of tests/unit/api/test_what_you_do_next.py by TICKET-1142, so that no test file imports
another. Every trade here is made up.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from fastapi.testclient import TestClient

from services.production.api import scope_facts as SF
from services.production.mirror import metrics as mx
from services.shared.schemas import scope_v1 as s
from tests.unit.api import figure_pages as P

IST = ZoneInfo("Asia/Kolkata")
D = Decimal
NEW = ("back-in", "same-way", "next-day")


def leg(kind: str | None, side: str, net) -> mx.TradeLine:
    seg = "OPT" if kind else "FUT"
    return mx.TradeLine(
        "NIFTY",
        seg,
        side,
        1,
        None,
        None,
        D(str(net)),
        strike=D("24000") if kind else None,
        option_type=kind,
    )


def trip(tid, day, opened, closed, net, *legs, lots=1):
    entry = datetime.fromisoformat(f"{day}T{opened}:00").replace(tzinfo=IST)
    leave = datetime.fromisoformat(f"{day}T{closed}:00").replace(tzinfo=IST)
    lines = legs or (leg("CE", "Buy", net),)
    return mx.Trip(
        trip_id=tid,
        symbol="NIFTY",
        trading_day=day,
        entry_ts=entry,
        exit_ts=leave,
        holding_seconds=int((leave - entry).total_seconds()),
        net=D(str(net)),
        lots=lots,
        risk_unit_source=s.RiskUnitSourceV1.PREMIUM_PAID,
        is_option=True,
        lines=lines,
    )


# ---------- the pairs: each trade and the last trade that closed before it opened, that day ----------
# 2 Mar:
#   a1 bought call (long)   09:15-09:30  -100  loss
#   a2 bought call (long)   09:34-09:50  +200  prev a1 (loss): 4 minutes, the same way
#   a3 bought put (short)   10:01-10:20     0  prev a2 (win): 11 minutes, the other way
#   a4 bought put (short)   10:25-10:40   -50  prev a3, which finished level: in neither group
#   a5 bought call          10:35-10:45   +30  opened before a4 closed, so a4 isn't its previous:
#                                               prev a3 again, level, in neither group
#   a6 a call spread        10:50-11:00   -20  prev a5 (win): 5 minutes; no single direction
# 3 Mar:
#   b1 sold put (long)      09:20-09:40  -300  loss
#   b2 sold call (short)    09:46-10:00  +100  prev b1 (loss): 6 minutes, the other way
# After a loss: a2 (4), b2 (6): median 5. After a win: a3 (11), a6 (5): median 8. Level: 2.
# Same way after a loss: 1 of 2 (a2); after a win: 0 of 1 (a3); a6 left out, no single direction.
PAIRS = [
    trip("a1", "2026-03-02", "09:15", "09:30", -100),
    trip("a2", "2026-03-02", "09:34", "09:50", 200),
    trip("a3", "2026-03-02", "10:01", "10:20", 0, leg("PE", "Buy", 0)),
    trip("a4", "2026-03-02", "10:25", "10:40", -50, leg("PE", "Buy", -50)),
    trip("a5", "2026-03-02", "10:35", "10:45", 30),
    trip("a6", "2026-03-02", "10:50", "11:00", -20, leg("CE", "Buy", -60), leg("CE", "Sell", 40)),
    trip("b1", "2026-03-03", "09:20", "09:40", -300, leg("PE", "Sell", -300)),
    trip("b2", "2026-03-03", "09:46", "10:00", 100, leg("CE", "Sell", 100)),
]


DAYS = {
    1: (500, 1, 1),
    2: (-400, 4, 2),
    3: (50, 1, 1),
    4: (300, 2, 1),
    5: (-10, 2, 1),
    6: (-600, 2, 1),
    7: (20, 1, 1),
    8: (400, 2, 1),
    9: (-300, 3, 1),
    10: (10, 1, 1),
}


def big_days():
    out = []
    for n, (net, count, lots) in DAYS.items():
        day = f"2026-03-{n + 1:02d}"
        for k in range(count):
            out.append(trip(f"d{n}t{k}", day, f"1{k}:00", f"1{k}:30", D(net) / count, lots=lots))
    return out


def facts_of(record):
    from tests.helpers.scope_chapters import IMP

    figs = SF.facts(SF.record_context(record), IMP)
    assert all(k in figs for k in NEW), "the three facts are not drawn"
    return figs


def demo_client() -> TestClient:
    """A signed-up, consented client with the demo file uploaded."""
    from services.production.api.app import create_app

    app = create_app()
    client = TestClient(app)
    P._sign_up(client, app.state.engine, "visitor")
    P._consent(client)
    client.post(
        "/upload/demo", data={"csrf_token": P._token(client, "/upload")}, follow_redirects=False
    )
    return client
