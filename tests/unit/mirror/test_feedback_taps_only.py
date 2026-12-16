"""The report's check and "Is this day wrong?" take a tap only [TICKET-1155].

Gate (approved for build by rikk, 2 Dec 2026, from his taps-only rule of 1 Dec 2026):
1. The report's check, "Does this match your trading?", has no textarea. Its three answers are
   one tap each and save on their own.
2. "Is this day wrong?" on the worst-days page has no text box. "Tell us" flags the day in one tap.
3. POST /mirror/feedback and POST /mirror/feedback/day refuse a non-empty note (400) and store
   nothing. Notes already stored stay as they are.
4. Rendered-page tests on both pages: no textarea and no input other than hidden ones inside
   either form; a route test for each: a typed note is refused, a tap is kept.
5. No new words: the pages keep their question, answers and button.

The words below are the pages' own on main (kit screen 17 and the worst-days block), typed
here, not read from the module that renders them. The client is the contract fixture's trader
(tests/unit/mirror/conftest.py).
"""

from __future__ import annotations

import re

from sqlalchemy import select

from services.production.db import models as m
from services.production.db.session import make_session
from services.production.mirror import feedback as FB

REPORT = "/mirror/fact/not-told"
DAYS = "/mirror/fact/worst-days"
TOKEN = re.compile(r'name="csrf_token" value="([^"]+)"')


def _check(html: str) -> str:
    return re.search(r'<section class="ending__check[ "].*?</section>', html, re.DOTALL).group(0)


def _day_forms(html: str) -> list[str]:
    return re.findall(r'<form class="day-block__flag".*?</form>', html, re.DOTALL)


def _typed(form: str) -> list[str]:
    """Every textarea, and every input that is not hidden, in a form."""
    found = re.findall(r"<textarea\b[^>]*>", form)
    for tag in re.findall(r"<input\b[^>]*>", form):
        if 'type="hidden"' not in tag:
            found.append(tag)
    return found


def _stored(engine) -> list[tuple]:
    with make_session(engine) as sess:
        return [
            (r.trading_day, r.answer, r.note)
            for r in sess.scalars(select(m.ReportFeedback).order_by(m.ReportFeedback.id))
        ]


# ---------- Gate 1 and 4: the report's check ----------


def test_the_report_check_has_no_text_box(client):
    check = _check(client.get(REPORT).text)
    assert "<form" in check, "the question is asked"
    assert _typed(check) == [], _typed(check)
    assert "What did we get wrong?" not in check


def test_the_report_check_keeps_its_words(client):
    check = _check(client.get(REPORT).text)
    assert "Does this match your trading?" in check
    for label in ("Accurate", "Not sure", "Wrong"):
        assert re.search(
            rf'<button[^>]*type="submit" name="answer" value="[a-z_]+">{label}</button>', check
        ), label


def test_one_tap_on_the_report_check_is_kept(client, engine):
    token = TOKEN.search(_check(client.get(REPORT).text)).group(1)
    sent = client.post(
        "/mirror/feedback", data={"csrf_token": token, "answer": "wrong"}, follow_redirects=False
    )
    assert sent.status_code == 303
    assert _stored(engine) == [(FB.WHOLE_REPORT, "wrong", None)]


def test_the_report_check_refuses_a_typed_note(client, engine):
    token = TOKEN.search(_check(client.get(REPORT).text)).group(1)
    sent = client.post(
        "/mirror/feedback",
        data={"csrf_token": token, "answer": "wrong", "note": "typed words"},
        follow_redirects=False,
    )
    assert sent.status_code == 400
    assert _stored(engine) == []


# ---------- Gate 2 and 4: "Is this day wrong?" ----------


def test_is_this_day_wrong_has_no_text_box(client):
    forms = _day_forms(client.get(DAYS).text)
    assert forms, "the worst days ask"
    for form in forms:
        assert _typed(form) == [], _typed(form)
        assert "Is this day wrong?" in form
        assert re.search(r'<button[^>]*type="submit"[^>]*>Tell us</button>', form)


def test_one_tap_flags_the_day(client, engine):
    html = client.get(DAYS).text
    day = re.search(r'name="trading_day" value="([\d-]+)"', html).group(1)
    sent = client.post(
        "/mirror/feedback/day",
        data={"trading_day": day, "csrf_token": TOKEN.search(html).group(1)},
        follow_redirects=False,
    )
    assert sent.status_code == 303
    assert _stored(engine) == [(day, "wrong", None)]
    assert "You told us this day looks wrong." in client.get(DAYS).text


def test_is_this_day_wrong_refuses_a_typed_note(client, engine):
    html = client.get(DAYS).text
    day = re.search(r'name="trading_day" value="([\d-]+)"', html).group(1)
    sent = client.post(
        "/mirror/feedback/day",
        data={"trading_day": day, "note": "typed words", "csrf_token": TOKEN.search(html).group(1)},
        follow_redirects=False,
    )
    assert sent.status_code == 400
    assert _stored(engine) == []


# ---------- Gate 3: what was typed before stays ----------


def test_a_note_typed_before_stays(client, engine):
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader)).first()
        imp = sess.scalars(select(m.Import).where(m.Import.trader_id == trader.id)).first()
        FB.record_report_answer(
            sess, trader=trader, import_id=imp.id, answer="wrong", note="NOTE-TYPED-EARLIER"
        )
        sess.commit()
    assert _stored(engine) == [(FB.WHOLE_REPORT, "wrong", "NOTE-TYPED-EARLIER")]
    assert "Recorded. Thank you." in _check(client.get(REPORT).text)
