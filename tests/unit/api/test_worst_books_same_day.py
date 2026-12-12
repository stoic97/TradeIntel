"""TICKET-1134: Your books on your worst days counts days the way the rest of Your numbers does.

Found in train-3 UAT (staging, 30 Nov 2026): the Worst day tile and the calendar read a day's
same-day trades, but "Your books on your worst days" added in a position held for months that
closed that day, so the same date showed two results on one page, and the held position decided
which days ranked as worst.

Pinned here, on a made-up record read through the page: the grid's row for a day equals that
day's calendar cell; a position held past the day is in neither; and the grid's links carry the
same "closed the day it opened" filter the calendar's do.

The record, worked by hand. Two books: NIFTY options (same-day trades) and Stocks and ETFs (one
ETF). Twenty-four NIFTY trades, four a day on six days, each day's four alike:
  day 1  -100 x 4 = -400      day 4  -250 x 4 = -1,000
  day 2  -150 x 4 = -600      day 5   -50 x 4 =   -200
  day 3  -200 x 4 = -800      day 6   +80 x 4 =   +320
The ETF was bought 40 days before day 2 and sold on day 2 for -2,000.
Same-day: day 2 is -600, the third worst. Counting the ETF it would be -2,600, the worst.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta
from decimal import Decimal
from html import unescape
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

from services.production.api.app import create_app
from services.production.mirror import loader
from services.production.mirror import metrics as mx
from services.shared.schemas import scope_v1 as s
from tests.helpers.upload import CSRF, sign_up

IST = ZoneInfo("Asia/Kolkata")
D = Decimal
DAYS = ["2026-03-02", "2026-03-03", "2026-03-04", "2026-03-05", "2026-03-06", "2026-03-09"]
EACH = [-100, -150, -200, -250, -50, 80]
HELD_CLOSES = DAYS[1]


def option(tid: str, day: str, k: int, net: int) -> mx.Trip:
    entry = datetime.fromisoformat(f"{day}T09:30").replace(tzinfo=IST) + timedelta(minutes=20 * k)
    leave = entry + timedelta(minutes=10)
    line = mx.TradeLine(
        "NIFTY",
        "OPT",
        "Buy",
        75,
        D(100),
        D(100),
        D(net),
        strike=D(24000),
        option_type="CE",
        entry_ts=entry,
    )
    return mx.Trip(
        trip_id=tid,
        symbol="NIFTY",
        trading_day=day,
        entry_ts=entry,
        exit_ts=leave,
        holding_seconds=600,
        net=D(net),
        lots=1,
        risk_unit_source=s.RiskUnitSourceV1.PREMIUM_PAID,
        is_option=True,
        lines=(line,),
    )


def held_etf() -> mx.Trip:
    leave = datetime.fromisoformat(f"{HELD_CLOSES}T15:08").replace(tzinfo=IST)
    entry = leave - timedelta(days=40)
    line = mx.TradeLine("NASDAQ ETF", "EQ", "Buy", 10, D(100), D(100), D(-2000), entry_ts=entry)
    return mx.Trip(
        trip_id="etf",
        symbol="NASDAQ ETF",
        trading_day=entry.date().isoformat(),
        entry_ts=entry,
        exit_ts=leave,
        holding_seconds=int((leave - entry).total_seconds()),
        net=D(-2000),
        lots=None,
        risk_unit_source=s.RiskUnitSourceV1.PREMIUM_PAID,
        is_option=False,
        lines=(line,),
    )


RECORD = [
    option(f"n{d}{k}", day, k, net)
    for d, (day, net) in enumerate(zip(DAYS, EACH, strict=True))
    for k in range(4)
] + [held_etf()]


@pytest.fixture()
def numbers_page(engine, monkeypatch):
    client = sign_up(TestClient(create_app()), engine, "N-4", "worstbooks")
    client.post(
        "/upload/demo", data={"csrf_token": CSRF.search(client.get("/upload").text).group(1)}
    )
    real = loader.load_for
    monkeypatch.setattr(loader, "load_for", lambda sess, trader: (RECORD, real(sess, trader)[1]))
    return client.get("/numbers").text


def section(page: str, anchor: str) -> str:
    start = page.index(f'id="{anchor}"')
    end = page.find("</section>", start)
    return page[start:end]


def plain(html: str) -> str:
    return " ".join(unescape(re.sub(r"<[^>]+>", " ", html)).split())


def test_the_record_has_two_books_and_one_position_held_past_the_day():
    assert len(mx.book_groups(RECORD)) == 2
    assert [t.trip_id for t in RECORD if not t.closed_same_day] == ["etf"]


def test_the_held_day_reads_its_same_day_result_in_the_grid(numbers_page):
    grid = plain(section(numbers_page, "worst-books"))
    assert "−₹600" in grid, "the grid's day 2 is its same-day result"
    assert "−₹2,600" not in grid, "the held ETF is not added to the day it closed"


def test_the_worst_days_rank_by_same_day_results(numbers_page):
    rows = re.findall(
        r'href="[^"]*closed_day=(\d{4}-\d{2}-\d{2})[^"]*"', section(numbers_page, "worst-books")
    )
    first_seen = list(dict.fromkeys(rows))
    # Worst first: day 4 (-1,000), day 3 (-800), day 2 (-600), day 1 (-400), day 5 (-200).
    assert first_seen[:3] == [DAYS[3], DAYS[2], DAYS[1]]


def test_the_grids_links_carry_the_same_day_filter(numbers_page):
    links = re.findall(r'href="([^"]*closed_day=[^"]*)"', section(numbers_page, "worst-books"))
    assert links and all("same_day=yes" in unescape(h) for h in links), links


def test_the_grid_and_the_calendar_agree_on_the_held_day(numbers_page):
    cal = section(numbers_page, "calendar")
    cell = re.search(rf'href="[^"]*closed_day={HELD_CLOSES}[^"]*"[^>]*>.*?</a>', cal, re.DOTALL)
    assert cell, "the calendar has a cell for the day the ETF closed"
    assert "600" in plain(cell.group(0)) or "0.6k" in plain(cell.group(0))
