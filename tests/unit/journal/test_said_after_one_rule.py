"""One rule for every answer to a trade's questions: the latest answer anywhere.

A trade sits on its day's Journal and on its week's. Whatever Journal he answers it on, the
answer is his answer about that trade: the stop count, the card and the three said-after counts
all read the latest one he gave, and a trade on two Journals is counted once (founder's ruling,
30 Nov: Q1 a).

"Made money" on Your Journals keeps the wins-and-losses page's meaning: wins over wins plus
losses, level trades in neither. Where a group has level trades its line says so with the
card's own sentence, "N trades finished level and are in neither count." (Q2 a). The 30-trade
minimum is not changed here.

Every trade is the made-up contract fixture (tests/fixtures/mirror_contract/main.json). The
expected lines are worked by hand below.
"""

from __future__ import annotations

import json
import re

import pytest
from sqlalchemy import select

from services.production.db import models as m
from services.production.db.session import make_session
from services.production.journal import fields as fl
from services.production.journal import generate as gen
from services.production.mirror import loader
from services.shared.schemas import scope_v1 as s
from tests.helpers.journals import CSRF, journals_client, journals_engine
from tests.helpers.said_after_block import said_after_block

DAY = "2026-09-01"  # t01 +500, t02 -400, t03 -400
WEEK = "2026-08-31"  # 31 Aug to 6 Sep: t01..t18, 13 of them lost (t02-t06, t08-t10, t12, t14,
#                      t15, t17, t18); t11 and t13 finished level


@pytest.fixture()
def engine():
    return journals_engine()


@pytest.fixture()
def client(engine):
    return journals_client(engine)


def _day(engine) -> m.Journal:
    with make_session(engine) as sess:
        return sess.scalars(select(m.Journal).where(m.Journal.period_start == DAY)).first()


def _week(engine) -> int:
    """His week Journals, written now from his record; the id of the one holding the day."""
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader).where(m.Trader.login_id != "other")).first()
        trips, current = loader.load_for(sess, trader)
        gen.generate(sess, trader=trader, imp=current, trips=trips, preference=s.JournalUnit.WEEK)
        sess.commit()
        return (
            sess.scalars(
                select(m.Journal).where(
                    m.Journal.unit == s.JournalUnit.WEEK, m.Journal.period_start == WEEK
                )
            )
            .one()
            .id
        )


def _cards(client, journal_id: int) -> str:
    """The page with its trade cards; a day not worth a look asks "Do you remember this day?"
    first (906), and he says yes."""
    page = client.get(f"/journals/{journal_id}").text
    if "Do you remember this day?" in page:
        token = CSRF.search(page).group(1)
        client.post(f"/journals/{journal_id}/remember", data={"answer": "yes", "csrf_token": token})
        page = client.get(f"/journals/{journal_id}").text
    return page


def _card(page: str, trip_id: str) -> str:
    """The one trade card on the page that is about this trade."""
    found = [
        form
        for form in page.split('<form class="card journal-trade"')[1:]
        if f'name="trip_id" value="{trip_id}"' in form
    ]
    assert len(found) == 1, (trip_id, len(found))
    return found[0].split("</form>")[0]


def _post(client, journal_id: int, token: str, trip_id: str, **answer):
    return client.post(
        f"/journals/{journal_id}/field",
        data={"csrf_token": token, "trip_id": trip_id, **answer},
        follow_redirects=False,
    )


def _text(html: str) -> str:
    """The page as read: tags out, whitespace as one space, none before a comma or stop."""
    text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html))
    return re.sub(r" ([,.])", r"\1", text)


def _block(text: str, field: str) -> str:
    """One question's lines on Your Journals, up to the next question."""
    start = text.index(fl.QUESTIONS[field])
    later = [
        text.index(q, start + 1)
        for f, q in fl.QUESTIONS.items()
        if f != field and q in text[start + 1 :]
    ]
    return text[start : min(later)] if later else text[start:]


# ---------- Q1: one rule, the latest answer anywhere ----------


def test_a_stop_given_on_the_day_counts_on_its_week(engine, client):
    day = _day(engine)
    # A typed stop from before TICKET-1151: the route no longer takes one, so it is his history.
    with make_session(engine) as sess:
        journal = sess.get(m.Journal, day.id)
        for tid in ("t02", "t03"):
            fl.record(sess, journal=journal, field="planned_sl", value="95", trip_id=tid)
        sess.commit()

    week = _week(engine)
    with make_session(engine) as sess:
        facts = json.loads(sess.get(m.Journal, week).sections)
    # 13 losses in the week, a stop on t02 and t03: 11 without one.
    assert facts["planned_sl"]["losing_trades_without_one"] == 11


def test_the_card_shows_the_answer_given_on_another_journal(engine, client):
    day = _day(engine)
    week = _week(engine)
    token = CSRF.search(_cards(client, day.id)).group(1)
    assert _post(client, week, token, "t02", exit_how="closed").status_code == 303
    with make_session(engine) as sess:  # typed before TICKET-1151, on the week
        fl.record(
            sess, journal=sess.get(m.Journal, week), field="planned_sl", value="95", trip_id="t02"
        )
        sess.commit()

    raw = _card(_cards(client, day.id), "t02")
    card = _text(raw)
    # "How did it end?" is asked on the card (first since TICKET-1389): his answer shows pressed.
    assert 'name="exit_how" value="closed" aria-pressed="true"' in raw, card
    assert "Written before Where was your stop? 95" in card, card


def test_a_trade_on_two_journals_is_counted_once(engine, client):
    day = _day(engine)
    week = _week(engine)
    token = CSRF.search(_cards(client, day.id)).group(1)
    assert _post(client, day.id, token, "t02", exit_how="closed").status_code == 303
    assert _post(client, week, token, "t02", exit_how="stop").status_code == 303

    with make_session(engine) as sess:
        rows = sess.scalars(
            select(m.JournalFieldEntry)
            .where(m.JournalFieldEntry.field == "exit_how")
            .order_by(m.JournalFieldEntry.id)
        ).all()
        # One answer, changed: the week's row follows the day's.
        assert [r.value for r in rows] == ["closed", "stop"]
        assert rows[1].previous_entry_id == rows[0].id

    ended = _block(_text(said_after_block(engine)), "exit_how")
    assert ended.startswith("How did it end? Answered for 1 of 40 trades, said after the trade."), (
        ended
    )
    assert "At my stop: 1 trade, 1 of them loss, made money too few to say" in ended, ended
    assert "I closed it:" not in ended, ended


# ---------- Q2: a level trade is in neither count, and the line says so ----------

# Worked by hand from main.json:
#   "No"  on t01 t02 t03 t14..t40 and t13 = 31 trades. Made money: t01 t16 t27 t31 t35 = 5;
#         lost 25; t13 level. 5 / (5 + 25) = 16.7 of 100, said as "17 of 100" (over 31 it
#         would be 16.1, "16 of 100"). One level trade.
#   "Yes" on t04..t10 and t11 = 8 trades. Made money: t07; lost 6; t11 level. Under 30.
#   "I closed it" on t11 and t13 = 2 trades, both level.
NOT_PLANNED = ["t01", "t02", "t03", *(f"t{i:02d}" for i in range(14, 41)), "t13"]
PLANNED = [*(f"t{i:02d}" for i in range(4, 11)), "t11"]


def test_a_level_trade_is_in_neither_count_and_the_line_says_so(engine, client):
    assert len(NOT_PLANNED) == 31 and len(PLANNED) == 8
    day = _day(engine)
    token = CSRF.search(_cards(client, day.id)).group(1)
    for tid in NOT_PLANNED:
        assert _post(client, day.id, token, tid, planned="no").status_code == 303
    for tid in PLANNED:
        assert _post(client, day.id, token, tid, planned="yes").status_code == 303
    for tid in ("t11", "t13"):
        assert _post(client, day.id, token, tid, exit_how="closed").status_code == 303

    text = _text(said_after_block(engine))
    planned = _block(text, "planned")
    assert (
        "No: 31 trades, 25 of them losses, made money 17 of 100, said after the trade. "
        "1 trade finished level and is in neither count."
    ) in planned, planned
    assert (
        "Yes: 8 trades, 6 of them losses, made money too few to say, said after the trade. "
        "1 trade finished level and is in neither count."
    ) in planned, planned
    ended = _block(text, "exit_how")
    assert (
        "I closed it: 2 trades, 0 of them losses, made money too few to say, said after the "
        "trade. 2 trades finished level and are in neither count."
    ) in ended, ended
