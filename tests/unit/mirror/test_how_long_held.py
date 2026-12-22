"""TICKET-1294: "How long you held", a fact page in chapter 2.

One row per holding time (under 5 minutes, 5 to 30 minutes, 30 minutes to 2 hours, 2 hours to
the close, held overnight, held a week or more), each with its trades, its result after charges
and how many of 100 made money; his winners' and losers' median hold side by side above them;
every row opens its trades. A row under 30 trades shows its trades and result, and no rate.

The expected figures below are worked by hand from the gate's buckets and the existing
definition of a trip's hold (exit time less entry time; held overnight when closed on a later
date than it opened). None is read back from the program.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta
from decimal import Decimal as D
from zoneinfo import ZoneInfo

import pytest

from services.production.api import scope_map as S
from services.production.mirror import metrics as mx
from services.shared.schemas import scope_v1 as s

IST = ZoneInfo("Asia/Kolkata")

# The words, typed from the D9 request on the ticket (comment 18594), signed in 18595.
TITLE = "How long you held"
ROW_LABELS = (
    "Under 5 minutes",
    "5 to 30 minutes",
    "30 minutes to 2 hours",
    "2 hours to the close",
    "Held past the day, under a week",
    "Held a week or more",
)


def _trip(tid: str, opened: datetime, held: timedelta, net: int) -> mx.Trip:
    closed = opened + held
    return mx.Trip(
        trip_id=tid,
        symbol="NIFTY",
        trading_day=opened.date().isoformat(),
        entry_ts=opened,
        exit_ts=closed,
        holding_seconds=int(held.total_seconds()),
        net=D(net),
        lots=1,
        risk_unit_source=s.RiskUnitSourceV1.PREMIUM_PAID,
    )


MON = datetime(2026, 3, 2, 9, 30, tzinfo=IST)


def _many(prefix: str, n: int, held: timedelta, nets: list[int]) -> list[mx.Trip]:
    """n trades opened a minute apart on one Monday morning, each held ``held``; the nets
    repeat in order."""
    return [
        _trip(f"{prefix}{i}", MON + timedelta(minutes=i), held, nets[i % len(nets)])
        for i in range(n)
    ]


# Hand-worked fixture.
# Under 5 minutes: 30 trades held 2 minutes, nets cycling +100, -50, -50.
#   10 wins (+100 each), 20 losses (-50 each): net 1000 - 1000 = 0; made money 10 of 30 = 33.3
# 5 to 30 minutes: 30 trades held 10 minutes, nets cycling +200, -100.
#   15 wins, 15 losses: net 3000 - 1500 = 1500; made money 15 of 30 = 50
# 30 minutes to 2 hours: 4 trades held 45 minutes: +300, -100, -100, 0 (a scratch).
#   net 100; 4 trades, under 30: no rate
# 2 hours to the close: 2 trades held 3 hours: -400, -200: net -600; no rate
# Held past the day, under a week: 1 trade held 1 day: +500; no rate
# Held a week or more: 1 trade held 10 days: -700; no rate
#
# Edges: exactly 5 minutes is "5 to 30 minutes"; exactly 30 minutes is "30 minutes to 2 hours";
# exactly 2 hours is "2 hours to the close"; exactly 7 days is "a week or more".
FIXTURE = (
    _many("a", 30, timedelta(minutes=2), [100, -50, -50])
    + _many("b", 30, timedelta(minutes=10), [200, -100])
    + [
        _trip("c0", MON, timedelta(minutes=45), 300),
        _trip("c1", MON, timedelta(minutes=45), -100),
        _trip("c2", MON, timedelta(minutes=45), -100),
        _trip("c3", MON, timedelta(minutes=45), 0),
        _trip("d0", MON, timedelta(hours=3), -400),
        _trip("d1", MON, timedelta(hours=3), -200),
        _trip("e0", MON, timedelta(days=1), 500),
        _trip("f0", MON, timedelta(days=10), -700),
    ]
)


def test_the_buckets_are_the_gates_six_in_order():
    assert [label for _, label in mx.HELD_BUCKETS] == list(ROW_LABELS)


@pytest.mark.parametrize(
    "held, closes_next_day, bucket",
    [
        (timedelta(seconds=299), False, "Under 5 minutes"),
        (timedelta(minutes=5), False, "5 to 30 minutes"),
        (timedelta(minutes=29, seconds=59), False, "5 to 30 minutes"),
        (timedelta(minutes=30), False, "30 minutes to 2 hours"),
        (timedelta(hours=2), False, "2 hours to the close"),
        (timedelta(hours=5), False, "2 hours to the close"),
        (timedelta(hours=20), True, "Held past the day, under a week"),
        (timedelta(days=6, hours=23), True, "Held past the day, under a week"),
        (timedelta(days=7), True, "Held a week or more"),
    ],
)
def test_each_hold_falls_in_one_bucket(held, closes_next_day, bucket):
    opened = datetime(2026, 3, 2, 9, 15, tzinfo=IST) if not closes_next_day else MON
    t = _trip("x", opened, held, 10)
    assert t.closed_same_day is not closes_next_day
    labels = dict(mx.HELD_BUCKETS)
    assert labels[mx.held_bucket(t)] == bucket


def test_every_row_counts_trades_net_and_rate_as_worked_by_hand():
    by = mx.held_by_time(FIXTURE)
    got = [(r.label, r.trades, r.net, r.rate_percent) for r in by.rows]
    assert got == [
        ("Under 5 minutes", 30, D(0), D("33.3")),
        ("5 to 30 minutes", 30, D(1500), D(50)),
        ("30 minutes to 2 hours", 4, D(100), None),
        ("2 hours to the close", 2, D(-600), None),
        ("Held past the day, under a week", 1, D(500), None),
        ("Held a week or more", 1, D(-700), None),
    ]
    assert [r.enough for r in by.rows] == [True, True, False, False, False, False]
    assert sum(r.trades for r in by.rows) == len(FIXTURE)


def test_winners_and_losers_median_hold_side_by_side():
    by = mx.held_by_time(FIXTURE)
    # Winners: 10 x 2 min, 15 x 10 min, 1 x 45 min, 1 x 1 day = 27 holds; the 14th is 10 min.
    assert by.winners_median_seconds == 600
    # Losers: 20 x 2 min, 15 x 10 min, 2 x 45 min, 2 x 3 h, 1 x 10 days = 40 holds;
    # the 20th and 21st are 2 and 10 min, so the median is 6 minutes.
    assert by.losers_median_seconds == 360


def test_a_bucket_with_no_trades_is_kept_with_none():
    by = mx.held_by_time(FIXTURE[:30])
    assert [r.trades for r in by.rows] == [30, 0, 0, 0, 0, 0]
    assert by.rows[1].rate_percent is None and by.rows[1].net == 0


# ---------- the page ----------


def _section(html: str) -> str:
    found = re.search(r'<section class="held"[^>]*>(.*?)</section>', html, flags=re.S)
    assert found, "the page has no held section"
    return found.group(1)


def _text(html: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)).strip()


def test_every_row_has_a_short_form_for_the_dial():
    """Chapter 2's seven wedges leave each slice too narrow for a row's full words."""
    from services.production.api import held as HLD

    assert set(HLD.ON_THE_DIAL) == {k for k, _ in mx.HELD_BUCKETS}
    assert all(len(w) <= len("Week or more") for w in HLD.ON_THE_DIAL.values())


def test_the_page_is_in_chapter_two():
    chapter, _ = S.chapter_of("held")
    assert chapter.number == 2
    assert S.FACTS["held"].title == TITLE


def test_the_page_shows_every_row_with_its_trades_and_both_holds(client):
    page = client.get("/mirror/fact/held")
    assert page.status_code == 200
    assert re.search(r"<h1[^>]*>\s*" + TITLE + r"\s*</h1>", page.text)
    held = _section(page.text)
    text = _text(held)
    assert "Your winners" in text and "Your losers" in text
    heads = [_text(h) for h in re.findall(r"<th>(.*?)</th>", held, flags=re.S)]
    assert heads[:4] == ["Held", "Trades", "Result", "Made money (of 100)"]
    body = held[held.index("<tbody>") :]
    firsts = [_text(row) for row in re.findall(r"<tr><td>(.*?)</td>", body, flags=re.S)]
    assert firsts == list(ROW_LABELS)


def test_each_row_with_trades_opens_exactly_its_trades(client):
    held = _section(client.get("/mirror/fact/held").text)
    links = re.findall(r'href="([^"]*/mirror/fact/held/trades[^"]*)"', held)
    assert links, "no row opens its trades"
    for href in links:
        assert "held=" in href
        assert client.get(href.replace("&amp;", "&")).status_code == 200


def test_nothing_on_the_page_reads_a_cause_or_a_should(client):
    text = _text(client.get("/mirror/fact/held").text).lower()
    for word in ("should", "because", "hope", "better", "worse", "too long", "too soon"):
        assert word not in text, word


def test_the_signed_words_are_on_the_page(client):
    text = _text(client.get("/mirror/fact/held").text)
    for words in (
        "Your result by how long you held, after charges",
        "shows its trades and result, not how many of 100 made money.",
        "Every trade, by how long it was held:",
        ", the median",
    ):
        assert words in text, words
