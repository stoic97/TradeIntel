"""TICKET-915 gate 5 and gate 1's tap budget, as amended on 7 Dec 2026 (Pawan's ruling 17932,
Q1 a and Q2 a; the amendment 17940).

- The day's result - its shape and its sentence - waits until the day's question is answered,
  or he skips with "Skip the questions and see the day" (?then=day), which stores nothing.
  Main's rule still holds beside it: the cards' taps must be answered too.
- Each trade's rupees on its card (1149) and the second-loss line (1150) showed from the start;
  TICKET-1390 (gate 1) hides them with the day's result until the taps are answered or skipped,
  and asks the taps one at a time.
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


STEP = re.compile(r'<section class="card jx-step"[^>]*>(.*?)</section>', re.DOTALL)


def _of(raw: str) -> int:
    """TICKET-1390: the day asks one question at a time; "{i} of {n}" counts every tap it asks
    (the pay question, the day question and the cards'). 0 when it asks none."""
    found = re.search(r"Before you see how it ended.*?of\s*<span[^>]*>(\d+)<", raw, re.DOTALL)
    return int(found.group(1)) if found else 0


def _step(raw: str) -> tuple[str, dict, str] | None:
    """The one question on the page: its form's action, what its first chip posts, its words."""
    found = STEP.search(raw)
    if not found:
        return None
    form = re.search(r'<form[^>]*action="([^"]+)"[^>]*>(.*?)</form>', found.group(1), re.DOTALL)
    data = dict(re.findall(r'type="hidden" name="([^"]+)" value="([^"]*)"', form.group(2)))
    name, value = re.search(r'<button[^>]*name="([^"]+)" value="([^"]+)"', form.group(2)).groups()
    data[name] = value
    words = re.search(r'id="jx-step-q">(.*?)</h2>', found.group(1), re.DOTALL).group(1)
    return form.group(1), data, html.unescape(words)


def _answer_the_cards(client, jid: int) -> int:
    """One tap on each card question the day asks, in turn: the first chip of each. Stops at a
    question that is not a card's (the day's own, or the pay question)."""
    tapped = 0
    for _ in range(4):
        step = _step(client.get(f"/journals/{jid}").text)
        if step is None or not step[0].endswith("/field"):
            return tapped
        client.post(step[0], data=step[1])
        tapped += 1
    return tapped


def _walk(client, jid: int) -> list[tuple[str, str]]:
    """Answer every question with its first chip until the day opens: (action, words)."""
    seen = []
    for _ in range(5):
        step = _step(client.get(f"/journals/{jid}").text)
        if step is None:
            return seen
        seen.append((step[0], step[2]))
        client.post(step[0], data=step[1])
    raise AssertionError("the day never opened")


def test_before_the_day_question_is_answered_the_day_waits_and_the_cards_do_not(engine, client):
    """TICKET-1390 gate 1: the result, shape and trades - each trade's rupees (1149) included -
    stay hidden until every question is answered or skipped."""
    jid = _day(engine, ASKS)
    raw, page = _read(client, jid)
    assert len(KEY.findall(raw)) == 1, "the day asks its one question"
    assert not SHAPE.search(raw) and 'id="the-day"' not in raw, "the day's shape waits"
    assert RUPEE not in page, "no trade's result shows before the taps (1390)"
    assert f'href="/journals/{jid}?then=day#the-day"' in raw
    assert "Skip and see the day" in page


def test_before_the_cards_are_answered_the_second_loss_line_shows_and_the_day_waits(engine, client):
    """TICKET-1390 gate 1: the turn after the second loss (1150) waits with the day's result."""
    jid = _day(engine)
    raw, page = _read(client, jid)
    assert _step(raw)[0].endswith("/field"), "control: the cards ask"
    assert not SHAPE.search(raw) and 'id="the-day"' not in raw, "the day's shape waits"
    assert RUPEE not in page, "no trade's result shows before the taps (1390)"
    assert "second loss in a row" not in page, "the turn waits with the result (1390)"
    opened, _ = _read(client, jid, "?then=day")
    assert SECOND_LOSS.rstrip(".") in html.unescape(re.sub(r"<[^>]+>", "", opened))


def test_skip_shows_the_day_for_that_visit_only_and_stores_nothing(engine, client):
    jid = _day(engine, ASKS)
    raw, _ = _read(client, jid, "?then=day")
    assert SHAPE.search(raw), "skipped: the day's shape is drawn"
    assert _rows(engine) == []
    with make_session(engine) as sess:
        assert sess.scalars(select(m.ReportFeedback.id)).all() == []
    again, _ = _read(client, jid)
    assert not SHAPE.search(again), "the skip was for that visit only"
    assert KEY.search(again), "the question is still there after a skip"


def test_the_cards_alone_do_not_open_the_day_while_its_question_waits(engine, client):
    """TICKET-1390: one question at a time, the day's own before the cards'; its answer alone
    does not open the day while the cards' taps wait (1152), and the cards answered through
    their route do not open it while the day's question waits."""
    jid = _day(engine, ASKS)
    raw, _ = _read(client, jid)
    assert _answer(client, raw, jid, KEY.findall(raw)[0], "yes").status_code == 303
    assert _answer_the_cards(client, jid), "control: the cards asked something"
    assert SHAPE.search(_read(client, jid)[0]), "control: all answered, the day opens"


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
    assert "Skip and see the day" not in now
    later, _ = _read(client, jid)
    assert SHAPE.search(later)


def test_beside_the_second_loss_line_the_run_question_gives_way(engine, client):
    """17949: when the day shows the second-loss line (1150), the losing-run question is not
    asked - the line already names that run. On 2026-09-02 (-1000 -1500 -2000 +500 -2000
    -2000) the line reads "closed at 09:50", and three losses in a row would be the question."""
    jid = _day(engine, "2026-09-02")
    opened, _ = _read(client, jid, "?then=day")
    words = html.unescape(re.sub(r"<[^>]+>", "", opened))
    assert "Your second loss in a row closed at 09:50" in words, "control: the line shows"
    raw, _ = _read(client, jid)
    assert "loss_run" not in KEY.findall(raw)
    assert _answer(client, raw, jid, "loss_run", "yes").status_code == 400
    asked = " ".join(q for _, q in _walk(client, jid))
    assert "losing trades in a row" not in asked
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
    raw, _ = _read(client, jid)
    assert _of(raw) == 3
    assert _answer(client, raw, jid, "after_biggest_loss", "yes").status_code == 400
    walked = _walk(client, jid)
    assert [a.rsplit("/", 1)[1] for a, _ in walked] == ["field"] * 3
    assert "What was the trade?" in [q for _, q in walked]
    assert "After the day's biggest loss" not in " ".join(q for _, q in walked)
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
        counted[journal.period_start] = _of(raw)
    assert counted and max(counted.values()) == 3, f"control: some day uses all three {counted}"
    assert {d: n for d, n in counted.items() if n > 3} == {}


def test_with_the_pay_question_on_the_cards_still_keep_a_tap(engine, client, monkeypatch):
    jid = _day(engine, ASKS)
    monkeypatch.setattr(wtp, "should_ask", lambda *a, **k: True)
    # About the cap, not the day: the worst-day-to-date skip (TICKET-1185) is set aside here.
    monkeypatch.setattr(wtp, "shows_worst_day_to_date", lambda *a, **k: False)
    raw = client.get(f"/journals/{jid}").text
    assert 'id="one-question"' in raw, "control: the pay question is on this page"
    assert _of(raw) == 3
    assert _step(raw)[0].endswith("/wtp"), "the pay question is the first of the three"
    assert re.search(
        r'<span class="jx-dot jx-dot--now"></span>(<span class="jx-dot"></span>){2}', raw
    )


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
