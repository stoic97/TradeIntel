"""TICKET-1391: what brings him back inside Scope.

Gate 1: on every signed-in page the Journal tab carries a count of the days waiting to be looked
back at - of his five newest day Journals, those with no answer on them - with no count at 0,
and an accessible name "{n} days to look back at".
Gate 2: the import check ("What we read", /imports/<id>) shows one primary button, "Look back at
{date} · 3 taps ›", to the newest day with no answer, when there is one.
Gate 3: the count is read once per request with one small query, not his whole record.

The record is the synthetic contract fixture (tests/helpers/journals.py): seven day Journals,
2026-09-01, 02, 03, 04, 07, 08 and 09. Its five newest are 09-09, 09-08, 09-07, 09-04 and
09-03, so with nothing answered the count is 5 (counted by hand from that list).
"""

from __future__ import annotations

import html
import importlib
import re
from datetime import UTC, datetime

import pytest
from sqlalchemy import event, select
from sqlalchemy.engine import Engine

from services.production.db import models as m
from services.production.db.session import make_session
from services.shared.schemas import scope_v1 as s
from tests.helpers.journals import journals_client, journals_engine

SIGNED_IN_PAGES = ("/", "/mirror", "/journals", "/rules", "/account")


@pytest.fixture()
def engine():
    return journals_engine()


@pytest.fixture()
def client(engine):
    return journals_client(engine)


def _journal(engine, day: str) -> m.Journal:
    with make_session(engine) as sess:
        j = sess.scalars(
            select(m.Journal)
            .where(m.Journal.period_start == day, m.Journal.period_end == day)
            .order_by(m.Journal.version_no.desc())
        ).first()
        sess.expunge(j)
        return j


def _tap(engine, day: str) -> None:
    """A tap on one of the day's trades (a JournalFieldEntry) is an answer on that day."""
    j = _journal(engine, day)
    with make_session(engine) as sess:
        sess.add(
            m.JournalFieldEntry(
                journal_id=j.id,
                trip_id=None,
                field="exit_how",
                value="target",
                entered_at=datetime.now(UTC),
                capture_phase=s.CapturePhase.AFTER_CLOSE,
            )
        )
        sess.commit()


def _day_answer(engine, day: str) -> None:
    """An answer to one of the day's questions (TICKET-915) is an answer on that day."""
    j = _journal(engine, day)
    with make_session(engine) as sess:
        sess.add(
            m.JournalDayAnswer(
                trader_id=j.trader_id,
                journal_id=j.id,
                trading_day=day,
                question_key="knew",
                question_text="Did you know this?",
                answer="yes",
                answered_at=datetime.now(UTC),
            )
        )
        sess.commit()


NAV = re.compile(r'<nav class="bottom-nav"[^>]*>(.*?)</nav>', re.S)
TAB = re.compile(r'<a class="bottom-nav__item" href="/journals"([^>]*)>(.*?)</a>', re.S)
SEEN = re.compile(r'<span class="nav-due" data-due="([^"]*)" aria-hidden="true"></span>')
HEARD = re.compile(r'aria-label="([^"]*)"')


def _text(fragment: str) -> str:
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", fragment)).split())


def _journal_tab(page: str) -> str:
    """The Journal tab, its attributes and its inside; there is one, to /journals."""
    navs = NAV.findall(page)
    assert len(navs) == 1
    tabs = TAB.findall(navs[0])
    assert len(tabs) == 1, "one Journal tab, to /journals"
    attrs, inner = tabs[0]
    return f"<a{attrs}>{inner}</a>"


def _seen(tab: str) -> str | None:
    """The count the eye reads (nav-due.css draws data-due)."""
    m_ = SEEN.search(tab)
    return m_.group(1) if m_ else None


def _heard(tab: str) -> str | None:
    """The tab's accessible name, when it has one beyond its text."""
    m_ = HEARD.search(tab)
    return html.unescape(m_.group(1)) if m_ else None


def _import_id(engine) -> int:
    with make_session(engine) as sess:
        return sess.scalars(select(m.Import.id)).first()


# ---------- gate 1 ----------


@pytest.mark.parametrize("path", SIGNED_IN_PAGES)
def test_every_signed_in_page_counts_the_five_newest_days_with_no_answer(client, path):
    r = client.get(path)
    assert r.status_code == 200
    tab = _journal_tab(r.text)
    # The number the eye reads, and the words a screen reader reads.
    assert _seen(tab) == "5", path
    assert _heard(tab) == "Journal, 5 days to look back at", path


def test_the_count_is_not_a_figure_in_the_pages_text(client):
    """The count is drawn from the tab's attributes, so a page's own figures (its text) are the
    same with or without it."""
    tab = _journal_tab(client.get("/rules").text)
    assert _seen(tab) == "5"
    assert not re.search(r"\d", _text(tab))


def test_answered_days_leave_the_count(client, engine):
    _tap(engine, "2026-09-09")
    _day_answer(engine, "2026-09-08")
    page = client.get("/rules").text
    # 09-07, 09-04 and 09-03 are still waiting: 3.
    assert _heard(_journal_tab(page)) == "Journal, 3 days to look back at"
    assert _seen(_journal_tab(page)) == "3"


def test_one_day_reads_one_day(client, engine):
    for day in ("2026-09-09", "2026-09-08", "2026-09-07", "2026-09-04"):
        _tap(engine, day)
    tab = _journal_tab(client.get("/rules").text)
    assert _heard(tab) == "Journal, 1 day to look back at"


def test_no_count_at_zero_and_older_days_are_not_counted(client, engine):
    # The five newest answered; 09-01 and 09-02, older than the five, are never counted.
    for day in ("2026-09-09", "2026-09-08", "2026-09-07", "2026-09-04", "2026-09-03"):
        _day_answer(engine, day)
    page = client.get("/rules").text
    tab = _journal_tab(page)
    assert "nav-due" not in tab
    assert _heard(tab) is None
    assert _text(tab) == "Journal"


def test_a_later_version_of_an_answered_day_stays_answered(client, engine):
    """A re-upload writes the day's Journal again as a new version; his answer was on the day."""
    _tap(engine, "2026-09-09")
    old = _journal(engine, "2026-09-09")
    with make_session(engine) as sess:
        sess.add(
            m.Journal(
                trader_id=old.trader_id,
                import_id=old.import_id,
                unit=old.unit,
                period_start=old.period_start,
                period_end=old.period_end,
                version_no=old.version_no + 1,
                supersedes=old.id,
                generated_at=datetime.now(UTC),
                trip_ids=old.trip_ids,
                sections=old.sections,
            )
        )
        sess.commit()
    assert _heard(_journal_tab(client.get("/rules").text)) == "Journal, 4 days to look back at"


def test_week_journals_are_not_counted(client, engine):
    """Do not: count week Journals. A newer week Journal neither adds to the count nor pushes a
    day out of the five."""
    j = _journal(engine, "2026-09-09")
    with make_session(engine) as sess:
        sess.add(
            m.Journal(
                trader_id=j.trader_id,
                import_id=j.import_id,
                unit=s.JournalUnit.WEEK,
                period_start="2026-09-14",
                period_end="2026-09-18",
                version_no=1,
                supersedes=None,
                generated_at=datetime.now(UTC),
                trip_ids="[]",
                sections="{}",
            )
        )
        sess.commit()
    assert _heard(_journal_tab(client.get("/rules").text)) == "Journal, 5 days to look back at"


def test_signed_out_and_sample_pages_carry_no_count(engine):
    from tests.helpers import worlds

    journals_client(engine)  # his record exists; this visitor is not him
    anon = worlds.signed_out()
    for path in ("/", "/sample/mirror"):
        r = anon.get(path)
        assert 'class="nav-due"' not in r.text, path
        assert "look back at" not in r.text, path


def test_the_count_is_his_alone(engine):
    """Another trader with no Journals sees no count, though this one has five waiting."""
    journals_client(engine)
    from tests.helpers.journals import _seed, _sign_in

    with make_session(engine) as sess:
        other = _seed(sess, "fx2")
        for j in sess.scalars(select(m.Journal).where(m.Journal.trader_id == other.id)).all():
            sess.add(
                m.JournalDayAnswer(
                    trader_id=other.id,
                    journal_id=j.id,
                    trading_day=j.period_start,
                    question_key="knew",
                    question_text="Did you know this?",
                    answer="yes",
                    answered_at=datetime.now(UTC),
                )
            )
        sess.commit()
    assert 'class="nav-due"' not in _sign_in("fx2").get("/rules").text


# ---------- gate 2 ----------

LOOK_BACK = re.compile(r"^Look back at (.+) · 3 taps ›$")


LINK = re.compile(r"<a ([^>]*)>(.*?)</a>", re.S)


def _links(page: str) -> list[tuple[str, str, str]]:
    """(text, href, class) of every link on the page."""
    out = []
    for attrs, inner in LINK.findall(page):
        href = re.search(r'href="([^"]*)"', attrs)
        cls = re.search(r'class="([^"]*)"', attrs)
        out.append((_text(inner), href.group(1) if href else "", cls.group(1) if cls else ""))
    return out


def _look_back_buttons(page: str):
    return [link for link in _links(page) if LOOK_BACK.match(link[0])]


def test_the_import_check_has_one_button_to_the_newest_unanswered_day(client, engine):
    _tap(engine, "2026-09-09")
    r = client.get(f"/imports/{_import_id(engine)}")
    assert r.status_code == 200
    buttons = _look_back_buttons(r.text)
    assert len(buttons) == 1
    text, href, cls = buttons[0]
    assert text == "Look back at 08 Sep 2026 · 3 taps ›"
    assert href == f"/journals/{_journal(engine, '2026-09-08').id}"
    assert "btn--primary" in cls.split()


def test_no_button_when_every_day_is_answered(client, engine):
    for day in ("2026-09-09", "2026-09-08", "2026-09-07", "2026-09-04", "2026-09-03"):
        _tap(engine, day)
    page = client.get(f"/imports/{_import_id(engine)}").text
    assert _look_back_buttons(page) == []
    assert "Look back at" not in page


def test_nothing_else_on_the_import_check_moves(client, engine):
    """The page's own words and its own primary button stay as they were."""
    page = client.get(f"/imports/{_import_id(engine)}").text
    assert '<h1 class="title">What we read</h1>' in page
    record = [link for link in _links(page) if link[0] == "See your record"]
    assert len(record) == 1
    assert record[0][1] == "/" and "btn--primary" in record[0][2].split()


# ---------- gate 3 ----------


class _Statements:
    def __init__(self):
        self.seen: list[str] = []

    def __call__(self, conn, cursor, statement, parameters, context, executemany):
        self.seen.append(statement.lower())


def _statements_for(client, path: str) -> list[str]:
    spy = _Statements()
    event.listen(Engine, "before_cursor_execute", spy)
    try:
        assert client.get(path).status_code == 200
    finally:
        event.remove(Engine, "before_cursor_execute", spy)
    return spy.seen


def _journal_reads(statements: list[str]) -> list[str]:
    """The statements that read which days carry an answer: a tap or a day question's answer."""
    return [q for q in statements if "journal_day_answer" in q and "journal_field_entry" in q]


@pytest.mark.parametrize("path", SIGNED_IN_PAGES)
def test_the_count_is_one_small_query(client, path):
    statements = _statements_for(client, path)
    reads = _journal_reads(statements)
    assert len(reads) == 1, reads
    (q,) = reads
    assert "limit" in q, "only his newest days are read"
    assert not re.search(r"\btrip\b", q), "not his whole record"


def test_the_import_check_reads_it_once_for_the_nav_and_the_button(client, engine):
    statements = _statements_for(client, f"/imports/{_import_id(engine)}")
    assert len(_journal_reads(statements)) == 1


@pytest.mark.parametrize("path", ("/rules", "/account", "/journals"))
def test_the_count_adds_one_statement_to_a_page(client, monkeypatch, path):
    """Counted against the same page with the count's one read taken out: the sign-in check
    rides on that read, so it costs the page nothing else."""
    with_count = len(_statements_for(client, path))
    try:
        journal_due = importlib.import_module("services.production.api.journal_due")
    except ModuleNotFoundError:
        pytest.fail("the count has no module of its own to read it")
    monkeypatch.setattr(journal_due, "read", lambda *a, **k: [])
    without = len(_statements_for(client, path))
    assert with_count - without == 1


def test_the_count_is_drawn_calm_beside_journal():
    """nav-due.css draws the number from data-due; never red (the ticket: no red alarm)."""
    from pathlib import Path

    css = Path("services/production/api/static/css/pages/nav-due.css").read_text(encoding="utf-8")
    assert ".nav-due::before { content: attr(data-due); }" in css
    rules = re.sub(r"/\*.*?\*/", " ", css, flags=re.S)
    assert not re.search(r"#d9443a|\bred\b|--color-loss|--color-danger", rules, re.I)
