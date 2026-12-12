"""TICKET-1099: the reveal says, per book, how often the day came back after its first trade lost.

Definition, traced from T-001's words ("came back" = the rest of that book's day made at least
what its first trade lost): a day is (book, entry date); its first trade is the earliest entry;
a losing-first day has first.net < 0; it came back when the rest of the day sums to at least
-first.net. The rate is came / losing-first days. Shown only past the day-order shuffle
(b2_shuffle's draws and seed, leave_out.BAND), and only from 30 losing-first days.

Rupees are held in the code as whole integer units (net times a fixed scale, _UNITS in
mirror/metrics.py, 1/10,000 of a rupee) so that a day's sums are exact when the shuffle adds
them up in a different order; the shuffle compares sums with >=, and float addition would not.

Only same-day trades are counted: a trade held past its day is left out of both the first trade
and the rest of the day (the held-trade tests below).

Every fixture is worked by hand from that definition. N is days that came back, M is losing-first
days, and each is written next to the day it comes from.
"""

from __future__ import annotations

import html
import re
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest

from services.production.mirror import metrics as mx
from services.shared.schemas import scope_v1 as s

START = date(2025, 1, 1)
CRUDE = "Crude options"
NIFTY = "NIFTY options"


def t(day: date, at: str, net, symbol="CRUDEOIL"):
    entry = datetime.fromisoformat(f"{day.isoformat()}T{at}:00+05:30")
    return mx.Trip(
        f"{day}-{at}-{symbol}",
        symbol,
        day.isoformat(),
        entry,
        entry + timedelta(minutes=10),
        600,
        Decimal(net),
        1,
        s.RiskUnitSourceV1.PREMIUM_PAID,
    )


def book(trips, name):
    found = [c for c in mx.came_back_by_book(trips) if c.book == name]
    assert found, f"no line for {name}"
    return found[0]


def day_n(i: int) -> date:
    return START + timedelta(days=i)


# ---------- 1. The definition ----------

DEFINITION_DAYS = [
    # 01 Jan: -100 then +60. Rest is up, but less than the loss. Losing-first, did not come back: M+1.
    t(day_n(0), "10:00", -100),
    t(day_n(0), "11:00", 60),
    # 02 Jan: -100 then +100. Rest equals the loss. Losing-first, came back: M+1, N+1.
    t(day_n(1), "10:00", -100),
    t(day_n(1), "11:00", 100),
    # 03 Jan: 0 then -50. A level first trade is not a losing-first day: neither.
    t(day_n(2), "10:00", 0),
    t(day_n(2), "11:00", -50),
    # 04 Jan: -100 alone. A one-trade losing day: M+1, did not come back.
    t(day_n(3), "10:00", -100),
    # 05 Jan: -100, -50, +200, listed out of order. First is the 10:00 one (-100); rest = -50 + 200
    # = 150 >= 100. Losing-first, came back: M+1, N+1.
    t(day_n(4), "12:00", 200),
    t(day_n(4), "10:00", -100),
    t(day_n(4), "11:00", -50),
]
# Expected: N = 2 (02 Jan, 05 Jan), M = 4 (01, 02, 04, 05 Jan).


def test_the_definition_counts_what_t001_says():
    c = book(DEFINITION_DAYS, CRUDE)
    assert (c.came, c.of) == (2, 4)


def test_a_rest_that_is_up_but_less_than_the_first_loss_does_not_count():
    c = book([t(day_n(0), "10:00", -100), t(day_n(0), "11:00", 60)], CRUDE)
    assert (c.came, c.of) == (0, 1)  # M = 1, N = 0


def test_a_rest_equal_to_the_first_loss_counts():
    c = book([t(day_n(0), "10:00", -100), t(day_n(0), "11:00", 100)], CRUDE)
    assert (c.came, c.of) == (1, 1)


def test_a_level_first_trade_is_not_a_losing_first_day():
    c = book([t(day_n(0), "10:00", 0), t(day_n(0), "11:00", -50)], CRUDE)
    assert (c.came, c.of) == (0, 0)


def test_a_one_trade_losing_day_is_in_the_days_and_not_in_the_came_back():
    c = book([t(day_n(0), "10:00", -100)], CRUDE)
    assert (c.came, c.of) == (0, 1)


# ---------- 2. Per book ----------


def test_two_books_on_the_same_day_are_counted_separately():
    day = day_n(0)
    trips = [
        t(day, "10:00", -100),
        t(day, "11:00", 100),  # Crude: first -100, rest +100: N1 M1
        t(day, "10:30", -100, "NIFTY"),
        t(day, "11:30", -50, "NIFTY"),  # NIFTY: first -100, rest -50: N0 M1
    ]
    assert (book(trips, CRUDE).came, book(trips, CRUDE).of) == (1, 1)
    assert (book(trips, NIFTY).came, book(trips, NIFTY).of) == (0, 1)


# ---------- 2b. A trade held past its day is not a same-day trade ----------


def held(day: date, at: str, net, symbol="CRUDEOIL"):
    """Opened on ``day``, closed the next day: not a same-day trade (closed_same_day is False)."""
    entry = datetime.fromisoformat(f"{day.isoformat()}T{at}:00+05:30")
    exit_ = entry + timedelta(days=1)
    return mx.Trip(
        f"{day}-{at}-{symbol}-held",
        symbol,
        day.isoformat(),
        entry,
        exit_,
        86400,
        Decimal(net),
        1,
        s.RiskUnitSourceV1.PREMIUM_PAID,
    )


def test_a_held_trade_that_opened_the_day_does_not_make_it_a_losing_first_day():
    # 01 Jan: a held -100 at 09:30, then a same-day +100 at 10:00. Among same-day trades the day's
    # first is +100, so the day is not losing-first: N = 0, M = 0.
    trips = [held(day_n(0), "09:30", -100), t(day_n(0), "10:00", 100)]
    c = book(trips, CRUDE)
    assert (c.came, c.of) == (0, 0)


def test_a_held_trade_in_the_rest_of_the_day_does_not_make_it_come_back():
    # 01 Jan: same-day -100 at 10:00, same-day +60 at 11:00, a held +500 at 12:00. The held trade
    # is left out, so the rest is +60 < 100: losing-first, did not come back: N = 0, M = 1.
    trips = [t(day_n(0), "10:00", -100), t(day_n(0), "11:00", 60), held(day_n(0), "12:00", 500)]
    c = book(trips, CRUDE)
    assert (c.came, c.of) == (0, 1)


# ---------- 3. The minimum ----------


def losing_first_days(n: int):
    """n days, each -100 then +100: M = n, N = n."""
    return [x for i in range(n) for x in (t(day_n(i), "10:00", -100), t(day_n(i), "11:00", 100))]


def test_29_losing_first_days_is_below_the_minimum():
    c = book(losing_first_days(29), CRUDE)
    assert (c.came, c.of, c.reached_minimum) == (29, 29, False)


def test_30_losing_first_days_reaches_the_minimum():
    c = book(losing_first_days(30), CRUDE)
    assert (c.came, c.of, c.reached_minimum) == (30, 30, True)


# ---------- 4. The band ----------


def only_the_first_loses_and_the_rest_recovers():
    """40 days of [-100, +300]: each is losing-first and came back, so the rate is 1.0. Beside
    them 40 days of [+50, -200] that did not lose first: in a shuffle either trade may come first,
    so about half of those become losing-first days that did not come back, and the shuffled rate
    falls to about one half."""
    out = []
    for i in range(40):
        out += [t(day_n(i), "10:00", -100), t(day_n(i), "11:00", 300)]
    for i in range(40, 80):
        out += [t(day_n(i), "10:00", 50), t(day_n(i), "11:00", -200)]
    return out


def test_a_rate_the_day_order_shuffle_cannot_reach_shows():
    c = book(only_the_first_loses_and_the_rest_recovers(), CRUDE)
    assert (c.came, c.of) == (40, 40)
    assert c.reached_minimum
    assert not c.inside


def test_a_book_where_trade_order_is_irrelevant_is_inside_the_band():
    # 40 days of two equal trades: whichever comes first, the rate is the same.
    trips = [x for i in range(40) for x in (t(day_n(i), "10:00", -100), t(day_n(i), "11:00", -100))]
    c = book(trips, CRUDE)
    assert c.reached_minimum
    assert c.inside


# ---------- 5. Same file, same answer ----------


def test_the_same_file_gives_the_same_answer_twice():
    trips = only_the_first_loses_and_the_rest_recovers()
    first = mx.came_back_by_book(trips)
    assert first and first == mx.came_back_by_book(list(trips))


# ---------- 6. The reveal page ----------

DEFINITION_LINE = "Came back: the rest of that book's day made at least what its first trade lost."


def said(page: str) -> str:
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", page)).split())


def result(name, came, of, *, inside, reached):
    band = (0.4, 0.6) if reached else None
    return mx.CameBack(
        book=name, came=came, of=of, band=band, inside=inside, reached_minimum=reached
    )


@pytest.fixture()
def reveal_with(client, monkeypatch):
    def get(*results):
        monkeypatch.setattr(mx, "came_back_by_book", lambda trips: list(results))
        r = client.get("/mirror/reveal", follow_redirects=False)
        assert r.status_code == 200
        return said(r.text)

    return get


def test_the_page_says_the_definition_and_a_figure_line_only_past_the_shuffle(reveal_with):
    page = reveal_with(result(CRUDE, 40, 40, inside=False, reached=True))
    assert DEFINITION_LINE in page
    assert f"{CRUDE}: came back on 40 of 40 days its first trade lost." in page
    assert "can't answer this clearly enough yet" not in page


def test_inside_the_shuffle_the_state_shows_and_no_figure(reveal_with):
    page = reveal_with(result(CRUDE, 20, 40, inside=True, reached=True))
    assert f"{CRUDE}: your file can't answer this clearly enough yet." in page
    assert "came back on" not in page


def test_below_the_minimum_the_state_shows_and_no_figure(reveal_with):
    page = reveal_with(result(NIFTY, 5, 6, inside=True, reached=False))
    assert f"{NIFTY}: your file can't answer this clearly enough yet." in page
    assert "came back on" not in page


def test_each_book_gets_one_line(reveal_with):
    page = reveal_with(
        result(CRUDE, 40, 40, inside=False, reached=True),
        result(NIFTY, 5, 6, inside=True, reached=False),
    )
    assert f"{CRUDE}: came back on 40 of 40 days its first trade lost." in page
    assert f"{NIFTY}: your file can't answer this clearly enough yet." in page


def test_the_reveal_on_the_fixture_record_is_one_line_per_book_and_never_the_old_reading(
    client, monkeypatch
):
    seen = []
    real = mx.came_back_by_book

    def spy(trips):
        seen.extend(real(trips))
        return list(seen)

    monkeypatch.setattr(mx, "came_back_by_book", spy)
    page = said(client.get("/mirror/reveal").text)
    assert DEFINITION_LINE in page
    assert seen, "the fixture record has at least one book"
    books = [c.book for c in seen]
    assert len(set(books)) == len(books)
    # One line per book: a figure line or the state line, and each book named once as a line.
    lines = page.count(": came back on ") + page.count(
        ": your file can't answer this clearly enough yet."
    )
    assert lines == len(books)
    for name in books:
        assert page.count(f"{name}: ") == 1
    assert "the rest of the day was up" not in page.lower()


def test_the_old_reading_is_nowhere_in_the_code_or_the_template():
    for path in (
        "services/production/mirror/metrics.py",
        "services/production/api/routes_reveal.py",
        "services/production/api/templates/reveal.html",
    ):
        text = Path(path).read_text(encoding="utf-8").lower()
        assert "the rest of the day was up" not in text
