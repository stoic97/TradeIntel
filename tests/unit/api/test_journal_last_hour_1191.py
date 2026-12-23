"""TICKET-1191: the last-hour day question names MCX's day session.

MCX trades on until 23:30, and 1012's amendment (18010) counts its day session (09:00 to 17:00)
and its evening apart. Two crude trades between 16:00 and 17:00 are in the last hour of the
day session, so the sentence says so: "...in the last hour of MCX's day session, before 17:00"
(D9 signed by rikk, 12 Dec 2026). An NSE day and MCX's evening read as they did.

Read on the rendered day page, the way he sees it. Every trade here is made up:
- 2026-03-02, MCX crude, 16:10 and 16:40: the day session's last hour (16:00 to 17:00).
- 2026-03-03, NSE NIFTY, 14:40 and 15:10: NSE's last hour (close 15:30).
- 2026-03-04, MCX crude, 22:40 and 23:10: the evening's last hour (close 23:30).
- 2026-03-05: the newest day, which has no Journal yet (a period must be complete).
Every day has two trades 25 minutes apart, all wins, one lot each, so no other day question
(pace, straight back in, switching, size, a loss run) comes before the last hour's.
"""

from __future__ import annotations

import html
import re
from datetime import UTC, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import select

from services.production.accounts.consent import CURRENT as CONSENT_TEXT
from services.production.db import models as m
from services.production.db.session import make_session
from services.production.journal import generate as gen
from services.production.journal import remember
from services.production.mirror import loader
from services.shared.schemas import scope_v1 as s
from tests.helpers.contracts import give_trips_their_contracts
from tests.helpers.journals import PASSWORD, _sign_in, journals_engine

MCX_DAY = "You opened 2 trades in the last hour of MCX's day session, before 17:00."
UNCHANGED = "You opened 2 trades in the last hour of the session."
ONE_LOT = {"CRUDEOIL": 100, "NIFTY": 65}  # one lot of each on these days, from its profile

# A NIFTY lot is read from its contract's expiry (TICKET-966), which a hand-built trip keeps only
# in the raw row of a real upload, and a Dhan row names an option; so NIFTY's trips are options.
OPTION_OF = {"NIFTY": {"option_type": "CE", "strike": Decimal(22000)}}

# (day, exchange, symbol, entry, exit) in IST.
MADE_UP = [
    ("2026-03-02", "MCX", "CRUDEOIL", "16:10", "16:15"),
    ("2026-03-02", "MCX", "CRUDEOIL", "16:40", "16:45"),
    ("2026-03-03", "NSE", "NIFTY", "14:40", "14:45"),
    ("2026-03-03", "NSE", "NIFTY", "15:10", "15:15"),
    ("2026-03-04", "MCX", "CRUDEOIL", "22:40", "22:45"),
    ("2026-03-04", "MCX", "CRUDEOIL", "23:10", "23:15"),
    ("2026-03-05", "NSE", "NIFTY", "10:00", "10:05"),
    ("2026-03-05", "NSE", "NIFTY", "10:30", "10:35"),
]


def _seed(sess) -> None:
    from services.production.accounts import auth

    trader = m.Trader(
        display_name="Made up",
        login_id="lh",
        password_hash=auth.hash_password(PASSWORD),
        created_at=datetime.now(UTC),
        development_data=True,
    )
    sess.add(trader)
    sess.flush()
    raw = m.RawFile(
        trader_id=trader.id,
        sha256="d" * 64,
        original_name="f.csv",
        size=1,
        stored_path="/tmp/f",
        uploaded_at=datetime.now(UTC),
    )
    sess.add(raw)
    sess.flush()
    imp = m.Import(
        trader_id=trader.id,
        raw_file_id=raw.id,
        source_account="A",
        adapter_id="dhan_tradebook_v1",
        adapter_version="1",
        filemap_version="1",
        code_version="fixturesha",
        outcome=s.ImportOutcome.ACCEPTED_PARTIAL_FIELDS,
        rows_in=len(MADE_UP),
        rows_parsed=len(MADE_UP),
        rows_excluded=0,
        fees_available=False,
        version_no=1,
        trips_reconstructed=len(MADE_UP),
        density_default_unit="day",
        created_at=datetime.now(UTC),
    )
    sess.add(imp)
    sess.flush()
    for n, (day, exchange, symbol, entry, leave) in enumerate(MADE_UP, start=1):
        sess.add(
            m.Trip(
                import_id=imp.id,
                trip_id=f"y{n:02d}",
                trading_day=day,
                exchange=exchange,
                symbol=symbol,
                segment="OPT" if symbol in OPTION_OF else "FUT",
                direction="LONG",
                **OPTION_OF.get(symbol, {}),
                entry_ts=datetime.fromisoformat(f"{day}T{entry}:00+05:30"),
                exit_ts=datetime.fromisoformat(f"{day}T{leave}:00+05:30"),
                quantity=ONE_LOT[symbol],
                entry_price=Decimal(100),
                exit_price=Decimal(101),
                gross=Decimal(50),
                fees=Decimal(0),
                net=Decimal(50),
                fees_available=False,
                risk_unit_source=s.RiskUnitSourceV1("declared_budget"),
            )
        )
    give_trips_their_contracts(sess, imp)
    sess.add(
        m.ConsentEvent(
            trader_id=trader.id,
            purpose=s.ConsentPurpose.DIAGNOSIS,
            scope="v1",
            terms_version=CONSENT_TEXT.version,
            granted=True,
            at=datetime.now(UTC),
            method="web",
            wording_shown="x" * 100,
        )
    )
    sess.commit()
    trips, current = loader.load_for(sess, trader)
    gen.generate(sess, trader=trader, imp=current, trips=trips)
    sess.commit()


@pytest.fixture()
def engine():
    engine = journals_engine()
    with make_session(engine) as sess:
        _seed(sess)
    return engine


@pytest.fixture()
def client(engine):
    return _sign_in("lh")


def _day(engine, day: str) -> int:
    """The day's Journal, past TICKET-906's "Do you remember this day?" step."""
    with make_session(engine) as sess:
        journal = sess.scalars(
            select(m.Journal)
            .where(m.Journal.period_start == day, m.Journal.period_end == day)
            .order_by(m.Journal.version_no.desc())
        ).first()
        assert journal is not None, f"no day Journal for {day}"
        trader = sess.get(m.Trader, journal.trader_id)
        remember.record(
            sess,
            trader=trader,
            journal=journal,
            answer=remember.YES,
            on=datetime.now(ZoneInfo("Asia/Kolkata")).date(),
        )
        sess.commit()
        return journal.id


def _asked(client, jid: int) -> list[str]:
    """The day question's words as the page shows them (TICKET-1390: one question at a time,
    the day's own before the cards')."""
    raw = client.get(f"/journals/{jid}").text
    step = re.search(r'<section class="card jx-step"[^>]*>(.*?)</section>', raw, re.DOTALL)
    if not step or "/day-answer" not in step.group(1):
        return []
    return [html.unescape(re.search(r'id="jx-step-q">(.*?)</h2>', step.group(1)).group(1))]


def test_two_crude_trades_before_17_00_name_mcx_day_session(engine, client):
    assert _asked(client, _day(engine, "2026-03-02")) == [MCX_DAY]


def test_an_nse_day_reads_as_it_did(engine, client):
    assert _asked(client, _day(engine, "2026-03-03")) == [UNCHANGED]


def test_an_mcx_evening_reads_as_it_did(engine, client):
    assert _asked(client, _day(engine, "2026-03-04")) == [UNCHANGED]
