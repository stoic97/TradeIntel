"""TICKET-1185: the pay question skips his worst day to date, and each answer keeps its day's sign.

The ruling on 1158 (Pawan, 5 Dec 2026): the trigger stays as PRD 7.2 and 11 wrote it, from the
third Journal he opens once he has a second upload or a fortnight. One exception: it is never
asked on the Journal day that is his worst day to date by net. That day is skipped and the
question falls to the next eligible Journal he opens. The day's net sign is stored with the
answer, so winning-day and losing-day answers can be read apart.

The record below is made up: one trade a day, on the days the Journals are about.
"""

from __future__ import annotations

import inspect as pyinspect
import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import inspect, select

from services.production.db import models as m
from services.production.db.session import make_engine, make_session, run_migrations
from services.production.journal import constants as k
from services.production.journal import generate as gen
from services.production.journal import wtp
from services.production.mirror import metrics as mx
from services.shared.schemas import scope_v1 as s

IST = ZoneInfo("Asia/Kolkata")


@pytest.fixture()
def engine():
    import os

    e = make_engine(os.environ["SCOPE_DB"])
    run_migrations(e)
    return e


@pytest.fixture()
def session(engine):
    with make_session(engine) as sess:
        yield sess


def a_trade(day: str, net: int) -> mx.Trip:
    entry = datetime.fromisoformat(f"{day}T09:20:00").replace(tzinfo=IST)
    leave = entry + timedelta(minutes=15)
    return mx.Trip(
        trip_id=f"t-{day}",
        symbol="NIFTY",
        trading_day=day,
        entry_ts=entry,
        exit_ts=leave,
        holding_seconds=900,
        net=Decimal(net),
        lots=1,
        risk_unit_source=s.RiskUnitSourceV1.PREMIUM_PAID,
    )


def a_record(nets: dict[str, int]) -> list[mx.Trip]:
    return [a_trade(day, net) for day, net in nets.items()]


def a_settled_trader(session) -> tuple[m.Trader, m.Import]:
    """Thirty days since his first upload: the fortnight is behind him."""
    when = datetime.now(UTC) - timedelta(days=30)
    trader = m.Trader(display_name="F", login_id="f", password_hash="x", created_at=when)
    session.add(trader)
    session.flush()
    raw = m.RawFile(
        trader_id=trader.id,
        sha256="b" * 64,
        original_name="f",
        size=1,
        stored_path="/tmp/f",
        uploaded_at=when,
    )
    session.add(raw)
    session.flush()
    imp = m.Import(
        trader_id=trader.id,
        raw_file_id=raw.id,
        source_account="A",
        adapter_id="d",
        adapter_version="1",
        filemap_version="1",
        code_version="c",
        outcome=s.ImportOutcome.ACCEPTED_PARTIAL_FIELDS,
        rows_in=1,
        rows_parsed=1,
        rows_excluded=0,
        fees_available=False,
        version_no=1,
        created_at=when,
    )
    session.add(imp)
    session.flush()
    return trader, imp


def day_journals(session, trader, imp, days: list[str]) -> list[m.Journal]:
    """One Journal a day, none opened yet."""
    out = []
    for day in days:
        journal = m.Journal(
            trader_id=trader.id,
            import_id=imp.id,
            unit=s.JournalUnit.DAY,
            period_start=day,
            period_end=day,
            version_no=1,
            generated_at=datetime.now(UTC),
            opened_at=None,
            trip_ids=json.dumps([]),
            sections="{}",
        )
        session.add(journal)
        out.append(journal)
    session.flush()
    return out


def opens(session, journal: m.Journal) -> None:
    """He opens it: the route marks it opened before it asks."""
    gen.mark_opened(session, journal)
    session.flush()


def ask_here(session, trader, journal, trades) -> bool:
    assert "trades" in pyinspect.signature(wtp.ask_here).parameters, (
        "ask_here reads his trades, to know his worst day to date"
    )
    return wtp.ask_here(session, trader=trader, journal=journal, trades=trades)


def answer(session, trader, journal, trades, said: str = "maybe") -> m.WtpAnswer:
    assert "trades" in pyinspect.signature(wtp.record).parameters, (
        "record reads his trades, to store the day's sign"
    )
    return wtp.record(
        session, trader=trader, journal=journal, answer=said, free_text="", trades=trades
    )


DAYS = ["2026-09-01", "2026-09-02", "2026-09-03", "2026-09-04", "2026-09-05"]


# ---------- Gate 2: never on his worst day to date; it falls to the next eligible Journal ----------


def test_the_third_journal_on_his_worst_day_does_not_ask_and_the_fourth_does(session):
    """The gate's own case. The third Journal he opens is 3 Sep, the lowest net of his days so
    far: it does not ask, and nothing marks it as the one that asked. The fourth does."""
    trades = a_record({DAYS[0]: 400, DAYS[1]: -150, DAYS[2]: -900, DAYS[3]: 250})
    trader, imp = a_settled_trader(session)
    first, second, third, fourth = day_journals(session, trader, imp, DAYS[:4])

    for journal in (first, second):
        opens(session, journal)
        assert ask_here(session, trader, journal, trades) is False, "before the third"
    opens(session, third)
    assert wtp.should_ask(session, trader=trader) is True, "the trigger itself is unchanged"
    assert ask_here(session, trader, third, trades) is False, "his worst day to date"
    assert session.scalars(select(m.WtpAsked)).first() is None, "skipping it uses nothing up"

    opens(session, fourth)
    assert ask_here(session, trader, fourth, trades) is True
    assert ask_here(session, trader, third, trades) is False, "and it stays on the fourth"


def test_worst_to_date_is_the_day_not_his_whole_history(session):
    """3 Sep is his worst day up to 3 Sep, though 5 Sep is worse: still skipped."""
    trades = a_record({DAYS[0]: 400, DAYS[1]: -150, DAYS[2]: -900, DAYS[3]: 250, DAYS[4]: -2000})
    trader, imp = a_settled_trader(session)
    journals = day_journals(session, trader, imp, DAYS[:3])
    for journal in journals:
        opens(session, journal)
    assert ask_here(session, trader, journals[2], trades) is False


def test_a_winning_third_day_asks_as_before(session):
    trades = a_record({DAYS[0]: 400, DAYS[1]: -150, DAYS[2]: 300})
    trader, imp = a_settled_trader(session)
    journals = day_journals(session, trader, imp, DAYS[:3])
    for journal in journals:
        opens(session, journal)
    assert ask_here(session, trader, journals[2], trades) is True


def test_a_tie_makes_the_earlier_day_the_worst(session):
    """2 Sep and 3 Sep both lost 500: 2 Sep is his worst day to date, so 3 Sep may ask."""
    trades = a_record({DAYS[0]: 400, DAYS[1]: -500, DAYS[2]: -500})
    trader, imp = a_settled_trader(session)
    journals = day_journals(session, trader, imp, DAYS[:3])
    for journal in journals:
        opens(session, journal)
    assert ask_here(session, trader, journals[2], trades) is True


def test_his_only_day_so_far_is_his_worst_to_date(session):
    """Opened out of order: the third Journal he opens is 1 Sep, his first day. With nothing
    before it, it is his worst day to date, whatever its net."""
    trades = a_record({DAYS[0]: 100, DAYS[1]: 400, DAYS[2]: 200})
    trader, imp = a_settled_trader(session)
    first, second, third = day_journals(session, trader, imp, DAYS[:3])
    for journal in (second, third, first):
        opens(session, journal)
    assert ask_here(session, trader, first, trades) is False
    assert ask_here(session, trader, second, trades) is True


def test_the_worst_day_to_date_is_read_from_the_days_nets():
    """The definition, on its own: the lowest day net of his days up to and including the
    day; a tie goes to the earlier day; no day on or before it, no worst day."""
    assert hasattr(wtp, "worst_day_to_date"), "wtp.worst_day_to_date"
    trades = a_record({DAYS[0]: 400, DAYS[1]: -500, DAYS[2]: -500, DAYS[3]: -900})
    trades.append(replace(a_trade(DAYS[0], -1000), trip_id="t-second"))  # 1 Sep nets -600
    assert wtp.worst_day_to_date(trades, DAYS[2]) == DAYS[0]
    assert wtp.worst_day_to_date(trades, DAYS[3]) == DAYS[3]
    assert wtp.worst_day_to_date(trades, "2026-08-31") is None


# ---------- Gate 3: the day's net sign stored with each answer ----------


def test_a_winning_days_answer_and_a_losing_days_answer_store_their_signs(engine):
    trades = a_record({DAYS[0]: 400, DAYS[1]: -150, DAYS[2]: -900, DAYS[3]: 250})
    with make_session(engine) as sess:
        winner, imp = a_settled_trader(sess)
        won = day_journals(sess, winner, imp, DAYS[3:4])[0]
        loser = m.Trader(
            display_name="G", login_id="g", password_hash="x", created_at=datetime.now(UTC)
        )
        sess.add(loser)
        sess.flush()
        lost = day_journals(sess, loser, imp, DAYS[1:2])[0]
        answer(sess, winner, won, trades, "yes")
        answer(sess, loser, lost, trades, "no")
        sess.commit()
    with make_session(engine) as sess:
        stored = {a.journal_id: a for a in sess.scalars(select(m.WtpAnswer)).all()}
        assert getattr(stored[won.id], "day_net_sign", None) == 1
        assert getattr(stored[lost.id], "day_net_sign", None) == -1


def test_a_flat_day_stores_zero_and_an_unread_day_stores_nothing(session):
    """Nothing read on the day (no profile for his instrument, so no trades): no sign, rather
    than a guessed one."""
    trader, imp = a_settled_trader(session)
    flat = day_journals(session, trader, imp, DAYS[:1])[0]
    trades = a_record({DAYS[0]: 0})
    assert getattr(answer(session, trader, flat, trades), "day_net_sign", "absent") == 0
    other = m.Trader(
        display_name="H", login_id="h", password_hash="x", created_at=datetime.now(UTC)
    )
    session.add(other)
    session.flush()
    unread = day_journals(session, other, imp, DAYS[1:2])[0]
    assert getattr(answer(session, other, unread, []), "day_net_sign", "absent") is None


def test_the_column_is_on_wtp_answer_and_may_be_empty(engine):
    """Nullable: answers given before it have no sign, and none is made up for them (Path A)."""
    columns = {c["name"]: c for c in inspect(engine).get_columns("wtp_answer")}
    assert "day_net_sign" in columns, sorted(columns)
    assert columns["day_net_sign"]["nullable"] is True


# ---------- Gate 4: both rules written down beside the trigger's constant ----------


def test_both_rules_are_argued_beside_the_fortnight():
    assert "WTP_SKIPS_WORST_DAY_TO_DATE" in k.ARGUMENTS, sorted(k.ARGUMENTS)
    assert "WTP_STORES_DAY_NET_SIGN" in k.ARGUMENTS, sorted(k.ARGUMENTS)
    names = list(k.ARGUMENTS)
    at = names.index("WTP_DAYS_SINCE_FIRST_UPLOAD")
    assert set(names[at + 1 : at + 4]) >= {"WTP_SKIPS_WORST_DAY_TO_DATE", "WTP_STORES_DAY_NET_SIGN"}
    assert "worst day to date" in k.ARGUMENTS["WTP_SKIPS_WORST_DAY_TO_DATE"]
    assert "sign" in k.ARGUMENTS["WTP_STORES_DAY_NET_SIGN"]


def test_both_rules_are_in_definitions_section_7_under_the_trigger():
    from pathlib import Path

    text = Path("docs/product/definitions_v1.md").read_text(encoding="utf-8")
    section = text.split("## 7. Product constants named here", 1)[1].split("\n## 8.", 1)[0]
    trigger = section.index("WTP floor")
    assert "worst day to date" in section[trigger:]
    assert "day_net_sign" in section[trigger:]
