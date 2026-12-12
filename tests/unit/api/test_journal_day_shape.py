"""A Journal day opens with the day's shape: how far up, how much given back, how it finished
[TICKET-1152].

Gate (approved by rikk, 1 Dec 2026):
1. A Journal day draws the day's running result as the day page does:
   ``day_chart.view(mx.day_path(...))``, one component and not a copy, with the peak, the trough
   and the close marked.
2. The day page's own sentence replaces the five paragraphs as the day's opening line. The trade
   count and the gross line stay.
3. On a day that asks questions, the shape and the day's result open only after the questions
   are answered or skipped. A day with no questions shows them straight away.
4. A rendered-page test on a made-up day: the shape is present, the paragraphs are gone, and the
   order follows line 3.
5. The 390 px phone check is rikk's, recorded on the ticket.

The expected sentences are worked by hand from the contract fixture
(tests/fixtures/mirror_contract/main.json), in the order the trades closed:
  2026-09-02: t04 -1,000 at 09:35, t05 -1,500 at 09:50, t06 -2,000 at 10:10, t07 +500 at 11:00,
    t08 -2,000 at 11:10, t09 -2,000 at 12:30. Running: -1,000, -2,500, -4,500, -4,000, -6,000,
    -8,000. Never above zero, so no best; worst and close -8,000 at 12:30.
  2026-09-01: t01 +500 at 10:00, t02 -400 at 10:30, t03 -400 at 11:20. Running: +500, +100, -300.
    Best +500 at 10:00; worst and close -300 at 11:20.
"""

from __future__ import annotations

import html as htmllib
import re
from pathlib import Path

import pytest
from sqlalchemy import select

from services.production.db import models as m
from services.production.db.session import make_session
from services.production.journal import generate as gen
from services.production.mirror import loader
from services.shared.schemas import scope_v1 as s
from tests.helpers.journals import CSRF, _journals, journals_client, journals_engine

SIX_TRADE_DAY = "2026-09-02"
THREE_TRADE_DAY = "2026-09-01"
SAID = {
    SIX_TRADE_DAY: "Down ₹8,000 at 12:30 at worst; finished −₹8,000.",
    THREE_TRADE_DAY: "Up ₹500 at 10:00 at best; down ₹300 at 11:20 at worst; finished −₹300.",
}
# The paragraphs main writes for the six-trade day, sentence by sentence (prose.render).
OLD_PARAGRAPHS = (
    "between 09:00 and 11:00",
    "Net −₹8,000",
    "One closed up, five closed down",
    "Your average size was",
    "were opened when the two trades before them",
)


@pytest.fixture()
def engine():
    return journals_engine()


@pytest.fixture()
def client(engine):
    return journals_client(engine)


def _id_of(engine, day: str) -> int:
    return next(j.id for j in _journals(engine) if j.period_start == day and j.period_end == day)


def _main(html: str) -> str:
    return html.split("<main", 1)[1].split("</main>", 1)[0]


def _readable(html: str) -> str:
    """The page as read: tags out, one space, none before a stop (a closing </span> is not a
    space on the page)."""
    text = htmllib.unescape(" ".join(re.sub(r"<[^>]+>", " ", _main(html)).split()))
    return re.sub(r" ([,.;])", r"\1", text)


def _figure(html: str) -> str | None:
    found = re.search(r'<figure class="daychart-figure">.*?</figure>', html, re.DOTALL)
    return found.group(0) if found else None


def _open(client, journal_id: int) -> str:
    """The day page; a day not worth a look asks "Do you remember this day?" first, and he says yes."""
    page = client.get(f"/journals/{journal_id}").text
    if "Do you remember this day?" in page:
        client.post(
            f"/journals/{journal_id}/remember",
            data={"answer": "yes", "csrf_token": CSRF.search(page).group(1)},
        )
        page = client.get(f"/journals/{journal_id}").text
    return page


def _answer_every_question(client, journal_id: int) -> str:
    """One tap on every question the day asks: the first chip of each, and the day's own
    question, which is one of the three taps (TICKET-915, ruled 7 Dec 2026)."""
    page = _open(client, journal_id)
    token = CSRF.search(page).group(1)
    asked = 0
    for key in re.findall(r'name="key" value="([^"]+)"', page):
        client.post(
            f"/journals/{journal_id}/day-answer",
            data={"key": key, "answer": "yes", "csrf_token": token},
        )
        asked += 1
    for form in re.findall(r'<form class="card journal-trade".*?</form>', page, re.DOTALL):
        trip = re.search(r'name="trip_id" value="([^"]+)"', form).group(1)
        for fieldset in re.findall(
            r'<fieldset class="journal-chips">.*?</fieldset>', form, re.DOTALL
        ):
            name, value = re.search(r'name="([^"]+)" value="([^"]+)"', fieldset).groups()
            client.post(
                f"/journals/{journal_id}/field",
                data={"trip_id": trip, name: value, "csrf_token": token},
            )
            asked += 1
    assert asked, "the day asked something"
    return client.get(f"/journals/{journal_id}").text


# ---------- Gate 1: the day page's component, not a copy ----------


def test_both_pages_draw_the_day_with_one_partial():
    day = Path("services/production/api/templates/scope/day.html").read_text(encoding="utf-8")
    journal = Path("services/production/api/templates/journal.html").read_text(encoding="utf-8")
    assert '{% include "scope/_daychart.html" %}' in day
    assert '{% include "scope/_daychart.html" %}' in journal
    assert "daychart-figure" not in day and "daychart-figure" not in journal, "no copy of it"


def test_the_journal_draws_the_same_figure_as_the_day_page(engine, client):
    shown = _answer_every_question(client, _id_of(engine, SIX_TRADE_DAY))
    journal_figure = _figure(shown)
    day_figure = _figure(client.get(f"/mirror/day/{SIX_TRADE_DAY}").text)
    assert journal_figure is not None and day_figure is not None
    assert journal_figure == day_figure


def test_the_shape_marks_its_worst_and_its_close(engine, client):
    figure = _figure(_answer_every_question(client, _id_of(engine, SIX_TRADE_DAY)))
    assert figure is not None
    assert "data-daypath" in figure
    assert "worst 12:30" in figure
    assert figure.count("daychart__dot") >= 6


def test_a_day_that_was_up_marks_its_best(engine, client):
    figure = _figure(_answer_every_question(client, _id_of(engine, THREE_TRADE_DAY)))
    assert figure is not None
    assert "best 10:00" in figure and "worst 11:20" in figure


# ---------- Gate 2: the sentence replaces the paragraphs ----------


@pytest.mark.parametrize("day", [SIX_TRADE_DAY, THREE_TRADE_DAY])
def test_the_day_pages_own_sentence_is_on_the_journal(engine, client, day):
    page = _readable(_answer_every_question(client, _id_of(engine, day)))
    assert SAID[day] in page, page


def test_the_paragraphs_are_gone_and_the_count_and_gross_line_stay(engine, client):
    page = _readable(_answer_every_question(client, _id_of(engine, SIX_TRADE_DAY)))
    for sentence in OLD_PARAGRAPHS:
        assert sentence not in page, sentence
    assert "Six trades." in page
    assert "Every figure here is gross: your export carries no charges." in page


def test_the_sentence_opens_the_day(engine, client):
    """Once shown, it comes before the trades and their questions."""
    page = _readable(_answer_every_question(client, _id_of(engine, SIX_TRADE_DAY)))
    assert page.index(SAID[SIX_TRADE_DAY]) < page.index("What was the trade?")


def test_a_week_journal_keeps_its_paragraphs(engine, client):
    with make_session(engine) as sess:  # his week Journals, written now from his record
        trader = sess.scalars(select(m.Trader).where(m.Trader.login_id == "fx")).one()
        trips, current = loader.load_for(sess, trader)
        gen.generate(sess, trader=trader, imp=current, trips=trips, preference=s.JournalUnit.WEEK)
        sess.commit()
        week = (
            sess.scalars(select(m.Journal).where(m.Journal.unit == s.JournalUnit.WEEK)).first().id
        )
    html = client.get(f"/journals/{week}").text
    assert "Net " in _readable(html)
    assert _figure(html) is None


# ---------- Gate 3: the result waits for the questions ----------


def test_before_he_answers_the_shape_and_result_wait(engine, client):
    html = _open(client, _id_of(engine, SIX_TRADE_DAY))
    page = _readable(html)
    assert "What was the trade?" in page, "the day asks"
    assert _figure(html) is None
    assert "finished −₹8,000" not in page
    assert "Six trades." in page, "the count is not the result"


def test_he_can_skip_the_questions_and_see_the_day(engine, client):
    journal_id = _id_of(engine, SIX_TRADE_DAY)
    html = _open(client, journal_id)
    skip = re.search(r'<a class="link" href="([^"]+)">Skip the questions and see the day</a>', html)
    assert skip, "a plain link: it works with JavaScript off"
    assert skip.group(1) == f"/journals/{journal_id}?then=day#the-day"
    shown = client.get(skip.group(1).split("#")[0]).text
    assert _figure(shown) is not None
    assert SAID[SIX_TRADE_DAY] in _readable(shown)


def test_answering_some_of_the_questions_is_not_enough(engine, client):
    journal_id = _id_of(engine, SIX_TRADE_DAY)
    page = _open(client, journal_id)
    trip = re.search(r'name="trip_id" value="([^"]+)"', page).group(1)
    client.post(
        f"/journals/{journal_id}/field",
        data={"trip_id": trip, "reason": "setup", "csrf_token": CSRF.search(page).group(1)},
    )
    assert _figure(client.get(f"/journals/{journal_id}").text) is None


def test_once_every_question_is_answered_the_shape_opens(engine, client):
    html = _answer_every_question(client, _id_of(engine, SIX_TRADE_DAY))
    assert _figure(html) is not None
    assert 'id="the-day"' in html
    assert "Skip the questions" not in html


def test_while_he_is_asked_if_he_remembers_the_day_the_shape_waits(engine, client):
    """'Do you remember this day?' is a question too; the result waits for it."""
    for journal in _journals(engine):
        html = client.get(f"/journals/{journal.id}").text
        if "Do you remember this day?" in html:
            assert _figure(html) is None, journal.period_start
            return
    pytest.skip("no day in the fixture asks it first")
