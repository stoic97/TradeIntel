"""TICKET-1441: "Before the session" after the close is for the next trading day, and "That day's
Journal" opens the day.

Gate:
1. "Before the session" sets a rule for today when the session hasn't closed yet. Tapped after the
   close, or on a non-trading day, it sets a rule for the next trading day, and the page names it.
2. "That day's Journal" opens the day Journal when he has one for that date; without one, that
   day's page (/mirror/day/<date>). Never the Journal list.
3. No new trader-facing words; the day is written as the page already writes days.

The days are read off the exchanges' 2026 calendar by hand: Thu 24 Dec is open, Fri 25 Dec
(Christmas) is shut, 26 and 27 Dec are a weekend, Mon 28 Dec is open. NSE closes at 15:30, MCX at
23:30. The record is tests.helpers.read_again.FILE (made up): 02, 03 and 04 Jan 2024.
"""

from __future__ import annotations

import dataclasses
import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import delete, select

from services.production.api import routes_rules
from services.production.db import models as m
from services.production.db.session import make_session
from services.production.rules import adherence as A
from services.shared.market import closures
from services.shared.schemas import scope_v1 as s
from tests.helpers.form_token import token_for
from tests.helpers.read_again import send
from tests.helpers.read_again import words as _words
from tests.helpers.rule_clock import IST, set_clock


def words(page: str) -> str:
    return _words(page).replace(" .", ".")


def tap(client, value: str = "3") -> str:
    """One tap on Before the session; the page he lands on, read aloud."""
    r = client.post(
        "/rules/today",
        data={"factor": "most_trades", "value": value, "csrf_token": token_for(client)},
    )
    assert r.status_code == 200
    return words(r.text)


def days_set(engine) -> list[tuple[str, str]]:
    with make_session(engine) as sess:
        rows = sess.scalars(select(m.RuleDeclaration).order_by(m.RuleDeclaration.id))
        return [(r.applies_from, r.applies_to) for r in rows]


# ---------- gate 1: which day a tap is for, and the page names it ----------


@pytest.mark.parametrize("at", ["08:00", "15:29"])
def test_before_the_close_it_is_for_today(client, engine, monkeypatch, at):
    set_clock(monkeypatch, "2026-12-24", at)
    said = tap(client)
    assert days_set(engine) == [("2026-12-24", "2026-12-24")]
    assert "Tap one in each row, for today." in said
    assert "Set for today: At most 3 trades in a day." in said


@pytest.mark.parametrize(
    ("day", "at", "for_day", "named"),
    [
        ("2026-12-23", "15:30", "2026-12-24", "24 Dec 2026"),  # the close itself: the next day
        ("2026-12-24", "18:00", "2026-12-28", "28 Dec 2026"),  # over a holiday and a weekend
        ("2026-12-25", "10:00", "2026-12-28", "28 Dec 2026"),  # a weekday holiday
        ("2026-12-26", "10:00", "2026-12-28", "28 Dec 2026"),  # a Saturday
        ("2026-12-31", "16:00", "2027-01-01", "01 Jan 2027"),  # into the next year
        ("2027-01-02", "10:00", "2027-01-04", "04 Jan 2027"),  # a Saturday in it
        ("2027-01-25", "16:00", "2027-01-27", "27 Jan 2027"),  # over Republic Day
        ("2027-12-31", "16:00", "2028-01-03", "03 Jan 2028"),  # past the announced days
        ("2028-01-01", "10:00", "2028-01-03", "03 Jan 2028"),  # a Saturday past them
    ],
)
def test_after_the_close_or_on_a_shut_day_it_is_for_the_next_trading_day(
    client, engine, monkeypatch, day, at, for_day, named
):
    set_clock(monkeypatch, day, at)
    before = words(client.get("/rules/today").text)
    assert f"Tap one in each row, for {named}." in before  # named before he taps
    said = tap(client)
    assert days_set(engine) == [(for_day, for_day)]
    assert f"Set for {named}: At most 3 trades in a day." in said
    assert "for today" not in said


@pytest.mark.parametrize(
    ("day", "at", "for_day"),
    [
        ("2026-12-24", "16:00", "2026-12-24"),  # NSE has closed, his exchange has not
        ("2026-12-24", "23:30", "2026-12-28"),
    ],
)
def test_the_close_is_his_own_exchanges(client, engine, monkeypatch, day, at, for_day):
    monkeypatch.setattr(
        closures, "main_exchange", lambda _trades: ("MCX", frozenset({"morning", "evening"}))
    )
    set_clock(monkeypatch, day, at)
    tap(client)
    assert days_set(engine) == [(for_day, for_day)]


def test_on_the_day_itself_the_limit_set_the_evening_before_reads_as_todays(
    client, engine, monkeypatch
):
    set_clock(monkeypatch, "2026-12-24", "18:00")
    tap(client)
    set_clock(monkeypatch, "2026-12-28", "08:30")
    said = words(client.get("/rules/today").text)
    assert "Set for today: At most 3 trades in a day." in said


def test_todays_limit_is_not_shown_as_the_next_days(client, engine, monkeypatch):
    set_clock(monkeypatch, "2026-12-24", "09:00")
    tap(client, "3")
    set_clock(monkeypatch, "2026-12-24", "18:00")
    assert "Set for" not in words(client.get("/rules/today").text)


@dataclass(frozen=True)
class Trade:
    trip_id: str
    trading_day: str
    entry_ts: datetime
    exit_ts: datetime
    net: Decimal = Decimal(0)
    lots: int = 1


def _trade(trip_id: str, day: str, at: str) -> Trade:
    entry = datetime.fromisoformat(f"{day}T{at}").replace(tzinfo=IST)
    return Trade(trip_id, day, entry, entry + timedelta(minutes=5))


def test_it_governs_only_trades_opened_on_that_day(client, engine, monkeypatch):
    now = set_clock(monkeypatch, "2026-12-24", "16:00")
    tap(client)
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader)).one()
        (rule,) = routes_rules._rules(sess, trader)
    trades = [
        _trade("that-evening", "2026-12-24", "18:00"),
        _trade("the-day", "2026-12-28", "09:20"),
        _trade("the-day-after", "2026-12-29", "09:20"),
    ]
    (count,) = A.count([dataclasses.replace(rule, declared_at=now)], trades)
    assert [c.trip_id for c in count.trades] == ["the-day"]


def test_an_earlier_limit_is_dated_by_the_day_it_was_for(client, engine, monkeypatch):
    send(client)  # his file ends long before the day the limit is for
    set_clock(monkeypatch, "2026-12-24", "18:00")
    tap(client, "3")
    tap(client, "5")
    page = client.get("/rules").text
    earlier = words(re.search(r'data-section="earlier".*?</section>', page, re.DOTALL).group(0))
    assert "At most 3 trades in a day For 28 Dec 2026" in earlier
    assert "At most 5 trades in a day For 28 Dec 2026" in earlier
    assert "Counted from" not in earlier


# ---------- gate 2: That day's Journal ----------


def _way_on(client, day: str) -> str | None:
    """Where "That day's Journal" goes from the day's own section, or None when it isn't there."""
    page = client.get(f"/rules?day={day}").text
    section = re.search(r'<section[^>]*id="day".*?</section>', page, re.DOTALL).group(0)
    found = re.search(r'<a class="link" href="([^"]+)">That day\'s Journal ›</a>', section)
    return found.group(1) if found else None


def _only_journal(engine, day: str, unit: s.JournalUnit, start: str, end: str) -> int:
    """Keep one of his Journals, as this unit over these days; its id."""
    with make_session(engine) as sess:
        kept = sess.scalars(select(m.Journal).where(m.Journal.period_start == day)).first()
        values = {c.name: getattr(kept, c.name) for c in m.Journal.__table__.columns}
        sess.execute(delete(m.Journal))
        values |= {"unit": unit, "period_start": start, "period_end": end}
        sess.execute(m.Journal.__table__.insert().values(**values))
        sess.commit()
        return values["id"]


def test_a_day_with_a_journal_opens_it(client, engine):
    send(client)
    journal = _only_journal(engine, "2024-01-02", s.JournalUnit.DAY, "2024-01-02", "2024-01-02")
    assert _way_on(client, "2024-01-02") == f"/journals/{journal}"


def test_a_day_without_one_opens_the_days_page(client, engine):
    send(client)
    _only_journal(engine, "2024-01-02", s.JournalUnit.DAY, "2024-01-02", "2024-01-02")
    href = _way_on(client, "2024-01-03")
    assert href == "/mirror/day/2024-01-03"
    assert client.get(href, follow_redirects=False).status_code == 200


def test_a_journal_over_several_days_is_not_that_days(client, engine):
    send(client)
    _only_journal(engine, "2024-01-02", s.JournalUnit.WEEK, "2024-01-01", "2024-01-07")
    assert _way_on(client, "2024-01-03") == "/mirror/day/2024-01-03"


def test_a_day_with_no_trades_has_no_page_so_no_link(client, engine):
    send(client)
    assert client.get("/mirror/day/2024-01-01").status_code == 404
    assert _way_on(client, "2024-01-01") is None
