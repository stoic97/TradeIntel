"""TICKET-1405: one page for a day, option (a) (proposed at rikk's request, 23 Dec 2026).

A day he has looked back at (every tap its Journal day asks, answered) opens that Journal day,
which then reads straight as its story. Any other day keeps Scope's day page, every trade and
figure on it ("a figure opens its evidence"), with one button at the top to the taps still to
answer: "Look back at this day · {n} taps ›" ("1 tap" for one; D9 on the ticket). A query string
(a report filter), no Journal, the sample, another trader, signed out: the day page as before.

The record is made up: data/fixtures/duplicates/clean.csv (one day, 2026-10-14) plus the rows of
tests.helpers.upload._two_days on 2026-10-15. A day is complete only when the file holds a later
one, so the upload writes a day Journal for 2026-10-14 and none for 2026-10-15. The taps are
answered through the Journal day's own forms (tests.helpers.journal_steps).
"""

from __future__ import annotations

import re

from sqlalchemy import select

from services.production.api import formatting
from services.production.db import models as m
from services.production.db.session import make_session
from services.shared.schemas import scope_v1 as s
from tests.helpers.journal_steps import answer, steps_on_the_page
from tests.helpers.upload import DUPES, _two_days, another_trader, upload

WRITTEN = "2026-10-14"  # complete: the file holds a later day
LAST = "2026-10-15"  # the file's last day: no Journal yet
BUTTON = "Look back at this day · "
NOT_YET = "Before you see how it ended"  # the Journal day's taps-first header (1390)


def _journal(engine, login_id: str = "rikk") -> m.Journal | None:
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader).where(m.Trader.login_id == login_id)).one()
        return sess.scalars(
            select(m.Journal)
            .where(
                m.Journal.trader_id == trader.id,
                m.Journal.unit == s.JournalUnit.DAY,
                m.Journal.period_start == WRITTEN,
            )
            .order_by(m.Journal.version_no.desc())
        ).first()


def _button(html: str) -> str | None:
    start = html.find(BUTTON)
    if start < 0:
        return None
    return " ".join(re.sub(r"<[^>]+>", "", html[start : html.index("</a>", start)]).split())


def _with_a_journal(client, engine) -> tuple[int, int]:
    upload(client, content=_two_days())
    journal = _journal(engine)
    assert journal is not None, "control: the upload wrote the day's Journal"
    asked = steps_on_the_page(client, journal.id)
    assert asked >= 2, f"control: the day asks taps before its story ({asked})"
    return journal.id, asked


# ---------- gate 1: a day he has looked back at opens its Journal day, straight to the story


def test_a_day_he_has_looked_back_at_opens_its_journal_day(client, engine):
    journal_id, _ = _with_a_journal(client, engine)
    answer(client, journal_id)
    moved = client.get(f"/mirror/day/{WRITTEN}", follow_redirects=False)
    assert moved.status_code == 303
    assert moved.headers["location"] == f"/journals/{journal_id}"
    story = client.get(moved.headers["location"]).text
    assert NOT_YET not in story
    assert 'class="jx-tl__trade"' in story  # every trade, in the day's timeline


# ---------- gate 2: any other day stays, every trade shown, with one button to the taps


def test_a_day_not_looked_back_at_stays_with_its_trades_and_the_button(client, engine):
    journal_id, asked = _with_a_journal(client, engine)
    page = client.get(f"/mirror/day/{WRITTEN}", follow_redirects=False)
    assert page.status_code == 200
    assert formatting.day(WRITTEN) in page.text
    assert page.text.count(BUTTON) == 1
    assert _button(page.text) == f"Look back at this day · {asked} taps ›"
    assert f'href="/journals/{journal_id}"' in page.text
    # the button comes before the day's trades
    assert page.text.index(BUTTON) < page.text.index("opened this day")


def test_one_tap_left_says_1_tap(client, engine):
    journal_id, asked = _with_a_journal(client, engine)
    answer(client, journal_id, taps=asked - 1)
    page = client.get(f"/mirror/day/{WRITTEN}", follow_redirects=False)
    assert page.status_code == 200
    assert _button(page.text) == "Look back at this day · 1 tap ›"


def test_a_query_string_never_moves_and_shows_the_day(client, engine):
    journal_id, _ = _with_a_journal(client, engine)
    answer(client, journal_id)
    page = client.get(f"/mirror/day/{WRITTEN}?u=WIDGETOIL", follow_redirects=False)
    assert page.status_code == 200
    assert formatting.day(WRITTEN) in page.text
    assert BUTTON not in page.text  # nothing left to answer


def test_a_day_with_no_journal_renders_as_before(client, engine):
    _with_a_journal(client, engine)
    page = client.get(f"/mirror/day/{LAST}", follow_redirects=False)
    assert page.status_code == 200
    assert formatting.day(LAST) in page.text
    assert BUTTON not in page.text


def test_reading_the_day_page_writes_nothing_on_the_journal(client, engine):
    """The button's count is read, never asked: the Journal stays unopened and the pay
    question is settled on no Journal by it."""
    upload(client, content=_two_days())
    client.get(f"/mirror/day/{WRITTEN}")
    with make_session(engine) as sess:
        assert sess.scalars(select(m.Journal.opened_at)).all() == [None]
        assert sess.scalars(select(m.WtpAsked)).all() == []


# ---------- gate 4: links unchanged, his own Journal only, signed out as before


def test_links_to_the_day_are_unchanged(client, engine):
    journal_id, _ = _with_a_journal(client, engine)
    answer(client, journal_id)
    assert f'href="/mirror/day/{WRITTEN}"' in str(formatting.day_link(WRITTEN))
    last_day = client.get(f"/mirror/day/{LAST}").text
    assert f'href="/mirror/day/{WRITTEN}"' in last_day  # its previous-day link, not rewritten
    followed = client.get(f"/mirror/day/{WRITTEN}")
    assert str(followed.url).endswith(f"/journals/{journal_id}")


def test_another_traders_journal_is_never_his_door(client, engine):
    upload(client, DUPES / "clean.csv")  # one day only: no Journal written for him
    other = another_trader(client, engine, "someone")
    upload(other, content=_two_days())
    theirs = _journal(engine, "someone")
    assert theirs is not None and _journal(engine) is None
    answer(other, theirs.id)
    page = client.get(f"/mirror/day/{WRITTEN}", follow_redirects=False)
    assert page.status_code == 200
    assert BUTTON not in page.text
    assert f"/journals/{theirs.id}" not in page.text


def test_signed_out_behaves_as_before(client, engine):
    journal_id, _ = _with_a_journal(client, engine)
    answer(client, journal_id)
    client.cookies.clear()
    page = client.get(f"/mirror/day/{WRITTEN}", follow_redirects=False)
    assert page.status_code == 303
    assert page.headers["location"] == "/login"


# ---------- one way to the day Journal: the button, or else the plain link, never both

JOURNAL_LINK = "Your journal for this day"


def test_with_the_button_the_plain_journal_link_is_not_repeated(client, engine):
    journal_id, _ = _with_a_journal(client, engine)
    page = client.get(f"/mirror/day/{WRITTEN}").text
    assert page.count(BUTTON) == 1
    assert JOURNAL_LINK not in page
    assert page.count(f'href="/journals/{journal_id}"') == 1


def test_without_the_button_the_plain_journal_link_stays(client, engine):
    """A day he has looked back at, read through a filter (no redirect): no taps left, so no
    button, and the page keeps its one link to the day Journal."""
    journal_id, _ = _with_a_journal(client, engine)
    answer(client, journal_id)
    page = client.get(f"/mirror/day/{WRITTEN}?u=WIDGETOIL").text
    assert BUTTON not in page
    assert JOURNAL_LINK in page
    assert page.count(f'href="/journals/{journal_id}"') == 1
