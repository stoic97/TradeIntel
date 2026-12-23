"""A trade's first card question is "How did it end?" [TICKET-1389].

Gate (approved by rikk, 22 Dec 2026):
1. journal/taps.py's ORDER is ("exit_how", "reason", "stop", "target", "planned"): on a day
   whose three taps include card questions, "How did it end?" is the first card question asked.
2. Still three taps a day at most (MAX_A_DAY), the pay question and the day question keep
   their places before the cards, and a question a listed decision already answers is still
   skipped (decisions.stated_taps: "Held to expiry" skips "How did it end?").
3. Answers already given keep their stored values; nothing is migrated or re-asked.

The expected picks below are worked by hand from gate line 1's order, not read back from the
module: with that order, one trade is asked how it ended, then what it was, then its stop;
two trades are both asked how they ended before either is asked what it was.
"""

from __future__ import annotations

import re

import pytest
from sqlalchemy import select

from services.production.db import models as m
from services.production.db.session import make_session
from services.production.journal import decisions, taps
from tests.helpers.journals import CSRF, _journals, journals_client, journals_engine

SIX_TRADE_DAY = "2026-09-02"
CARD_FIELDS = ("exit_how", "reason", "stop", "target", "planned")


@pytest.fixture
def engine():
    return journals_engine()


@pytest.fixture
def client(engine):
    return journals_client(engine)


# ---------- Gate 1: the order ----------


def test_the_order_is_how_it_ended_first():
    assert taps.ORDER == ("exit_how", "reason", "stop", "target", "planned")


def test_one_trade_is_asked_how_it_ended_then_what_it_was_then_its_stop():
    assert taps.pick(["a"]) == [("a", "exit_how"), ("a", "reason"), ("a", "stop")]


def test_two_trades_are_both_asked_how_they_ended_before_what_either_was():
    assert taps.pick(["a", "b"]) == [("a", "exit_how"), ("b", "exit_how"), ("a", "reason")]


def test_three_trades_take_the_three_taps_on_how_they_ended():
    assert taps.pick(["a", "b", "c", "d"]) == [
        ("a", "exit_how"),
        ("b", "exit_how"),
        ("c", "exit_how"),
    ]


# ---------- Gate 2: the cap, the places before the cards, the skip ----------


def test_never_more_than_three_taps():
    assert taps.MAX_A_DAY == 3
    for n in range(0, 8):
        for day in range(0, 4):
            assert len(taps.pick([f"t{i}" for i in range(n)], day_questions=day)) <= 3 - day


def test_the_day_question_and_pay_question_take_their_taps_before_the_cards():
    # One day question leaves two card taps; two taps used before the cards leave one.
    assert taps.pick(["a", "b"], day_questions=1) == [("a", "exit_how"), ("b", "exit_how")]
    assert taps.pick(["a", "b"], day_questions=2) == [("a", "exit_how")]
    assert taps.pick(["a", "b"], day_questions=3) == []


def test_held_to_expiry_still_skips_how_did_it_end():
    held = decisions.Decision(kind="T10", label="expiry", trip_id="a", ts=None)  # type: ignore[arg-type]
    stated = decisions.stated_taps([held])
    assert stated == frozenset({("a", "exit_how")})
    # "a" is not asked how it ended; its tap goes to the next question in turn.
    assert taps.pick(["a", "b"], stated=stated) == [
        ("b", "exit_how"),
        ("a", "reason"),
        ("b", "reason"),
    ]


# ---------- Gate 1 and 3 through the route ----------


def _id_of(engine, day: str) -> int:
    return next(j.id for j in _journals(engine) if j.period_start == day)


def _main(html: str) -> str:
    return html.split("<main", 1)[1].split("</main>", 1)[0]


def _card_questions(html: str) -> list[str]:
    """The card questions asked, in page order: each chip row's buttons carry its field name."""
    out: list[str] = []
    for name in re.findall(
        r'<button class="(?:journal|jx)-chip[^"]*" type="submit" name="([a-z_]+)"', _main(html)
    ):
        if name in CARD_FIELDS and (not out or out[-1] != name):
            out.append(name)
    return out


def _entries(engine, field: str) -> list[tuple[str | None, str | None]]:
    with make_session(engine) as sess:
        rows = sess.scalars(
            select(m.JournalFieldEntry)
            .where(m.JournalFieldEntry.field == field)
            .order_by(m.JournalFieldEntry.id)
        ).all()
        return [(r.trip_id, r.value) for r in rows]


def test_the_six_trade_day_asks_how_it_ended_first(engine, client):
    html = client.get(f"/journals/{_id_of(engine, SIX_TRADE_DAY)}").text
    asked = _card_questions(html)
    assert asked, "the six-trade day asks card questions"
    assert asked[0] == "exit_how", asked
    assert "How did it end?" in html


def test_an_answer_given_under_the_old_order_keeps_its_value(engine, client):
    """A reason he gave before this change stays as he gave it: reading the day again writes
    nothing, migrates nothing, and the stored value is the one he tapped."""
    journal_id = _id_of(engine, SIX_TRADE_DAY)
    html = client.get(f"/journals/{journal_id}").text
    trip = re.search(r'name="trip_id" value="([^"]+)"', html).group(1)
    response = client.post(
        f"/journals/{journal_id}/field",
        data={"trip_id": trip, "reason": "setup", "csrf_token": CSRF.search(html).group(1)},
        follow_redirects=False,
    )
    assert response.status_code in (302, 303), response.status_code
    stored = _entries(engine, "reason")
    assert stored == [(trip, "setup")]
    for _ in range(2):
        client.get(f"/journals/{journal_id}")
    assert _entries(engine, "reason") == [(trip, "setup")]
