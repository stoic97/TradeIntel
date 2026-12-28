"""A Journal day asks at most three one-tap questions, and takes no typed text [TICKET-1151].

Gate (approved by rikk, 1 Dec 2026):
1. A Journal day shows at most three one-tap questions in all, across the per-trade chips and
   the day's own questions. The rule that picks the three: the day's own questions first,
   then the per-trade chips on the trades those questions name.
2. No open text input anywhere on a Journal day. "What was the trade?" becomes the one reason
   list; "Where was your stop?" with "Was the stop on the chart?" becomes one question.
3. "Your own note" goes. Typed answers already stored stay in the history and show read-only
   on their day, labelled as written before. The route refuses a new typed answer.
4. A tap saves on its own, with no Save button. It works with JavaScript off (one form post
   per tap).
5. A rendered-page test on a made-up day of six trades: no more than three chip questions in
   view, no text input or textarea on the page. A route test shows a typed answer is refused.

The chip labels below are typed from the gate's own text (the ticket description, 1 Dec
2026), not read back from the module that renders them. The fixture is the eight-day
contract history (tests/helpers/journals.py); 2026-09-02 is its six-trade day.
"""

from __future__ import annotations

import html as htmllib
import re

import pytest
from sqlalchemy import select

from services.production.api import routes_journal
from services.production.db import models as m
from services.production.db.session import make_session
from services.production.journal import fields as fl
from services.production.journal import taps
from tests.helpers.journals import CSRF, _journals, journals_client, journals_engine

SIX_TRADE_DAY = "2026-09-02"

# From the gate, line 2, word for word.
REASONS = (
    "My setup",
    "Saw it moving, jumped in",
    "Win back the last one",
    "Someone's call or tip",
    "Just wanted to be in",
    "Don't remember",
)
STOPS = ("Set before entry", "In my head", "No stop", "Don't remember")
TYPED = ("planned_sl", "rationale", "stop_existed_at_entry", "note")


@pytest.fixture()
def engine():
    return journals_engine()


@pytest.fixture()
def client(engine):
    return journals_client(engine)


def _id_of(engine, day: str) -> int:
    return next(j.id for j in _journals(engine) if j.period_start == day)


def _main(html: str) -> str:
    return html.split("<main", 1)[1].split("</main>", 1)[0]


def _readable(html: str) -> str:
    return htmllib.unescape(" ".join(re.sub(r"<[^>]+>", " ", _main(html)).split()))


def _chip_questions(html: str) -> list[str]:
    return re.findall(r'<fieldset class="journal-chips">', _main(html))


def _of_n(html: str) -> int:
    """TICKET-1390: the day asks one question at a time; "{i} of {n}" says how many it asks."""
    found = re.search(r"Before you see how it ended.*?of\s*<span[^>]*>(\d+)<", _main(html), re.S)
    return int(found.group(1)) if found else 0


def _step_form(html: str) -> tuple[str, dict[str, str], str]:
    """The one question on the page: its form's action, what its first chip posts, its words."""
    step = re.search(r'<section class="card jx-step"[^>]*>(.*?)</section>', _main(html), re.S)
    form = re.search(r'<form[^>]*action="([^"]+)"[^>]*>(.*?)</form>', step.group(1), re.S)
    data = dict(re.findall(r'<input type="hidden" name="([^"]+)" value="([^"]*)"', form.group(2)))
    name, value = re.search(r'<button[^>]*name="([^"]+)" value="([^"]+)"', form.group(2)).groups()
    data[name] = value
    question = re.search(r'<h2[^>]*id="jx-step-q">(.*?)</h2>', step.group(1), re.S).group(1)
    return form.group(1), data, htmllib.unescape(question)


def _walk(client, journal_id: int) -> list[tuple[str, str, str]]:
    """Answer each question with its first chip until the day opens: (action, question, html)."""
    seen = []
    for _ in range(5):
        html = client.get(f"/journals/{journal_id}").text
        if 'class="card jx-step"' not in html:
            return seen
        action, data, question = _step_form(html)
        seen.append((action, question, html))
        assert client.post(action, data=data, follow_redirects=False).status_code == 303
    raise AssertionError("the day never opened")


def _input_types(html: str) -> list[str]:
    """Every <input>'s type on the page; an input with no type is a text box."""
    out = []
    for tag in re.findall(r"<input\b[^>]*>", _main(html)):
        found = re.search(r'\btype="([^"]+)"', tag)
        out.append(found.group(1) if found else "text")
    return out


def _entries(engine, field: str) -> list[m.JournalFieldEntry]:
    with make_session(engine) as sess:
        return list(
            sess.scalars(
                select(m.JournalFieldEntry).where(m.JournalFieldEntry.field == field)
            ).all()
        )


def _asked_trip(html: str) -> str:
    return re.search(r'name="trip_id" value="([^"]+)"', html).group(1)


# ---------- Gate 1 and 5: three questions at most, on a six-trade day ----------


def test_the_six_trade_day_really_has_six_trades(engine, client):
    """The control: the day is the gate's six-trade day, so the counts below mean something."""
    page = _readable(client.get(f"/journals/{_id_of(engine, SIX_TRADE_DAY)}").text)
    assert "Six trades" in page or "6 trades" in page


def test_the_six_trade_day_asks_three_questions_at_most(engine, client):
    walked = _walk(client, _id_of(engine, SIX_TRADE_DAY))
    asked = [q for action, q, _ in walked if action.endswith("/field")]
    assert 1 <= len(asked) <= len(walked) <= taps.MAX_A_DAY == 3, walked


def test_no_day_asks_more_than_three(engine, client):
    for journal in _journals(engine):
        html = client.get(f"/journals/{journal.id}").text
        assert len(_chip_questions(html)) <= 3, journal.period_start


def test_the_pay_question_is_one_of_the_three(engine, client, monkeypatch):
    """Gate line 1 counts every question on the day page: when the pay question is on it, the
    trades get the other two (reviewer's Q1 on #296, ruled on the ticket). The "Do you
    remember this day?" door comes before the page and is not one of the three."""
    html = client.get(f"/journals/{_id_of(engine, SIX_TRADE_DAY)}").text
    assert _of_n(html) == 3, "without the pay question the day asks three"
    monkeypatch.setattr(routes_journal.wtp, "ask_here", lambda *a, **k: True)
    html = client.get(f"/journals/{_id_of(engine, SIX_TRADE_DAY)}").text
    assert _step_form(html)[0].endswith("/wtp"), "the pay question is the first of the three"
    assert _of_n(html) == 3, _of_n(html)


def test_the_pick_takes_each_question_in_turn_across_the_asked_trades():
    """One trade: how it ended, its reason, its stop. Two trades: both asked how they ended,
    then the first trade's reason (TICKET-1389 put "How did it end?" first, rikk 22 Dec 2026).
    The day's own questions come out of the same three."""
    assert taps.pick(["a"]) == [("a", "exit_how"), ("a", "reason"), ("a", "stop")]
    assert taps.pick(["a", "b"]) == [("a", "exit_how"), ("b", "exit_how"), ("a", "reason")]
    assert taps.pick(["a", "b"], day_questions=2) == [("a", "exit_how")]
    assert taps.pick(["a", "b"], day_questions=3) == []
    assert taps.pick([]) == []


# ---------- Gate 2 and 5: no typed text anywhere on a Journal day ----------


def test_no_text_box_or_textarea_on_the_six_trade_day(engine, client):
    html = client.get(f"/journals/{_id_of(engine, SIX_TRADE_DAY)}").text
    assert "<textarea" not in _main(html)
    assert set(_input_types(html)) <= {"hidden", "radio"}, _input_types(html)


def test_no_text_box_on_any_day(engine, client):
    for journal in _journals(engine):
        html = client.get(f"/journals/{journal.id}").text
        assert "<textarea" not in _main(html), journal.period_start
        assert set(_input_types(html)) <= {"hidden", "radio"}, journal.period_start


def test_the_one_pay_question_takes_no_typed_words(engine, client, monkeypatch):
    """The Rs 500 question sits on a Journal day too: its answer is a tap."""
    monkeypatch.setattr(routes_journal.wtp, "ask_here", lambda *a, **k: True)
    html = client.get(f"/journals/{_id_of(engine, SIX_TRADE_DAY)}").text
    assert _step_form(html)[0].endswith("/wtp")
    assert 'name="free_text"' not in html
    assert set(_input_types(html)) <= {"hidden", "radio"}


def test_what_was_the_trade_is_the_one_reason_list(engine, client):
    # "How did it end?" is asked first (TICKET-1389): walk to the reason's own step.
    walked = _walk(client, _id_of(engine, SIX_TRADE_DAY))
    page = next(_readable(h) for _, q, h in walked if q == "What was the trade?")
    at = page.index("What was the trade?")
    assert all(label in page[at : at + 200] for label in REASONS), page[at : at + 200]


def test_the_stop_is_one_question_with_four_answers(engine, client, monkeypatch):
    # The day asks "How did it end?" and "What was the trade?" first (TICKET-1389), so its three
    # taps never reach the stop on this fixture: put the stop first to read its one question.
    monkeypatch.setattr(taps, "ORDER", ("stop", "exit_how", "reason", "target", "planned"))
    walked = _walk(client, _id_of(engine, SIX_TRADE_DAY))
    page = next(_readable(h) for _, q, h in walked if q == "Did it have a stop?")
    assert "Where was your stop?" not in page
    assert "Was the stop on the chart" not in page
    at = page.index("Did it have a stop?")
    assert all(label in page[at : at + 120] for label in STOPS), page[at : at + 120]


# ---------- Gate 3: the note goes; what he typed before is read-only ----------


def test_the_own_note_is_gone(engine, client):
    page = _readable(client.get(f"/journals/{_id_of(engine, SIX_TRADE_DAY)}").text)
    assert "Your own note" not in page
    assert "Anything you want to add" not in page


def test_typed_answers_already_stored_show_read_only_as_written_before(engine, client):
    journal_id = _id_of(engine, SIX_TRADE_DAY)
    trip = _asked_trip(client.get(f"/journals/{journal_id}").text)
    with make_session(engine) as sess:
        journal = sess.get(m.Journal, journal_id)
        fl.record(
            sess, journal=journal, field="planned_sl", value="STOP-TYPED-EARLIER", trip_id=trip
        )
        fl.record(sess, journal=journal, field="note", value="NOTE-TYPED-EARLIER", trip_id=None)
        sess.commit()
    html = client.get(f"/journals/{journal_id}?then=day").text  # shown with the day (1390)
    page = _readable(html)
    assert "Written before" in page
    assert "STOP-TYPED-EARLIER" in page and "NOTE-TYPED-EARLIER" in page
    # Shown, never offered for editing: not inside any input or textarea.
    assert not re.search(
        r"<(input|textarea)\b[^>]*>[^<]*TYPED-EARLIER|value=\"[^\"]*TYPED-EARLIER", html
    )


@pytest.mark.parametrize("field", TYPED)
def test_the_route_refuses_a_typed_answer(engine, client, field):
    journal_id = _id_of(engine, SIX_TRADE_DAY)
    html = client.get(f"/journals/{journal_id}").text
    trip = "" if field == "note" else _asked_trip(html)
    before = len(_entries(engine, field))
    response = client.post(
        f"/journals/{journal_id}/field",
        data={
            "field": field,
            "value": "typed words",
            "trip_id": trip,
            "csrf_token": CSRF.search(html).group(1),
        },
        follow_redirects=False,
    )
    assert response.status_code == 400
    assert len(_entries(engine, field)) == before, "nothing was written"


def test_the_route_refuses_a_typed_answer_sent_beside_a_tap(engine, client):
    journal_id = _id_of(engine, SIX_TRADE_DAY)
    html = client.get(f"/journals/{journal_id}").text
    response = client.post(
        f"/journals/{journal_id}/field",
        data={
            "trip_id": _asked_trip(html),
            "reason": "setup",
            "rationale": "typed words",
            "csrf_token": CSRF.search(html).group(1),
        },
        follow_redirects=False,
    )
    assert response.status_code == 400
    assert _entries(engine, "reason") == [] and _entries(engine, "rationale") == []


def test_the_pay_question_refuses_typed_words(engine, client, monkeypatch):
    monkeypatch.setattr(routes_journal.wtp, "ask_here", lambda *a, **k: True)
    journal_id = _id_of(engine, SIX_TRADE_DAY)
    html = client.get(f"/journals/{journal_id}").text
    response = client.post(
        f"/journals/{journal_id}/wtp",
        data={
            "answer": "maybe",
            "free_text": "typed words",
            "csrf_token": CSRF.search(html).group(1),
        },
        follow_redirects=False,
    )
    assert response.status_code == 400
    with make_session(engine) as sess:
        assert sess.scalars(select(m.WtpAnswer)).first() is None


# ---------- Gate 4: a tap saves on its own, with no Save button ----------


def test_there_is_no_save_button(engine, client):
    html = client.get(f"/journals/{_id_of(engine, SIX_TRADE_DAY)}").text
    assert "journal__save" not in _main(html).split('id="one-question"')[0]
    assert ">Save<" not in _main(html)


def test_every_chip_is_a_submit_button_in_a_plain_post_form(engine, client):
    """No JavaScript needed: each chip posts its own form (one question at a time, 1390)."""
    journal_id = _id_of(engine, SIX_TRADE_DAY)
    forms = [
        f
        for _, _, page in _walk(client, journal_id)
        for f in re.findall(r'<form class="jx-chips"[^>]*>.*?</form>', _main(page), re.DOTALL)
        if "/field" in f
    ]
    chips = [c for f in forms for c in re.findall(r'<button class="jx-chip[^"]*"[^>]*>', f)]
    assert chips
    assert all('type="submit"' in c for c in chips)
    assert all(
        f'action="/journals/{journal_id}/field"' in f and 'method="post"' in f for f in forms
    )


def test_one_tap_saves_the_reason(engine, client):
    journal_id = _id_of(engine, SIX_TRADE_DAY)
    html = client.get(f"/journals/{journal_id}").text
    trip = _asked_trip(html)
    response = client.post(
        f"/journals/{journal_id}/field",
        data={"trip_id": trip, "reason": "win_back", "csrf_token": CSRF.search(html).group(1)},
        follow_redirects=False,
    )
    assert response.status_code == 303
    saved = _entries(engine, "reason")
    assert [(e.trip_id, e.value) for e in saved] == [(trip, "win_back")]
    # TICKET-1390: the answered question is done and the next one shows; his reason is never
    # set beside a result, so the day does not print it.
    after = client.get(f"/journals/{journal_id}").text
    assert after.count("jx-dot jx-dot--done") == 1
    assert "Win back the last one" not in _readable(
        client.get(f"/journals/{journal_id}?then=day").text
    )


def test_one_tap_saves_the_stop(engine, client):
    journal_id = _id_of(engine, SIX_TRADE_DAY)
    html = client.get(f"/journals/{journal_id}").text
    trip = _asked_trip(html)
    client.post(
        f"/journals/{journal_id}/field",
        data={"trip_id": trip, "stop": "in_head", "csrf_token": CSRF.search(html).group(1)},
    )
    assert [(e.trip_id, e.value) for e in _entries(engine, "stop")] == [(trip, "in_head")]


def test_a_value_the_list_does_not_offer_is_refused(engine, client):
    journal_id = _id_of(engine, SIX_TRADE_DAY)
    html = client.get(f"/journals/{journal_id}").text
    response = client.post(
        f"/journals/{journal_id}/field",
        data={
            "trip_id": _asked_trip(html),
            "reason": "something he typed",
            "csrf_token": CSRF.search(html).group(1),
        },
        follow_redirects=False,
    )
    assert response.status_code == 400
    assert _entries(engine, "reason") == []


# ---------- What must never appear: a reason set against a result ----------


def test_reasons_and_stops_are_never_counted_against_results(engine, client):
    """Ask, never score (founder, 12 Nov 2026): Your Journals counts the three 1008 answers
    by result; the reason and the stop are not among them."""
    journal_id = _id_of(engine, SIX_TRADE_DAY)
    html = client.get(f"/journals/{journal_id}").text
    client.post(
        f"/journals/{journal_id}/field",
        data={
            "trip_id": _asked_trip(html),
            "reason": "setup",
            "csrf_token": CSRF.search(html).group(1),
        },
    )
    # TICKET-1387: the Journal tab asks the next question in its hero (its chips name the
    # reasons); what it counts is everything else on the page.
    tab = client.get("/journals").text
    # 1452: while the tracker is locked the ended card is not drawn; the rest starts at Your week.
    rest = tab.index('data-jx="ended"') if 'data-jx="ended"' in tab else tab.index("jx-row2")
    listing = _readable(tab[: tab.index('data-jx="ask"')] + tab[rest:])
    assert "My setup" not in listing and "What was the trade?" not in listing
    assert "Did it have a stop?" not in listing
