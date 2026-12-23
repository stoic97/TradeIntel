"""Your Journals stops scolding, stops promising, and stops tagging [TICKET-1148].

Gate (approved 1 Dec 2026):
1. No Journal day prints "No planned stop is recorded on N trades that lost." The only
   way to record a stop is the Journal's own form, so the line reads as though he
   traded without one, and the file can't show that.
2. Your Journals no longer says "Each one is written from your trades and needs nothing
   from you." while the day pages ask questions. The sentence ends after the count.
3. No "unread" tag on the Journal list, the five days or the calendar. opened_at stays
   as data: journal/wtp.py counts the Journals he opens.
4. Rendered-page tests on /journals and one day for lines 1-3.

Everything here reads the rendered page. The fixture is the eight-day contract history
(tests/helpers/journals.py); 2026-09-02 is the day with losing trades and no stop
answers (its facts are asserted below, so the absence is not vacuous). The opened-count
test pins the data the tag used to sit beside: removing the tag must not remove it.
"""

from __future__ import annotations

import json
import re

import pytest
from sqlalchemy import select

from services.production.db import models as m
from services.production.db.session import make_session
from services.production.journal import wtp
from tests.helpers.journals import _journals, journals_client, journals_engine

LOSING_DAY = "2026-09-02"


@pytest.fixture()
def engine():
    return journals_engine()


@pytest.fixture()
def client(engine):
    return journals_client(engine)


def readable(html: str) -> str:
    main = html.split("<main", 1)[1].split("</main>", 1)[0]
    return " ".join(re.sub(r"<[^>]+>", " ", main).split())


def _id_of(engine, day: str) -> int:
    return next(j.id for j in _journals(engine) if j.period_start == day)


# ---------- Gate 1: the blank-stop line is gone from every day ----------


def test_the_losing_day_really_has_losing_trades_and_no_stop_answers(engine, client):
    """The control: the old line WOULD print here, so its absence below means something."""
    with make_session(engine) as sess:
        facts = json.loads(sess.get(m.Journal, _id_of(engine, LOSING_DAY)).sections)
    assert facts["planned_sl"]["losing_trades_without_one"] > 0
    assert facts["planned_sl"]["said_before"] is False


def test_the_losing_day_does_not_say_no_planned_stop_is_recorded(engine, client):
    page = readable(client.get(f"/journals/{_id_of(engine, LOSING_DAY)}").text)
    assert "Six trades" in page or "6 trades" in page, "the day's own prose is on the page"
    assert "No planned stop is recorded" not in page


def test_no_day_says_no_planned_stop_is_recorded(engine, client):
    for journal in _journals(engine):
        page = readable(client.get(f"/journals/{journal.id}").text)
        assert "No planned stop is recorded" not in page, journal.period_start


# ---------- Gate 2: the promise that the day pages break ----------


def test_your_journals_does_not_say_it_needs_nothing_from_you(client):
    page = readable(client.get("/journals").text)
    assert "needs nothing from you" not in page
    assert "Each one is written from your trades" not in page


def test_the_lead_sentence_ends_where_it_should(client):
    """TICKET-1387: the count sentence went with the list; the tab's lead says what the Journal
    is for and stops."""
    page = readable(client.get("/journals").text)
    lead = "Your file shows what you did. Your look-backs show why, and Scope keeps count."
    assert re.search(re.escape(lead) + r" (?!Each)", page), page


# ---------- Gate 3: no "unread" tag, on the rendered marker not just the word ----------

TAG = re.compile(r'<span class="tag">\s*unread\s*</span>')


def test_the_journal_list_and_its_five_days_carry_no_unread_tag(engine, client):
    html = client.get("/journals").text
    assert re.search(r"/journals/\d+", html), "there are days on the list"
    assert not TAG.search(html)
    assert 'class="tag"' not in html
    assert not re.search(r"\bunread\b", readable(html), re.IGNORECASE)


def test_the_calendar_page_carries_no_unread_tag(client):
    html = client.get("/journals/catch-up").text
    assert not TAG.search(html)
    assert not re.search(r"\bunread\b", readable(html), re.IGNORECASE)


def test_a_list_row_of_a_journal_never_opened_carries_no_tag():
    """The strip under the calendar draws its rows with the same partial."""
    from types import SimpleNamespace

    from services.production.api.app import TEMPLATES

    never_opened = SimpleNamespace(
        id=7, period_start="2026-07-30", period_end="2026-07-30", version_no=1, opened_at=None
    )
    html = TEMPLATES.env.get_template("_journal_index.html").render(
        latest=[never_opened], changed_ids=set(), reasons={}
    )
    assert "journal-index__row" in html, "the row is drawn"
    assert not TAG.search(html) and 'class="tag"' not in html


def test_a_day_page_carries_no_unread_tag(engine, client):
    html = client.get(f"/journals/{_id_of(engine, LOSING_DAY)}").text
    assert not TAG.search(html)


# ---------- Gate 3 (data): opened_at and the willingness-to-pay count are untouched ----------


def test_opening_journals_is_still_counted_for_the_willingness_to_pay_trigger(engine, client):
    """Pinned, passing before and after: the tag goes, the count of opens stays.

    Three distinct days opened give three; opening one again gives no fourth.
    """
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader).where(m.Trader.login_id == "fx")).one()
        assert wtp._journals_opened(sess, trader) == 0, "nothing opened before he reads"
    ids = [j.id for j in _journals(engine)][:3]
    for journal_id in ids:
        client.get(f"/journals/{journal_id}")
    client.get(f"/journals/{ids[0]}")
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader).where(m.Trader.login_id == "fx")).one()
        assert wtp._journals_opened(sess, trader) == 3
        assert all(sess.get(m.Journal, i).opened_at is not None for i in ids)
