"""A win rate is shown only when wins + losses reach 30; a level trade counts towards nothing.

Your wins and losses and Your Journals say "made money N of 100" over wins + losses, level trades
in neither count. The minimum of 30 is counted over that same population, so a page never prints
a rate worked out over fewer than 30 trades. Both pages, the same two made-up records, worked by
hand here before any run:

Record A: 30 trades, exactly 1 of them level.
  5 winners, 24 losers, 1 level. Wins + losses = 5 + 24 = 29, under 30: "too few", no rate.
  (Counting the level trade as well gives 30, which is the old, wrong minimum.)

Record B: 31 trades, exactly 1 of them level.
  5 winners, 25 losers, 1 level. Wins + losses = 5 + 25 = 30, at the minimum: the rate is shown.
  5 / 30 = 16.67 -> 16.7 -> "17 of 100". (Over all 31 trades it would be 16.1, "16 of 100".)

Both pages say the level trade in the same sentence, "1 trade finished level and is in neither
count." (Your Journals and, since the level line's singular, Your wins and losses).

Your Journals: the made-up contract fixture (tests/fixtures/mirror_contract/main.json), group "No"
to "Did you plan it?": t01 t02 t03 t14..t40 and t13 is 31 trades (Record B: winners t01 t16 t27 t31
t35 = 5, losers 25, t13 level). Without t02, a loser, it is 30 trades (Record A: 5, 24, 1).
Your wins and losses: made-up trades, one a day, 5 winners of 100, the losers of 50, the level 0.
"""

from __future__ import annotations

import re

import pytest
from sqlalchemy import select

from services.production.db import models as m
from services.production.db.session import make_session
from services.production.mirror import metrics as mx
from tests.helpers.journals import CSRF, journals_client, journals_engine
from tests.helpers.math_of_trading import make
from tests.helpers.said_after_block import said_after_block
from tests.helpers.scope_chapters import chapter_page, readable
from tests.helpers.scope_facts import fact_page

DAY = "2026-09-01"
NO_B = ["t01", "t02", "t03", *(f"t{i:02d}" for i in range(14, 41)), "t13"]
NO_A = [t for t in NO_B if t != "t02"]

RECORD_A = [100] * 5 + [-50] * 24 + [0]  # 30 trades, 29 decided
RECORD_B = [100] * 5 + [-50] * 25 + [0]  # 31 trades, 30 decided

LEVEL_ON_JOURNALS = "1 trade finished level and is in neither count."
LEVEL_ON_WINS = "1 trade finished level and is in neither count."


# ---------- Your wins and losses ----------

NOT_ENOUGH = "not enough trades to say"


def _wins_page(nets) -> str:
    return fact_page("math", make(nets))


def _book_row(page: str) -> str:
    """The summary table's row for the one book, as HTML."""
    found = re.search(r"<tr[^>]*>\s*<td[^>]*>WIDGET options</td>.*?</tr>", page, re.DOTALL)
    assert found
    return found[0]


def test_wins_page_record_a_is_too_few():
    assert (len(RECORD_A), RECORD_A.count(0)) == (30, 1)
    page = _wins_page(RECORD_A)
    row = _book_row(page)
    assert NOT_ENOUGH in row, row
    assert 'data-state="INSUFFICIENT_SAMPLE"' in row, row
    assert "of 100" not in row, row
    assert LEVEL_ON_WINS in readable(page)


def test_wins_page_record_b_shows_the_rate():
    assert (len(RECORD_B), RECORD_B.count(0)) == (31, 1)
    page = _wins_page(RECORD_B)
    row = _book_row(page)
    assert NOT_ENOUGH not in row, row
    assert 'data-state="COUNTED_FACT"' in row, row
    assert "17 of 100" in readable(row), row
    text = readable(page)
    assert "trades made money: 5 winners against 25 losers." in text, text
    assert LEVEL_ON_WINS in text


# ---------- Your Journals ----------


@pytest.fixture()
def engine():
    return journals_engine()


@pytest.fixture()
def client(engine):
    return journals_client(engine)


def _day_id(engine) -> int:
    with make_session(engine) as sess:
        return sess.scalars(select(m.Journal).where(m.Journal.period_start == DAY)).first().id


def _text(html: str) -> str:
    text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html))
    return re.sub(r" ([,.])", r"\1", text)


def _planned_block(engine, client, trade_ids) -> str:
    journal_id = _day_id(engine)
    page = client.get(f"/journals/{journal_id}").text
    if "Do you remember this day?" in page:
        token = CSRF.search(page).group(1)
        client.post(f"/journals/{journal_id}/remember", data={"answer": "yes", "csrf_token": token})
        page = client.get(f"/journals/{journal_id}").text
    token = CSRF.search(page).group(1)
    for tid in trade_ids:
        done = client.post(
            f"/journals/{journal_id}/field",
            data={"csrf_token": token, "trip_id": tid, "planned": "no"},
            follow_redirects=False,
        )
        assert done.status_code == 303
    text = _text(said_after_block(engine))
    start = text.index("No: ")
    return text[start : text.index("said after the trade.", start) + 120]


def test_journals_record_a_is_too_few(engine, client):
    assert len(NO_A) == 30
    block = _planned_block(engine, client, NO_A)
    assert (
        "No: 30 trades, 24 of them losses, made money too few to say, said after the trade. "
        + LEVEL_ON_JOURNALS
    ) in block, block


def test_journals_record_b_shows_the_rate(engine, client):
    assert len(NO_B) == 31
    block = _planned_block(engine, client, NO_B)
    assert (
        "No: 31 trades, 25 of them losses, made money 17 of 100, said after the trade. "
        + LEVEL_ON_JOURNALS
    ) in block, block


# ---------- The "needs N" line and the chapter answer ----------

# The same two records as above, on the wins pages' chapter answer. Worked by hand:
#   Record A: 5 winners of 100, 24 losers of 50, 1 level = 30 same-day trades, 29 decided: under
#     30, so no answer. "needs N" says nothing (None); the home page's row for the chapter says
#     "Not enough trades yet."; the chapter page's wedge carries no "break-even" words.
#   Record B: 5 winners of 100, 25 losers of 50, 1 level = 31 trades, 30 decided: an answer.
#     Break-even = 50 / (100 + 50) = 33.3, said "33"; the rate 5 / 30 = 16.7, said "17".
#     "needs N" = "33"; the home page's row says "17 of 100 same-day trades made money.
#     Break-even at your average winner and loser: 33 of 100."; the wedge says "break-even".


def _hub_row(nets) -> str:
    from services.production.api import scope_facts as SF
    from tests.helpers.scope_chapters import IMP
    from tests.unit.api.templating import template_env

    trips = make(nets)
    ctx = SF.record_context(trips)
    html = (
        template_env()
        .get_template("scope/home.html")
        .render(
            title="Scope",
            imp=IMP,
            trade_count=len(trips),
            trading_day_count=len(ctx["days"].counts),
            **SF.home_context(ctx, IMP, frozenset(), number=None),
        )
    )
    blocks = re.findall(r'<li class="home__chapter.*?</li>', html, flags=re.DOTALL)
    return next(readable(b) for b in blocks if "Your patterns" in b)


def _needs(nets):
    from services.production.api import scope_facts as SF

    return SF.wins_needed(SF.record_context(make(nets)))


def test_record_a_has_no_needs_line_and_no_chapter_answer():
    assert _needs(RECORD_A) is None
    row = _hub_row(RECORD_A)
    assert "Not enough trades yet." in row, row
    assert "Break-even" not in row, row
    assert "break-even" not in readable(chapter_page(2, make(RECORD_A)))


def test_record_b_has_its_needs_line_and_chapter_answer():
    assert _needs(RECORD_B) == "33"
    row = _hub_row(RECORD_B)
    assert (
        "17 of 100 same-day trades made money. Break-even at your average winner and loser: "
        "33 of 100."
    ) in row, row
    assert "break-even" in readable(chapter_page(2, make(RECORD_B)))


# ---------- Your numbers, When you trade and the clock hour ----------

# Worked by hand, the same two records in one group each (5 winners, 24 or 25 losers, 1 level):
#   Record A: 30 trades, 29 decided: no rate. Counting the level trade, 5 / 29 = 17.2 was shown.
#   Record B: 31 trades, 30 decided: 5 / 30 = 16.7, "17 of 100".
#   Your numbers: the one book's row rate is None (A) and Decimal("16.7") (B).
#   When you trade: all on Mondays at 10:xx, one cell; its row says "too few" (A), "17 of 100" (B).
#   The clock: all opened at 09:15, one hour; no rate in its row (A), "17 of 100" (B).


def _numbers_trip(i: int, net: int) -> mx.Trip:
    from datetime import datetime, timedelta
    from decimal import Decimal as D
    from zoneinfo import ZoneInfo

    from services.shared.schemas import scope_v1 as s

    day = datetime(2026, 2, 2, 10, i % 50, tzinfo=ZoneInfo("Asia/Kolkata")) + timedelta(days=7 * i)
    leave = day + timedelta(minutes=15)
    line = mx.TradeLine(
        "NIFTY",
        "OPT",
        "Buy",
        1,
        None,
        None,
        D(net),
        strike=D(24000),
        option_type="CE",
        entry_ts=day,
    )
    return mx.Trip(
        trip_id=f"n{i:02d}",
        symbol="NIFTY",
        trading_day=day.date().isoformat(),
        entry_ts=day,
        exit_ts=leave,
        holding_seconds=900,
        net=D(net),
        lots=1,
        risk_unit_source=s.RiskUnitSourceV1.PREMIUM_PAID,
        is_option=True,
        lines=(line,),
    )


def _numbers_record(nets) -> list:
    return [_numbers_trip(i, n) for i, n in enumerate(nets)]


def test_your_numbers_row_rate_needs_30_decided():
    from decimal import Decimal as D

    from services.production.api import numbers as N

    a = N.build(_numbers_record(RECORD_A), {}, gross=True)["books"][0]
    b = N.build(_numbers_record(RECORD_B), {}, gross=True)["books"][0]
    assert (a["trades"], a["rate"]) == (30, None)
    assert (b["trades"], b["rate"]) == (31, D("16.7"))


def test_when_you_trade_cell_rate_needs_30_decided():
    from services.production.api import numbers as N

    a = str(N.when(_numbers_record(RECORD_A), {}, days="all")["table"])
    b = str(N.when(_numbers_record(RECORD_B), {}, days="all")["table"])
    assert "too few" in a and "of 100" not in a, a
    assert "17 of 100" in b and "too few" not in b, b


def test_the_clock_hour_rate_needs_30_decided():
    a = readable(fact_page("clock", make(RECORD_A)))
    b = readable(fact_page("clock", make(RECORD_B)))
    assert "17 of 100" not in a, a
    assert "17 of 100" in b, b
