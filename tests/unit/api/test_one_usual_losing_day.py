"""TICKET-1360: "your usual losing day" is one figure on every page, counted on same-day trades.

The ruling, rikk as founder, 21 Dec 2026 (ruling (a)): definitions section 10 is amended. A
day's losing result for "usual losing day" counts the trades opened and closed that day; a
position held past the day is not in the usual. The Journal follows it, with its day set beside
the usual as today. Held positions stay visible: still on the Journal's day and in the
held-overnight figures, just not in this one median. On a made-up record both pages print the
same figure.

Before: Your process took the median over same-day trades (1353), and the Journal took it over
``daily_series`` of every trade, so a held loss moved the Journal's figure only.

The made-up record, gross with no charges, worked by hand:

  Ten same-day losing days, two trades each (the Journal writes a page a day from two trades a
  day), each losing half the day's result:
    01 Oct -100, 02 Oct -200, 05 Oct -300, 06 Oct -400, 07 Oct -500,
    08 Oct -600, 09 Oct -700, 12 Oct -800, 13 Oct -900, 14 Oct -1,000.
  One held position: opened 15 Oct (no same-day trade that day), closed 20 Oct: -20,000,
    counted on 15 Oct, the day it was opened.
  One winning day after it, 21 Oct, two trades of +50: +100. A winning day is not in the
    usual; it makes 15 Oct a finished day with a later one after it.

  Same-day losing days: 10, the minimum. An even count takes the mean of the middle two:
    (-500 + -600) / 2 = -550. Both pages print ₹550; the Journal says across 10 losing days.
  With the held loss in (the Journal before): 11 losing days, sorted -20,000 -1,000 -900 -800
    -700 -600 ...; the 6th of 11 is -600. That is the figure this ticket takes away.
  The held position's own Journal day, 15 Oct, still ends ₹20,000 down beside the usual ₹550.

Below the minimum (rikk's review of #558, 23 Dec 2026): Your process takes the same 10-losing-day
minimum from metrics as the Journal, so both pages give one answer. The same record with its
first nine same-day losing days only (01 Oct to 13 Oct): 9 losing days, one short. Neither page
prints a usual losing day; Your process says "9 losing days: too few for this line." Before, it
printed the median of the nine, -500.

A day-level file (main after 1390, 23 Dec 2026): the same record with every side at midnight, the
way a file with each trade's day and no time reads. Its day has no path to draw, so the day page
takes the usual from its second place; it gives the same answer: across 10 losing days, ₹550.
Before, that place took every trade, the held loss in: across 11 losing days, ₹600. On the
nine-day record it took the same place whenever the Journal had no usual, and printed across 10
losing days (the nine and the held loss), ₹550; now it prints none. On such a file Your process
keeps the usual and says "Not in your file: trade times" in place of the days down at some point.

The Journal day's usual reads 1390's block: "This day", "Your usual losing day", and "Across your
N losing days." under them.
"""

from __future__ import annotations

import re

import pytest

from services.production.mirror import metrics as mx
from tests.helpers.journals import CSRF, _journals, journals_client, journals_engine

LOSING_DAYS = (
    "2026-10-01",
    "2026-10-02",
    "2026-10-05",
    "2026-10-06",
    "2026-10-07",
    "2026-10-08",
    "2026-10-09",
    "2026-10-12",
    "2026-10-13",
    "2026-10-14",
)
HELD_OPENED, HELD_CLOSED = "2026-10-15", "2026-10-20"
WON_DAY = "2026-10-21"
READ_DAY = "2026-10-14"  # a same-day losing day, -1,000


def _row(tid: str, day: str, opened: str, closed: str, net: int, closed_on: str = "") -> dict:
    return {
        "trip_id": tid,
        "trading_day": day,
        "entry_ts": f"{day}T{opened}:00+05:30",
        "exit_ts": f"{closed_on or day}T{closed}:00+05:30",
        "net": str(net),
        "gross": str(net),
        "fees": "0",
        "quantity": 100,
        "risk_unit_source": "declared_budget",
        "exchange": "MCX",
        "symbol": "WIDGETOIL",
    }


def record(losing_days: tuple[str, ...] = LOSING_DAYS, timed: bool = True) -> list[dict]:
    """``timed=False``: every side at midnight, a day-level file's trade with no time."""

    def at(hhmm: str) -> str:
        return hhmm if timed else "00:00"

    rows = []
    for k, day in enumerate(losing_days, start=1):  # two trades of k x 50: day k loses k x 100
        rows += [
            _row(f"l{k:02d}a", day, at("10:10"), at("10:40"), -50 * k),
            _row(f"l{k:02d}b", day, at("11:10"), at("11:40"), -50 * k),
        ]
    rows.append(_row("held", HELD_OPENED, at("10:10"), at("11:00"), -20000, closed_on=HELD_CLOSED))
    rows += [
        _row("w1", WON_DAY, at("10:10"), at("10:40"), 50),
        _row("w2", WON_DAY, at("11:10"), at("11:40"), 50),
    ]
    return rows


@pytest.fixture()
def engine():
    return journals_engine()


@pytest.fixture()
def client(engine):
    return journals_client(engine, record())


NINE_DAYS = LOSING_DAYS[:9]  # one short of the minimum
NINE_READ_DAY = NINE_DAYS[-1]  # a same-day losing day, -900


@pytest.fixture()
def nine_client(engine):
    return journals_client(engine, record(NINE_DAYS))


@pytest.fixture()
def timeless_client(engine):
    return journals_client(engine, record(timed=False))


def plain(html: str) -> str:
    return " ".join(re.sub(r"<[^>]+>", " ", html).split())


def journal_day_html(client, engine, day: str) -> str:
    """The day with its result open: he skips the questions (1152's plain link)."""
    jid = next(j.id for j in _journals(engine) if j.period_start == day == j.period_end)
    page = client.get(f"/journals/{jid}").text
    if "Do you remember this day?" in page:
        client.post(
            f"/journals/{jid}/remember",
            data={"answer": "yes", "csrf_token": CSRF.search(page).group(1)},
        )
    return client.get(f"/journals/{jid}?then=day").text


def journal_day(client, engine, day: str) -> str:
    return plain(journal_day_html(client, engine, day))


USUAL_BLOCK = re.compile(r'<div class="jx-usual">(.*?)</div>', re.S)
USUAL_LINE = re.compile(
    r"This day −₹([\d,]+) Your usual losing day −₹([\d,]+) Across your (\d+) losing days\."
)


def journal_usual(client, engine, day: str) -> tuple[str, ...]:
    """(losing days, usual, this day) from the day page's own usual block."""
    page = journal_day_html(client, engine, day)
    block = USUAL_BLOCK.search(page)
    assert block, plain(page)
    found = USUAL_LINE.fullmatch(plain(block.group(1)))
    assert found, plain(block.group(1))
    this, usual, days = found.groups()
    return days, usual, this


def process_usual(client) -> set[str]:
    page = plain(client.get("/process").text)
    return set(re.findall(r"Your usual losing day: −₹([\d,]+) ?\.", page))


def test_the_record_is_at_the_minimum():
    assert len(LOSING_DAYS) == mx.USUAL_LOSING_DAY_MINIMUM


def test_the_journal_and_your_process_print_one_usual_losing_day(client, engine):
    days, usual, this = journal_usual(client, engine, READ_DAY)
    assert process_usual(client) == {"550"}
    assert (days, usual, this) == ("10", "550", "1,000"), "the same-day median, not the held -600"


def test_the_held_position_stays_on_its_journal_day(client, engine):
    # 15 Oct has only the held position: its day ends 20,000 down, beside the same-day usual.
    assert journal_usual(client, engine, HELD_OPENED) == ("10", "550", "20,000")


def day_control_text(client) -> str:
    """The Day control row of Your process, as he reads it."""
    page = client.get("/process").text
    found = re.search(r'id="day-control">(.*?)</section>', page, re.S)
    assert found, page
    return plain(found.group(1))


def test_nine_losing_days_is_one_short_of_the_minimum():
    assert len(NINE_DAYS) == mx.USUAL_LOSING_DAY_MINIMUM - 1


def test_below_the_minimum_neither_page_prints_a_usual_losing_day(nine_client, engine):
    html = journal_day_html(nine_client, engine, NINE_READ_DAY)
    day = plain(html)
    assert "900" in day, "the day's own result is still printed"
    assert not USUAL_BLOCK.search(html) and "usual losing day" not in day.lower(), day
    assert process_usual(nine_client) == set()
    assert "usual losing day:" not in day_control_text(nine_client)


def test_below_the_minimum_your_process_says_too_few(nine_client):
    assert day_control_text(nine_client) == ("Day control 9 losing days: too few for this line."), (
        "the count and the too-few line, never the median of the nine"
    )


DRAWN = "at worst; finished"  # the drawn path's own line under the day


def test_a_timed_day_draws_its_path(client, engine):
    assert DRAWN in journal_day(client, engine, READ_DAY)


def test_a_day_level_file_has_no_path_to_draw(timeless_client, engine):
    # With no times there is no path, so the day page takes the usual from its own second
    # place, not journal_context's.
    assert DRAWN not in journal_day(timeless_client, engine, READ_DAY)


def test_a_day_level_file_gives_the_same_usual_losing_day(timeless_client, engine):
    days, usual, this = journal_usual(timeless_client, engine, READ_DAY)
    assert (days, usual, this) == ("10", "550", "1,000"), "the same-day median, not the held -600"
    assert process_usual(timeless_client) == {"550"}
    # The days down more than that at some point read the order of trades within a day, which a
    # file with no times does not give: that part says so in place of its count.
    said = day_control_text(timeless_client)
    assert "Not in your file: trade times" in said and "at some point" not in said
