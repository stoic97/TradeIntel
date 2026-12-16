"""One record, one longest losing run (TICKET-1207): the record, written straight in.

Every trade is made up. Charges were worked out (source "calculated"), so every result the pages
print is after charges, and a loss is a trade whose result after charges is below zero
(docs/product/definitions_v1.md section 2: "The loss test is on this same net figure").

Worked by hand (charges 20 on every trade, net = gross - 20). The rule: a trade is a loss when
its result after charges is below zero, and trades are read by the time they were opened, two
opened in the same second by their trade id (as mx.load_trips reads a fixture):

    trade  day          opened  gross   net    after charges
    a1     02 Mar 2026  09:45   +100    +80    win
    a2     02 Mar 2026  09:45    -50    -70    loss  \
    a3     02 Mar 2026  10:00    -40    -60    loss   | the longest run: 4 losses in a row,
    a4     02 Mar 2026  10:15    +10    -10    loss   | on 02 Mar 2026, from 09:45,
    a5     02 Mar 2026  10:30    -30    -50    loss  /  -70 -60 -10 -50 = -190 in all
    a6     02 Mar 2026  10:30   +200   +180    win
    b1     03 Mar 2026  09:30    -20    -40    loss  \
    b2     03 Mar 2026  09:45    -20    -40    loss   | 3 losses in a row, -120
    b3     03 Mar 2026  10:00    -20    -40    loss  /
    b4     03 Mar 2026  10:15   +300   +280    win

Two ways a page could name another run, both on purpose here:

* a4 made 10 before charges and lost 10 after them. Read before charges it is a win, which
  splits 02 Mar into runs of 1 and 2 (a2 to a3, then a5), and the longest would be b1 to b3:
  3, on 03 Mar 2026.
* a1 and a2 were opened in the same second, and so were a5 and a6. The rows are written
  a2 before a1 and a6 before a5. Read in that order, a2 stands alone before a win, a3 and a4
  make 2, and a5 joins b1 to b3 across the night: 4 losses in a row from 02 Mar 2026 to
  03 Mar 2026, a5 to b3, -170. Same count, another run, other days. Read reversed, it is b3
  to b1 and a5 (-170 again).

Every page must name a2 to a5: 4 losses in a row on 02 Mar 2026.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.engine import Engine

from services.production.db import models as m
from services.production.db.session import make_session
from services.production.mirror import metrics as mx
from services.shared.schemas import scope_v1 as s
from tests.helpers.worlds import CONTRACT_LOGIN_ID

CHARGE = Decimal(20)

TRADES = [  # trip id, day, opened, closed, gross; in the order the rows are written
    ("a2", "2026-03-02", "09:45", "09:55", -50),
    ("a1", "2026-03-02", "09:45", "09:50", 100),
    ("a3", "2026-03-02", "10:00", "10:10", -40),
    ("a4", "2026-03-02", "10:15", "10:25", 10),
    ("a6", "2026-03-02", "10:30", "10:35", 200),
    ("a5", "2026-03-02", "10:30", "10:40", -30),
    ("b1", "2026-03-03", "09:30", "09:40", -20),
    ("b2", "2026-03-03", "09:45", "09:55", -20),
    ("b3", "2026-03-03", "10:00", "10:10", -20),
    ("b4", "2026-03-03", "10:15", "10:25", 300),
]

RUN_LENGTH = 4
RUN_DAY = "02 Mar 2026"
RUN_LOST = "−₹190"
RUN_STARTED = "09:45"
RUN_IDS = ["a2", "a3", "a4", "a5"]


def _at(day: str, clock: str) -> datetime:
    return datetime.fromisoformat(f"{day}T{clock}:00+05:30")


def write_record(engine: Engine) -> None:
    """A newer upload for the contract trader holding TRADES, charges worked out, and a day
    Journal for each of its two days. The newest import with trades is his record."""
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader).where(m.Trader.login_id == CONTRACT_LOGIN_ID)).one()
        earlier = sess.scalars(select(m.Import).where(m.Import.trader_id == trader.id)).first()
        imp = m.Import(
            trader_id=trader.id,
            raw_file_id=earlier.raw_file_id,
            source_account="A",
            adapter_id="dhan_tradebook_v1",
            adapter_version="1",
            filemap_version="1",
            code_version="fixturesha",
            outcome=s.ImportOutcome.ACCEPTED_PARTIAL_FIELDS,
            rows_in=len(TRADES) * 2,
            rows_parsed=len(TRADES) * 2,
            rows_excluded=0,
            fees_available=False,
            version_no=2,
            trips_reconstructed=len(TRADES),
            trips_refused=0,
            density_default_unit="day",
            created_at=datetime.now(UTC),
        )
        sess.add(imp)
        sess.flush()
        for trip_id, day, opened, closed, gross in TRADES:
            row = m.Trip(
                import_id=imp.id,
                trip_id=trip_id,
                trading_day=day,
                exchange="MCX",
                symbol="WIDGETOIL",
                segment="OPT",
                direction="LONG",
                entry_ts=_at(day, opened),
                exit_ts=_at(day, closed),
                quantity=100,
                entry_price=Decimal(100),
                exit_price=Decimal(100),
                gross=Decimal(gross),
                fees=CHARGE,
                net=Decimal(gross) - CHARGE,
                fees_available=False,
                risk_unit_source=s.RiskUnitSourceV1.PREMIUM_PAID,
            )
            sess.add(row)
            sess.flush()
            sess.add(
                m.TripCharge(
                    import_id=imp.id,
                    trip_row_id=row.id,
                    source="calculated",
                    component="BROKERAGE",
                    amount=CHARGE,
                )
            )
        for day in sorted({t[1] for t in TRADES}):
            sess.add(
                m.Journal(
                    trader_id=trader.id,
                    import_id=imp.id,
                    unit=s.JournalUnit.DAY,
                    period_start=day,
                    period_end=day,
                    version_no=1,
                    generated_at=datetime.now(UTC),
                    opened_at=None,
                    trip_ids=json.dumps([t[0] for t in TRADES if t[1] == day]),
                    sections="{}",
                )
            )
        sess.commit()


def trips_as_written() -> list[mx.Trip]:
    """TRADES as the report's trades, in the order the rows are written: a2 before a1, a6
    before a5."""
    return [
        mx.Trip(
            trip_id,
            "WIDGETOIL",
            day,
            _at(day, opened),
            _at(day, closed),
            int((_at(day, closed) - _at(day, opened)).total_seconds()),
            Decimal(gross) - CHARGE,
            1,
            s.RiskUnitSourceV1.PREMIUM_PAID,
            gross=Decimal(gross),
        )
        for trip_id, day, opened, closed, gross in TRADES
    ]
