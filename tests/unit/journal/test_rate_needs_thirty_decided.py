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

Both pages say the level trade in the card's existing sentence, "1 trade finished level and is in
neither count." (Your Journals, singular) / "1 trades finished level and are in neither count."
(Your wins and losses, the card's own template, whose wording is not changed here).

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
from tests.helpers.journals import CSRF, journals_client, journals_engine
from tests.helpers.math_of_trading import make
from tests.helpers.scope_chapters import readable
from tests.helpers.scope_facts import fact_page

DAY = "2026-09-01"
NO_B = ["t01", "t02", "t03", *(f"t{i:02d}" for i in range(14, 41)), "t13"]
NO_A = [t for t in NO_B if t != "t02"]

RECORD_A = [100] * 5 + [-50] * 24 + [0]  # 30 trades, 29 decided
RECORD_B = [100] * 5 + [-50] * 25 + [0]  # 31 trades, 30 decided

LEVEL_ON_JOURNALS = "1 trade finished level and is in neither count."
LEVEL_ON_WINS = "1 trades finished level and are in neither count."


# ---------- Your wins and losses ----------

NOT_ENOUGH = "not enough trades to say"


def _wins_page(nets) -> str:
    return fact_page("math", make(nets))


def _book_row(page: str) -> str:
    """The summary table's row for the one book, as HTML."""
    found = re.search(r'<tr[^>]*>\s*<td[^>]*>WIDGET options</td>.*?</tr>', page, re.DOTALL)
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
        done = client.post(f"/journals/{journal_id}/field",
                           data={"csrf_token": token, "trip_id": tid, "planned": "no"},
                           follow_redirects=False)
        assert done.status_code == 303
    text = _text(client.get("/journals").text)
    start = text.index("No: ")
    return text[start:text.index("said after the trade.", start) + 120]


def test_journals_record_a_is_too_few(engine, client):
    assert len(NO_A) == 30
    block = _planned_block(engine, client, NO_A)
    assert ("No: 30 trades, 24 of them losses, made money too few to say, said after the trade. "
            + LEVEL_ON_JOURNALS) in block, block


def test_journals_record_b_shows_the_rate(engine, client):
    assert len(NO_B) == 31
    block = _planned_block(engine, client, NO_B)
    assert ("No: 31 trades, 25 of them losses, made money 17 of 100, said after the trade. "
            + LEVEL_ON_JOURNALS) in block, block
