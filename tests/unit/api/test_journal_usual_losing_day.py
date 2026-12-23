"""A losing Journal day is set beside his usual losing day [TICKET-1160].

Gate (approved by rikk, 3 Dec 2026; definition settled the same day, definitions_v1 §10):
1. A day's result is daily_series's; a losing day is below zero; his usual losing day is the
   median of his losing days, the day included (an even count takes the mean of the middle
   two); nothing under 10 losing days; the five worst days are not the baseline.
2. On a losing day: "Across your {n} losing days, the usual one ended about {median} down.
   This one ended {net} down." (D9 signed by rikk, 3 Dec 2026.) A winning or level day prints nothing; a short record nothing.
3. One computation, in mirror/metrics.py, pinned on hand-worked values below.
4. No cause, no verdict; shown only with the rest of the day's result (1152 gate 3).
5. Rendered-page tests: a losing day with the line, a winning day without, a short record without.

Hand-worked, before the run:
  ELEVEN: losing days -100 -200 -300 -400 -500 -600 -700 -800 -900 -1,000 -5,000, plus two
    winning days (+300, +700) and one level day (0). Sorted, the 6th of 11 is -600.
  TEN: the same without -5,000: middle two -500 and -600, mean -550.
  NINE: under the minimum of 10: nothing.
  The contract fixture (tests/fixtures/mirror_contract/main.json) has 8 days, all losing:
    -12,000 -8,000 -2,000 -1,000 -1,000 -500 -300 -200. Under 10, so nothing prints. With the
    minimum lowered to 8 for the page's wiring, the middle two are -1,000 and -1,000: -1,000.
    2026-09-02 ended -8,000.
"""

from __future__ import annotations

import html as htmllib
import re
from decimal import Decimal

import pytest

from services.production.mirror import metrics as mx
from tests.helpers.journals import CSRF, _journals, journals_client, journals_engine

D = Decimal


def _days(*nets) -> list[mx.DayNet]:
    return [mx.DayNet(f"2026-01-{i + 1:02d}", D(n), 1) for i, n in enumerate(nets)]


LOSSES = (-100, -200, -300, -400, -500, -600, -700, -800, -900, -1000)
ELEVEN = _days(*LOSSES, -5000, 300, 700, 0)
TEN = _days(*LOSSES, 300, 700, 0)
NINE = _days(*LOSSES[:9], 300)


# ---------- Gate 1 and 3: the figure ----------


def test_the_minimum_is_ten_losing_days():
    assert mx.USUAL_LOSING_DAY_MINIMUM == 10


def test_eleven_losing_days_take_the_middle_one():
    usual = mx.usual_losing_day(ELEVEN, "2026-01-11")  # the -5,000 day
    assert usual is not None
    assert (usual.median, usual.days, usual.this_day) == (D(-600), 11, D(-5000))


def test_ten_losing_days_take_the_mean_of_the_middle_two():
    usual = mx.usual_losing_day(TEN, "2026-01-01")  # the -100 day
    assert (usual.median, usual.days, usual.this_day) == (D(-550), 10, D(-100))


def test_nine_losing_days_say_nothing():
    assert mx.usual_losing_day(NINE, "2026-01-01") is None


@pytest.mark.parametrize("day", ["2026-01-12", "2026-01-13", "2026-01-14"])  # +300, +700, 0
def test_a_winning_or_level_day_says_nothing(day):
    assert mx.usual_losing_day(ELEVEN, day) is None


def test_a_day_not_in_the_record_says_nothing():
    assert mx.usual_losing_day(ELEVEN, "2025-12-31") is None


# ---------- Gate 2, 4 and 5: the page ----------

SIX_TRADE_DAY = "2026-09-02"
WINNING_DAY = "2026-09-01"


@pytest.fixture()
def engine():
    return journals_engine()


@pytest.fixture()
def client(engine):
    return journals_client(engine)


def _readable(html: str) -> str:
    main = html.split("<main", 1)[1].split("</main>", 1)[0]
    text = htmllib.unescape(" ".join(re.sub(r"<[^>]+>", " ", main).split()))
    return re.sub(r" ([,.;])", r"\1", text)


def _id_of(engine, day: str) -> int:
    return next(j.id for j in _journals(engine) if j.period_start == day == j.period_end)


def _shown(client, journal_id: int) -> str:
    """The day with its result open: he skips the questions (1152's plain link)."""
    page = client.get(f"/journals/{journal_id}").text
    if "Do you remember this day?" in page:
        client.post(
            f"/journals/{journal_id}/remember",
            data={"answer": "yes", "csrf_token": CSRF.search(page).group(1)},
        )
    return client.get(f"/journals/{journal_id}?then=day").text


LINE = "This day −₹8,000 Your usual losing day −₹1,000 Across your 8 losing days."
"""TICKET-1390: the sentence signed 3 Dec 2026 became the gate's two bars, "This day" and "Your
usual losing day", with "Across your {n} losing days." under them (same figures, by hand)."""
USUAL = "Your usual losing day"


def test_a_losing_day_says_where_it_sits(engine, client, monkeypatch):
    monkeypatch.setattr(mx, "USUAL_LOSING_DAY_MINIMUM", 8)
    page = _readable(_shown(client, _id_of(engine, SIX_TRADE_DAY)))
    assert LINE in page, page


def test_the_line_waits_for_the_days_result(engine, client, monkeypatch):
    monkeypatch.setattr(mx, "USUAL_LOSING_DAY_MINIMUM", 8)
    page = _readable(client.get(f"/journals/{_id_of(engine, SIX_TRADE_DAY)}").text)
    assert "How did it end?" in page, "the day asks first"  # first since TICKET-1389
    assert USUAL not in page


def test_a_short_record_says_nothing(engine, client):
    page = _readable(_shown(client, _id_of(engine, SIX_TRADE_DAY)))
    assert "Down ₹8,000 at 12:30 at worst" in page, "the day's result is open"
    assert USUAL not in page


def test_a_winning_day_says_nothing(engine, client, monkeypatch):
    """Trips are insert-only, so 1 Sep is made a winning day where the page reads day results:
    daily_series, the one place a day's result is decided (definitions section 10)."""
    real = mx.daily_series

    def one_day_won(trips):
        return [
            mx.DayNet(d.trading_day, -d.net if d.trading_day == WINNING_DAY else d.net, d.trips)
            for d in real(trips)
        ]

    monkeypatch.setattr(mx, "daily_series", one_day_won)
    monkeypatch.setattr(mx, "USUAL_LOSING_DAY_MINIMUM", 7)
    page = _readable(_shown(client, _id_of(engine, WINNING_DAY)))
    assert "finished" in page, "the day's result is open"
    assert USUAL not in page
    other = _readable(_shown(client, _id_of(engine, SIX_TRADE_DAY)))
    assert "Across your 7 losing days" in other, "the record's other days still lost"


@pytest.mark.parametrize("word", ["worse", "bad", "should", "better", "unusual"])
def test_the_line_carries_no_verdict(engine, client, monkeypatch, word):
    monkeypatch.setattr(mx, "USUAL_LOSING_DAY_MINIMUM", 8)
    page = _readable(_shown(client, _id_of(engine, SIX_TRADE_DAY)))
    assert USUAL in page
    line = page[page.index("This day −") :][:160]
    assert word not in line.lower(), line
