"""TICKET-915 gate 5 and gate 1's tap budget, as amended on 7 Dec 2026 (Pawan's ruling 17932,
Q1 a and Q2 a; the amendment 17940).

- The day's result - its shape and its sentence - waits until the day's question is answered,
  or he skips with "Skip the questions and see the day" (?then=day), which stores nothing.
  Main's rule still holds beside it: the cards' taps must be answered too.
- Each trade's rupees on its card (1149) and the second-loss line (1150) show from the start.
- The day asks one question at most, inside the day's three taps: the pay question when the
  page asks it, then the day question, then the cards - which always keep at least one tap.
- Beside the second-loss line the day asks no question, and the cards keep the three taps
  (17949, 17956).
- His answers are never counted or split by result, anywhere (17192's condition).
Day 2026-09-07 holds eight trades, all losses; its second loss in a row closed at 09:35.
Day 2026-09-01 (+500 -400 -400) is the fixture's one day without that line, so the day that
asks a question."""

from __future__ import annotations

import html
import re
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import inspect, select, text

from services.production.db import models as m
from services.production.db.session import make_session
from services.production.journal import remember, wtp
from tests.helpers.journals import CSRF, _journals, journals_client, journals_engine

DAY = "2026-09-07"
ASKS = "2026-09-01"
RUPEE = "₹"
KEY = re.compile(r'name="key" value="([^"]+)"')
CHIPS = re.compile(r'<fieldset class="journal-chips">')
SHAPE = re.compile(r'<figure class="daychart-figure">')
SECOND_LOSS = "Your second loss in a row closed at 09:35."


@pytest.fixture()
def engine():
    return journals_engine()


@pytest.fixture()
def client(engine):
    return journals_client(engine)


def _day(engine, day: str = DAY) -> int:
    """The day's Journal, past TICKET-906's "Do you remember this day?" step."""
    with make_session(engine) as sess:
        journal = sess.scalars(
            select(m.Journal)
            .where(m.Journal.period_start == day, m.Journal.period_end == day)
            .order_by(m.Journal.version_no.desc())
        ).first()
        trader = sess.get(m.Trader, journal.trader_id)
        remember.record(
            sess,
            trader=trader,
            journal=journal,
            answer=remember.YES,
            on=datetime.now(ZoneInfo("Asia/Kolkata")).date(),
        )
        sess.commit()
        return journal.id


def _rows(engine) -> list:
    if not inspect(engine).has_table("journal_day_answer"):
        return []
    with engine.connect() as conn:
        return list(conn.execute(text("select * from journal_day_answer")))


def _read(client, jid: int, query: str = ""):
    """The page raw, and as read - without the price question, whose rupee figure is its own."""
    raw = client.get(f"/journals/{jid}{query}").text
    return raw, html.unescape(
        re.sub(r'<form[^>]*id="one-question".*?</form>', "", raw, flags=re.DOTALL)
    )


def _answer(client, raw: str, jid: int, key: str, answer: str):
    return client.post(
        f"/journals/{jid}/day-answer",
        data={"key": key, "answer": answer, "csrf_token": CSRF.search(raw).group(1)},
        follow_redirects=False,
    )


def _answer_the_cards(client, jid: int) -> int:
    """One tap on every question the trade cards ask: the first chip of each."""
    raw = client.get(f"/journals/{jid}").text
    token = CSRF.search(raw).group(1)
    tapped = 0
    for form in re.findall(r'<form class="card journal-trade".*?</form>', raw, re.DOTALL):
        trip = re.search(r'name="trip_id" value="([^"]+)"', form).group(1)
        for fieldset in re.findall(
            r'<fieldset class="journal-chips">.*?</fieldset>', form, re.DOTALL
        ):
            name, value = re.search(r'name="([^"]+)" value="([^"]+)"', fieldset).groups()
            client.post(
                f"/journals/{jid}/field", data={"trip_id": trip, name: value, "csrf_token": token}
            )
            tapped += 1
    return tapped


def _taps(raw: str) -> int:
    """Every tap the page asks for: the day question, the cards' questions, the pay question."""
    return len(KEY.findall(raw)) + len(CHIPS.findall(raw)) + ('id="one-question"' in raw)


def test_before_the_day_question_is_answered_the_day_waits_and_the_cards_do_not(engine, client):
    jid = _day(engine, ASKS)
    raw, page = _read(client, jid)
    assert len(KEY.findall(raw)) == 1, "the day asks its one question"
    assert not SHAPE.search(raw) and 'id="the-day"' not in raw, "the day's shape waits"
    assert RUPEE in page, "each card's result shows from the start (1149)"
    assert f'href="/journals/{jid}?then=day#the-day"' in raw
    assert "Skip the questions and see the day" in page


def test_before_the_cards_are_answered_the_second_loss_line_shows_and_the_day_waits(engine, client):
    jid = _day(engine)
    raw, page = _read(client, jid)
    assert CHIPS.search(raw), "control: the cards ask"
    assert not SHAPE.search(raw) and 'id="the-day"' not in raw, "the day's shape waits"
    assert RUPEE in page, "each card's result shows from the start (1149)"
    assert SECOND_LOSS in page, "the second-loss line shows from the start (1150)"


def test_skip_shows_the_day_for_that_visit_only_and_stores_nothing(engine, client):
    jid = _day(engine, ASKS)
    raw, _ = _read(client, jid, "?then=day")
    assert SHAPE.search(raw), "skipped: the day's shape is drawn"
    assert KEY.search(raw), "the question is still there after a skip"
    assert _rows(engine) == []
    with make_session(engine) as sess:
        assert sess.scalars(select(m.ReportFeedback.id)).all() == []
    again, _ = _read(client, jid)
    assert not SHAPE.search(again), "the skip was for that visit only"


def test_the_cards_alone_do_not_open_the_day_while_its_question_waits(engine, client):
    jid = _day(engine, ASKS)
    assert _answer_the_cards(client, jid), "control: the cards asked something"
    raw, _ = _read(client, jid)
    assert KEY.search(raw) and not SHAPE.search(raw)


@pytest.mark.parametrize("answer", ["yes", "no", "wrong"])
def test_once_the_day_question_and_the_cards_are_answered_the_day_opens_and_stays(
    engine, client, answer
):
    jid = _day(engine, ASKS)
    raw, _ = _read(client, jid)
    keys = KEY.findall(raw)
    assert keys, "no day question on the page"
    assert _answer(client, raw, jid, keys[0], answer).status_code == 303
    assert not SHAPE.search(_read(client, jid)[0]), "the cards' taps still wait (1152)"
    assert _answer_the_cards(client, jid)
    now, _ = _read(client, jid)
    assert SHAPE.search(now) and 'id="the-day"' in now
    assert "Skip the questions" not in now
    later, _ = _read(client, jid)
    assert SHAPE.search(later)


def test_beside_the_second_loss_line_the_run_question_gives_way(engine, client):
    """17949: when the day shows the second-loss line (1150), the losing-run question is not
    asked - the line already names that run. On 2026-09-02 (-1000 -1500 -2000 +500 -2000
    -2000) the line reads "closed at 09:50", and three losses in a row would be the question."""
    jid = _day(engine, "2026-09-02")
    raw, page = _read(client, jid)
    assert "Your second loss in a row closed at 09:50." in page, "control: the line shows"
    assert "losing trades in a row" not in page
    assert "loss_run" not in KEY.findall(raw)
    assert _answer(client, raw, jid, "loss_run", "yes").status_code == 400
    assert _rows(engine) == []


def test_beside_the_second_loss_line_no_day_question_is_asked_and_the_cards_keep_three(
    engine, client
):
    """17956 (rikk, 7 Dec 2026, "915 stop: b"): on a day that shows the second-loss line, no day
    question is asked at all - not the run question, and no other candidate in its place - and
    the cards keep all three taps. On 2026-09-02 "After the day's biggest loss you traded 3 more
    times." would otherwise qualify; with it gone the third card tap reaches the reason question
    ("How did it end?" is asked first across the trades, TICKET-1389)."""
    jid = _day(engine, "2026-09-02")
    raw, page = _read(client, jid)
    assert "Your second loss in a row closed at 09:50." in page, "control: the line shows"
    assert KEY.findall(raw) == []
    assert "After the day's biggest loss" not in page
    assert len(CHIPS.findall(raw)) == 3
    assert "What was the trade?" in page
    assert _answer(client, raw, jid, "after_biggest_loss", "yes").status_code == 400
    assert _rows(engine) == []


@pytest.mark.parametrize("pay", [False, True])
def test_no_day_asks_more_than_three_taps_in_all(engine, client, monkeypatch, pay):
    """Gate 1: the pay question, the day question and the cards' questions share three."""
    monkeypatch.setattr(wtp, "should_ask", lambda *a, **k: pay)
    counted = {}
    for journal in _journals(engine):
        if journal.period_start != journal.period_end:
            continue
        _day(engine, journal.period_start)
        raw = client.get(f"/journals/{journal.id}").text
        assert len(KEY.findall(raw)) <= 1, journal.period_start
        counted[journal.period_start] = _taps(raw)
    assert counted and max(counted.values()) == 3, f"control: some day uses all three {counted}"
    assert {d: n for d, n in counted.items() if n > 3} == {}


def test_with_the_pay_question_on_the_cards_still_keep_a_tap(engine, client, monkeypatch):
    jid = _day(engine, ASKS)
    monkeypatch.setattr(wtp, "should_ask", lambda *a, **k: True)
    # About the cap, not the day: the worst-day-to-date skip (TICKET-1185) is set aside here.
    monkeypatch.setattr(wtp, "shows_worst_day_to_date", lambda *a, **k: False)
    raw = client.get(f"/journals/{jid}").text
    assert 'id="one-question"' in raw, "control: the pay question is on this page"
    assert len(KEY.findall(raw)) == 1
    assert len(CHIPS.findall(raw)) >= 1
    assert _taps(raw) == 3


ALLOWED = {
    "services/production/db/models.py",
    "services/production/journal/day_answers.py",
    "services/production/api/routes_journal.py",
    "services/production/accounts/deletion.py",
}


def test_nothing_else_reads_his_day_answers():
    """17192's condition: no count or split of these answers by result, admin included."""
    seen = set()
    for path in Path("services/production").rglob("*"):
        if path.suffix in {".py", ".html"} and re.search(
            r"JournalDayAnswer|journal_day_answer", path.read_text(encoding="utf-8")
        ):
            seen.add(path.as_posix())
    assert seen, "control: the guard found nothing to guard"
    assert seen <= ALLOWED, sorted(seen - ALLOWED)


def test_the_answers_module_knows_nothing_of_results():
    src = Path("services/production/journal/day_answers.py")
    assert src.exists()
    body = src.read_text(encoding="utf-8")
    for name in ("Trip", "net", "gross", "mirror", "metrics"):
        assert not re.search(rf"\b{name}\b", body), name
