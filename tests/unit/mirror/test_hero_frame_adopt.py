"""TICKET-1238: adopt the hero frame of PR #395, and add what every hero screen still lacks.

The gate (approved 18 Dec 2026, comment 18411), line by line:
  1. every hero screen draws the Period and Book choice as one line and the info button;
  2. each asks "Does this match your trading?" once, and the answer is kept against its key;
  3. the sample report links to every declared hero screen;
  4. the line under a block that opens its trades says which trades they are;
  5. one template, one route, one declaration; no calculation in the frame.

The record is the contract fixture (tests/fixtures/mirror_contract/main.json, made up): 40
trades, one book, so a block that counts every trade reads "40 trades". The by-hour block of the
clock screen counts 14 + 21 + 4 + 1 = 40 trades by the hour each opened (test_hero_clock.py,
worked by hand from the JSON).

New words, pending D9 (listed on the ticket): "counted in" (line 4).
"""

from __future__ import annotations

import re
from html import unescape
from pathlib import Path

import pytest
from sqlalchemy import select

from services.production.api import scope_map as SM
from services.production.db import models as m
from services.production.db.session import make_session

KEYS = [h.key for h in SM.HEROES]
API = Path(__file__).resolve().parents[3] / "services" / "production" / "api"
TOKEN = re.compile(r'name="csrf_token" value="([^"]+)"')
HTMX = {"HX-Request": "true"}


def text(html: str) -> str:
    said = re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", " ", html))).strip()
    return re.sub(r" ([,.:])", r"\1", said)


def hero(client, key: str, prefix: str = "/scope/hero") -> str:
    r = client.get(f"{prefix}/{key}")
    assert r.status_code == 200, (key, r.status_code)
    return r.text


def token(client, key: str) -> str:
    found = TOKEN.search(hero(client, key))
    assert found, f"{key} asks nothing, so there is no form to take a token from"
    return found.group(1)


def answer(client, key: str, headers=HTMX, **data):
    return client.post(
        f"/scope/hero/{key}/feedback",
        data={"csrf_token": token(client, key), **data},
        headers=headers,
        follow_redirects=False,
    )


def kept(engine) -> list[tuple[str, str]]:
    model = getattr(m, "HeroFeedback", None)
    assert model is not None, "models has no HeroFeedback: nothing keeps an answer by screen"
    with make_session(engine) as sess:
        return [(r.hero, r.answer) for r in sess.scalars(select(model))]


# ---------- line 1: the Period and Book choice, and the info button ----------


@pytest.mark.parametrize("key", KEYS)
def test_every_hero_draws_the_period_and_book_choice_as_one_line(client, key):
    html = hero(client, key)
    assert html.count('class="report-filter__summary') == 1  # the phone's one line
    assert 'class="label label--plain">Period</span>' in html
    assert 'class="label label--plain">Book</span>' in html
    # a choice comes back to this screen, not to the report's home
    assert f"next=%2Fscope%2Fhero%2F{key}" in html


@pytest.mark.parametrize("key", KEYS)
def test_every_hero_has_the_one_info_button(client, key):
    html = hero(client, key)
    assert html.count('<details class="page-notes">') == 1
    assert html.count('class="page-notes__button"') == 1
    panel = re.search(r'<details class="page-notes">.*?</details>\s*</div>', html, re.DOTALL)
    assert panel and "What the five marks mean" in panel.group(0)


@pytest.mark.parametrize("key", KEYS)
def test_the_way_back_is_the_chapter_page_until_the_dial_is_live(client, key):
    html = hero(client, key)
    chapter = SM.chapter(SM.HERO[key].chapter)
    back = re.search(r'<a class="link link--back" href="([^"]+)">‹ ([^<]+)</a>', html)
    assert back and back.groups() == (SM.chapter_href(chapter.number), chapter.name)


# ---------- line 2: "Does this match your trading?", kept against the screen's key ----------


@pytest.mark.parametrize("key", KEYS)
def test_every_hero_asks_once(client, key):
    html = hero(client, key)
    assert html.count('<h2 class="feedback__question">Does this match your trading?</h2>') == 1
    assert f'hx-post="/scope/hero/{key}/feedback"' in html
    for value, label in (("accurate", "Accurate"), ("not_sure", "Not sure"), ("wrong", "Wrong")):
        assert f'name="answer" value="{value}">{label}</button>' in html


def test_an_answer_is_kept_against_the_screens_key_and_asks_no_other(client, engine):
    r = answer(client, "clock", answer="accurate")
    assert r.status_code == 200
    assert '<p class="feedback__done" role="status">Recorded. Thank you.</p>' in r.text
    assert "<html" not in r.text  # the row alone, for htmx to swap in
    assert kept(engine) == [("clock", "accurate")]
    assert "Recorded. Thank you." in hero(client, "clock")
    assert "Does this match your trading?" in hero(client, "behaviour")  # still asks there


def test_the_first_answer_stands(client, engine):
    answer(client, "clock", answer="accurate")
    # the form is gone once answered, so a second post carries a token read from another screen
    again = client.post(
        "/scope/hero/clock/feedback",
        data={"csrf_token": token(client, "behaviour"), "answer": "wrong"},
        headers=HTMX,
        follow_redirects=False,
    )
    assert again.status_code == 200  # as a chapter does: the state comes back as it stands
    assert "Recorded. Thank you." in again.text
    assert kept(engine) == [("clock", "accurate")]


def test_wrong_asks_why_once_and_keeps_the_reason(client, engine):
    r = answer(client, "clock", answer="wrong")
    assert "If you like, tell us which:" in r.text
    r = answer(client, "clock", reason="wrong_facts")
    assert "Recorded. Thank you." in r.text
    with make_session(engine) as sess:
        model = m.HeroFeedbackReason
        assert [x.reason for x in sess.scalars(select(model))] == ["wrong_facts"]


def test_a_reason_is_not_asked_after_accurate(client, engine):
    answer(client, "clock", answer="accurate")
    r = client.post(
        "/scope/hero/clock/feedback",
        data={"csrf_token": token(client, "behaviour"), "reason": "wrong_facts"},
        headers=HTMX,
        follow_redirects=False,
    )
    assert r.status_code == 200  # as a chapter does: nothing changes, the state comes back
    with make_session(engine) as sess:
        assert list(sess.scalars(select(m.HeroFeedbackReason))) == []


def test_without_script_the_post_comes_back_to_the_screen(client):
    r = answer(client, "clock", headers={}, answer="accurate")
    assert r.status_code == 303
    assert r.headers["location"] == "/scope/hero/clock#feedback"


def test_a_screen_that_is_not_declared_is_not_asked(client):
    assert answer(client, "clock", answer="accurate").status_code == 200
    r = client.post(
        "/scope/hero/no-such-screen/feedback",
        data={"csrf_token": token(client, "behaviour"), "answer": "accurate"},
        headers=HTMX,
    )
    assert r.status_code == 404


def test_a_post_without_the_pages_token_is_refused(client, engine):
    r = client.post("/scope/hero/clock/feedback", data={"answer": "accurate"}, headers=HTMX)
    assert r.status_code == 403
    assert kept(engine) == []


# ---------- line 3: the sample links to every hero screen ----------


@pytest.mark.parametrize("key", KEYS)
def test_a_sample_hero_screen_opens_for_anyone(engine, key):
    from fastapi.testclient import TestClient

    from services.production.api.app import create_app

    visitor = TestClient(create_app())
    r = visitor.get(f"/sample/hero/{key}", follow_redirects=False)
    assert r.status_code == 200, key
    html = r.text
    assert SM.HERO[key].screen_title in html
    # read-only and nobody's: nothing to answer, nothing to choose, no form, no way into /scope
    assert 'class="feedback"' not in html
    assert "report-filter" not in html
    assert "<form" not in html
    assert 'href="/scope/hero/' not in html
    assert 'href="/mirror' not in html  # every link stays inside /sample
    assert html.count('class="page-notes__button"') == 1  # the info button is there too
    back = re.search(r'<a class="link link--back" href="([^"]+)"', html).group(1)
    assert back == f"/sample/chapter/{SM.HERO[key].chapter}"


def test_an_undeclared_sample_hero_is_not_found(engine):
    from fastapi.testclient import TestClient

    from services.production.api.app import create_app

    assert TestClient(create_app()).get("/sample/hero/no-such-screen").status_code == 404


def test_the_sample_chapters_link_to_every_declared_hero(engine):
    from fastapi.testclient import TestClient

    from services.production.api.app import create_app

    visitor = TestClient(create_app())
    linked = []
    for c in SM.CHAPTERS:
        html = visitor.get(f"/sample/chapter/{c.number}").text
        linked += re.findall(r'href="(/sample/hero/[\w-]+)"', html)
        assert 'href="/scope/hero/' not in html
    assert sorted(linked) == sorted(f"/sample/hero/{k}" for k in KEYS)


# ---------- line 4: the line under a block that opens its trades says which ----------


@pytest.mark.parametrize("key", KEYS)
def test_no_hero_says_behind_this(client, key):
    assert "behind this" not in text(hero(client, key))


def test_the_clock_blocks_say_which_trades_they_open(client):
    html = hero(client, "clock")
    said = text(html)
    assert "40 trades counted in “Result by the hour you opened”" in said
    assert "counted in “When you trade”" in said
    line = re.search(r'<p class="body-small hero-behind">.*?</p>', html, re.DOTALL).group(0)
    assert re.search(r'<a [^>]*href="/mirror/fact/clock/trades', line), (
        line
    )  # the count still opens them


# ---------- line 5: one frame ----------


def test_one_template_one_route_one_declaration():
    frames = sorted(p.name for p in (API / "templates" / "scope" / "hero").glob("frame*.html"))
    assert frames == ["frame.html"]
    drawn = [
        p.name
        for p in API.glob("*.py")
        if re.search(r'page\(\s*request,\s*"scope/hero/frame.html"', p.read_text("utf-8"))
    ]
    assert drawn == ["routes_hero.py"]
    declared = [
        p.name for p in API.glob("*.py") if re.search(r"^HEROES\b", p.read_text("utf-8"), re.M)
    ]
    assert declared == ["scope_map.py"]
    sample = (API / "routes_sample.py").read_text("utf-8")
    assert "routes_hero.hero_screen" in sample  # the sample asks the one route; it draws none


def test_the_frame_holds_no_calculation():
    for name in ("frame.html", "_forms.html"):
        src = (API / "templates" / "scope" / "hero" / name).read_text("utf-8")
        assert not re.search(r"\|\s*(sum|round|float|int|min|max)\b|\bsum\(", src), name
