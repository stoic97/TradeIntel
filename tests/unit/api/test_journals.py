"""The Journal screens (PRD 7.2, 7.4, 11).

Four rules these tests hold the routes to, each of which the PRD states and none of
which a journal library would give us for free:

**Five on the surface.** A backfill generates every Journal and shows the latest
five, with a catch-up list for the rest. "A developer who renders sixty entries has
built a defect" -- so the defect is a failing test here.

**Opened, not generated.** `opened_at` is set the first time he reads one and never
again. The willingness-to-pay trigger counts opens, so overwriting it would make a
backfill look like engagement.

**Append-only fields with a derived phase.** A second answer is a new row pointing at
the one it supersedes, and `capture_phase` comes from the clock, never from a form
field. In v1 every Journal field is `after_close` by construction, because the
Journal exists only after an upload; the test pins that rather than trusting it.

**The question waits.** Three opens is not enough on its own: a second upload must
have happened, or fourteen days passed. A trader who backfills a year in one sitting
is not asked what he would pay for it.
"""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from services.production.api.app import create_app
from services.production.db import models as m
from services.production.db.session import make_session
from services.production.journal import prose
from services.shared.schemas import scope_v1 as s
from tests.helpers.journals import CSRF, _journals, _seed, journals_client, journals_engine


@pytest.fixture()
def engine():
    return journals_engine()


@pytest.fixture()
def client(engine):
    return journals_client(engine)


def test_the_fixture_generates_more_journals_than_fit_on_the_surface(engine, client):
    """Without this the surface rule below would pass on an empty catch-up list."""
    assert len(_journals(engine)) > 5, "the eight-day fixture should backfill"


def _linked(html: str) -> set[int]:
    return {int(x) for x in re.findall(r'/journals/(\d+)"', html)}


def test_the_tab_shows_five_days_at_most_and_links_the_rest(engine, client):
    """TICKET-1387: "Your days" is the last five day Journals and "Days worth a look" the days
    the report named (test_journals_worth_writing), five at most each; every day is on
    catch-up."""
    body = client.get("/journals").text
    days = re.findall(r'class="jx-week__day[^"]*" href="/journals/(\d+)"', body)
    named = re.findall(r'class="jx-worth__row" href="/journals/(\d+)"', body)
    assert 0 < len(days) <= 5, f"{len(days)} days under Your days"
    assert len(named) <= 5, f"{len(named)} days worth a look"
    assert 'href="/journals/catch-up"' in body


def _every_month(client) -> str:
    page = client.get("/journals/catch-up").text
    html = page
    while prev := re.search(r'<a\b[^>]*\brel="prev"[^>]*>', page):
        page = client.get(
            re.search(r'href="([^"]+)"', prev.group(0)).group(1).replace("&amp;", "&")
        ).text
        html += page
    return html


def test_a_journal_on_both_pages_is_one_day_with_one_destination(engine, client):
    """TICKET-906: the calendar holds every day, so the five are on both pages.

    This said "no Journal is on both lists", a proxy for no confusing duplication while
    both were lists. The guard it kept is now one day, one destination: a day on Your
    Journals leads to the same Journal from the calendar, and the calendar holds them all.
    """
    shown = _linked(client.get("/journals").text)
    listed = _linked(_every_month(client))
    assert shown <= listed, "every day on Your Journals is on the calendar, to the same Journal"
    assert listed == {j.id for j in _journals(engine)}, "and the calendar holds every Journal"


def test_a_journal_renders_the_prose_the_generator_wrote(engine, client):
    journal = _journals(engine)[0]
    with make_session(engine) as sess:
        stored = sess.get(m.Journal, journal.id)
        facts = json.loads(stored.sections)
        # A day's Journal writes the count beside its shape; a period's writes the paragraphs.
        expected = (
            prose.day_lines(facts)[0]
            if stored.period_start == stored.period_end
            else prose.render(facts)
        )
        count = facts["trades"]["count"]
    if stored.period_start == stored.period_end:
        # TICKET-1390: a day says its count beside its net ("{n} trades · {m} made money")
        # and keeps the count's line only where it carries the dates a trade was held across.
        body = client.get(f"/journals/{journal.id}?then=day").text
        assert re.search(rf'<span class="num">{count}</span> trades? ·', body), count
        return
    body = client.get(f"/journals/{journal.id}").text
    opening = expected.split(".")[0]
    assert opening in body, f"expected the generated prose, starting {opening!r}"


def test_opening_a_journal_is_recorded_once(engine, client):
    journal_id = _journals(engine)[0].id
    client.get(f"/journals/{journal_id}")
    with make_session(engine) as sess:
        first = sess.get(m.Journal, journal_id).opened_at
    assert first is not None, "opened_at drives the willingness-to-pay trigger"
    client.get(f"/journals/{journal_id}")
    with make_session(engine) as sess:
        assert sess.get(m.Journal, journal_id).opened_at == first


def test_a_field_answer_is_stored_with_a_derived_phase(engine, client):
    journal = _journals(engine)[0]
    with make_session(engine) as sess:
        trip_id = json.loads(sess.get(m.Journal, journal.id).trip_ids)[0]
    page = client.get(f"/journals/{journal.id}").text
    client.post(
        f"/journals/{journal.id}/field",
        data={
            "field": "stop",
            "trip_id": trip_id,
            "value": "before_entry",
            "csrf_token": CSRF.search(page).group(1),
        },
    )
    with make_session(engine) as sess:
        entry = sess.scalars(select(m.JournalFieldEntry)).one()
    assert entry.value == "before_entry"
    assert entry.capture_phase is s.CapturePhase.AFTER_CLOSE, (
        "a stop entered after the close is not a pre-trade commitment"
    )


def test_a_second_answer_is_a_version_not_an_edit(engine, client):
    journal = _journals(engine)[0]
    with make_session(engine) as sess:
        trip_id = json.loads(sess.get(m.Journal, journal.id).trip_ids)[0]
    for value in ("in_head", "none"):
        page = client.get(f"/journals/{journal.id}").text
        client.post(
            f"/journals/{journal.id}/field",
            data={
                "field": "stop",
                "trip_id": trip_id,
                "value": value,
                "csrf_token": CSRF.search(page).group(1),
            },
        )
    with make_session(engine) as sess:
        rows = list(
            sess.scalars(select(m.JournalFieldEntry).order_by(m.JournalFieldEntry.id)).all()
        )
    assert [r.value for r in rows] == ["in_head", "none"]
    assert rows[1].previous_entry_id == rows[0].id, "the earlier answer is still there"


def test_a_field_answer_needs_its_csrf_token(engine, client):
    journal = _journals(engine)[0]
    response = client.post(
        f"/journals/{journal.id}/field",
        data={"field": "planned_sl", "trip_id": "t01", "value": "250", "csrf_token": "forged"},
    )
    assert response.status_code == 403
    with make_session(engine) as sess:
        assert sess.scalars(select(m.JournalFieldEntry)).all() == []


def test_the_question_does_not_arrive_on_a_single_backfill(engine, client):
    """Three opens, one upload, nothing aged: the trigger must not fire."""
    for journal in _journals(engine)[:3]:
        client.get(f"/journals/{journal.id}")
    body = client.get(f"/journals/{_journals(engine)[0].id}").text
    assert "500" not in body or "month" not in body.lower(), (
        "the willingness-to-pay question fired before a second upload or 14 days"
    )


def test_the_question_arrives_after_a_second_upload(engine, client):
    for journal in _journals(engine)[:3]:
        client.get(f"/journals/{journal.id}")
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader).where(m.Trader.login_id == "fx")).one()
        raw = m.RawFile(
            trader_id=trader.id,
            sha256="e" * 64,
            original_name="g.csv",
            size=1,
            stored_path="/tmp/g",
            uploaded_at=datetime.now(UTC),
        )
        sess.add(raw)
        sess.flush()
        sess.add(
            m.Import(
                trader_id=trader.id,
                raw_file_id=raw.id,
                source_account="A",
                adapter_id="dhan_tradebook_v1",
                adapter_version="1",
                filemap_version="1",
                code_version="fixturesha",
                outcome=s.ImportOutcome.ACCEPTED_PARTIAL_FIELDS,
                rows_in=0,
                rows_parsed=0,
                rows_excluded=0,
                fees_available=False,
                version_no=2,
                trips_reconstructed=0,
                density_default_unit="day",
                created_at=datetime.now(UTC),
            )
        )
        sess.commit()
    body = client.get(f"/journals/{_journals(engine)[0].id}").text
    assert "month" in body.lower() and "500" in body, "the question should be asked"


def test_a_journal_belongs_to_its_owner_only(engine, client):
    with make_session(engine) as sess:
        _seed(sess, "other")
        mine = sess.scalars(
            select(m.Journal)
            .join(m.Trader, m.Journal.trader_id == m.Trader.id)
            .where(m.Trader.login_id == "fx")
        ).first()
        theirs = sess.scalars(
            select(m.Journal)
            .join(m.Trader, m.Journal.trader_id == m.Trader.id)
            .where(m.Trader.login_id == "other")
        ).first()
        mine_id, theirs_id = mine.id, theirs.id
    assert client.get(f"/journals/{mine_id}").status_code == 200
    assert client.get(f"/journals/{theirs_id}").status_code == 404


def test_the_journals_need_signing_in(engine):
    with make_session(engine) as sess:
        _seed(sess, "fx")
    anonymous = TestClient(create_app())
    assert anonymous.get("/journals", follow_redirects=False).status_code in (302, 303)


def test_one_tap_records_that_one_answer(engine, client):
    """A chip is a submit button: one tap posts its own answer and nothing else (TICKET-1151;
    the one form and one Save that came before it took typed boxes)."""
    journal = _journals(engine)[0]
    with make_session(engine) as sess:
        trip_id = json.loads(sess.get(m.Journal, journal.id).trip_ids)[0]
    page = client.get(f"/journals/{journal.id}").text
    client.post(
        f"/journals/{journal.id}/field",
        data={"trip_id": trip_id, "reason": "setup", "csrf_token": CSRF.search(page).group(1)},
    )
    with make_session(engine) as sess:
        stored = {e.field: e.value for e in sess.scalars(select(m.JournalFieldEntry)).all()}
    assert stored == {"reason": "setup"}


def test_resaving_the_same_answers_adds_no_versions(engine, client):
    """Edits are append-only, so an unchanged answer must not be written.

    Tapping the chip already on records he did not change his mind; a row saying so would
    fill the history PRD 7.4 exists to keep readable.
    """
    journal = _journals(engine)[0]
    with make_session(engine) as sess:
        trip_id = json.loads(sess.get(m.Journal, journal.id).trip_ids)[0]
    answers = {"trip_id": trip_id, "reason": "setup"}
    for _ in range(3):
        page = client.get(f"/journals/{journal.id}").text
        client.post(
            f"/journals/{journal.id}/field",
            data={**answers, "csrf_token": CSRF.search(page).group(1)},
        )
    with make_session(engine) as sess:
        rows = list(sess.scalars(select(m.JournalFieldEntry)).all())
    assert len(rows) == 1, [(r.field, r.value) for r in rows]

    # A different tap is a version.
    page = client.get(f"/journals/{journal.id}").text
    client.post(
        f"/journals/{journal.id}/field",
        data={**answers, "reason": "tip", "csrf_token": CSRF.search(page).group(1)},
    )
    with make_session(engine) as sess:
        rows = list(
            sess.scalars(select(m.JournalFieldEntry).order_by(m.JournalFieldEntry.id)).all()
        )
    assert len(rows) == 2
    assert rows[-1].field == "reason" and rows[-1].value == "tip"


def test_an_empty_answer_left_alone_is_not_recorded(engine, client):
    """Opening a Journal and saving without typing anything records nothing."""
    journal = _journals(engine)[0]
    with make_session(engine) as sess:
        trip_id = json.loads(sess.get(m.Journal, journal.id).trip_ids)[0]
    page = client.get(f"/journals/{journal.id}").text
    client.post(
        f"/journals/{journal.id}/field",
        data={
            "trip_id": trip_id,
            "reason": "",
            "stop": "",
            "csrf_token": CSRF.search(page).group(1),
        },
    )
    with make_session(engine) as sess:
        assert sess.scalars(select(m.JournalFieldEntry)).all() == []


def test_the_page_has_one_form_for_each_trade(engine, client):
    journal = _journals(engine)[0]
    with make_session(engine) as sess:
        trades = len(json.loads(sess.get(m.Journal, journal.id).trip_ids))
    # TICKET-1390: every trade is a row of the day's timeline once the day is open
    opened = client.get(f"/journals/{journal.id}?then=day").text
    assert opened.count('class="jx-tl__trade"') == trades

    # TICKET-1151: a day asks three questions at most, and nothing on it needs a Save. The
    # note's form is gone. TICKET-1390: one question, so one form, at a time.
    body = client.get(f"/journals/{journal.id}").text
    assert re.search(r"of\s*<span[^>]*>[123]<", body), "three questions at most"
    assert body.split('class="card jx-step"', 1)[1].split("</section>", 1)[0].count("<form") == 1
    assert ">Save</button>" not in body
