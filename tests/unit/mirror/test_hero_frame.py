"""TICKET-1238: the hero frame of PR #395 adopted, with what every hero screen still lacked.

The gate, as re-scoped on 18 Dec 2026 and accepted by the founder (comments 18411, 18807):

1. Every hero screen draws the Period and Book choice as one line (the report's own filter bar,
   folded to one line on a phone) and the info button of the report pages (one panel, beside
   the page's label, over its title). Its way back reads "Home" and opens the page with the dial.
2. Every hero screen asks "Does this match your trading?" once, as a chapter page does, and the
   answer is kept against the screen's key: one answer per screen per trader, never changed.
3. The sample report links to every declared hero screen, drawn on the invented trader, with
   every link kept inside /sample and nothing to post.
4. The line under a block that opens its trades says which trades they are; "N trades behind
   this" is gone (the founder's note 46 on that heading: "Behind what?? unclear.").
5. One frame: one template, one route (the sample draws it through its usual wrapper) and one
   declaration (scope_map.HEROES), and no calculation in the frame. The handoff's table lists
   every declared hero screen (its guard is in tests/unit/repo/test_handoff_facts.py).

And the founder's note of 20 Dec: a chapter's hero links are easy to miss at the foot of the
page, so they sit above its story cards, each a card of its own.

The record is the contract fixture (tests/fixtures/mirror_contract/main.json, made up): 40
same-day WIDGETOIL option trades. The four "which trades" lines of the clock screen are typed
here by hand from that record (every one of the 40 is same-day, so each clock block holds all 40)
and from the words proposed for D9 on this ticket, not read back from the templates.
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
from tests.helpers import worlds
from tests.helpers.openers import split

HEROES = [h.key for h in SM.HEROES]
HTMX = {"HX-Request": "true"}
TOKEN = re.compile(r'name="csrf_token" value="([^"]+)"')
TEMPLATES = Path("services/production/api/templates")


def said(html: str) -> str:
    text = re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", " ", html))).strip()
    return re.sub(r" ([,.:;])", r"\1", text)


def main_of(html: str) -> str:
    return html.split("<main", 1)[1].split("</main>", 1)[0]


def hero(client, key: str) -> str:
    r = client.get(SM.hero_href(key))
    assert r.status_code == 200, key
    return r.text


def answer(client, key: str, headers=HTMX, **data):
    token = TOKEN.search(hero(client, key))
    assert token, f"{key}: no form on the screen to take a token from"
    return client.post(
        f"/scope/hero/{key}/feedback",
        data={"csrf_token": token.group(1), **data},
        headers=headers,
        follow_redirects=False,
    )


def kept(engine) -> tuple[list[tuple[str, str]], list[str]]:
    with make_session(engine) as sess:
        return (
            [(f.screen, f.answer) for f in sess.scalars(select(m.HeroFeedback))],
            [r.reason for r in sess.scalars(select(m.HeroFeedbackReason))],
        )


# ---------- gate 1: the Period and Book line, and the info button ----------


@pytest.mark.parametrize("key", HEROES)
def test_every_hero_screen_draws_the_period_and_book_line(client, key):
    main = main_of(hero(client, key))
    assert main.count('<nav class="report-filter"') == 1
    # one line on a phone: the choices fold under the line that says what is chosen
    assert '<summary class="report-filter__summary body-small">' in main
    assert main.index('class="report-filter"') < main.index("<h1")


@pytest.mark.parametrize("key", HEROES)
def test_every_hero_screen_keeps_its_notes_in_its_own_opener_at_its_foot(client, key):
    """The info button over the title is gone (the founder's ruling of 29 Dec 2026): its lines are
    in the screen's "How this page was worked ›" opener, at its foot."""
    main = main_of(hero(client, key))
    assert 'class="page-notes' not in main
    openers, _ = split(main)
    own = [o for o in openers if 'id="how-this-page-was-worked"' in o]
    assert len(own) == 1, f"{key}: {len(own)} page openers"
    assert main.index("<h1") < main.index(own[0]), "at the foot, under the title"
    assert "<script" not in own[0] and " open" not in own[0].split(">", 1)[0]
    what = said(re.search(r'<p class="fx__what[^"]*">(.*?)</p>', own[0], re.S)[1])
    assert what.startswith("Where each figure on this screen comes from."), what
    assert "Every figure here is one its own report page counts" in said(own[0])


def test_the_gross_wording_is_in_the_aha_cards_opener_and_before_charges_opens_it(client):
    """The fixture's file has no charges column: the full sentence once, in the aha card's opener;
    the two words on the screen, opening it (the founder's ruling of 12 Nov 2026)."""
    main = main_of(hero(client, "clock"))
    openers, rest = split(main)
    target = [o for o in openers if 'id="before-charges"' in o]
    assert len(target) == 1 and "fx--aha" in target[0]
    assert said(" ".join(openers)).count("every rupee figure below is gross") == 1
    assert "every rupee figure below is gross" not in said(rest)
    assert '<a class="note-link" href="#before-charges">Before charges</a>' in rest


BACK = re.compile(r'<a class="link link--back" href="([^"]+)">(.*?)</a>')
REACHED_FROM = {  # however the screen was reached: by a link from these pages, or typed in
    "typed in": None,
    "a dial wedge": "/mirror",
    "its chapter's card": "/mirror/chapter/{chapter}",
}


@pytest.mark.parametrize("came", REACHED_FROM)
@pytest.mark.parametrize("key", HEROES)
def test_its_way_back_reads_home_and_opens_the_dial(client, key, came):
    """Gate 1: its way back reads "Home" now the dial is live, and opens the page with the dial,
    whichever page the screen was opened from."""
    page = REACHED_FROM[came]
    headers = {"Referer": page.format(chapter=SM.HERO[key].chapter)} if page else {}
    r = client.get(SM.hero_href(key), headers=headers)
    assert r.status_code == 200, key
    backs = BACK.findall(r.text)
    assert backs == [("/mirror", "‹ Home")], (key, came, backs)


@pytest.mark.parametrize("key", HEROES)
def test_on_the_sample_its_way_back_reads_home_and_opens_the_samples_dial(engine, key):
    visitor = worlds.signed_out()
    r = visitor.get(f"/sample/hero/{key}")
    assert r.status_code == 200, key
    assert BACK.findall(r.text) == [("/sample", "‹ Home")], key
    home = visitor.get("/sample").text
    assert 'class="scope__svg"' in home, "the sample's Home is the page with the dial"


# ---------- gate 2: "Does this match your trading?", once, kept against the screen ----------


@pytest.mark.parametrize("key", HEROES)
def test_every_hero_screen_asks_once(client, key):
    html = hero(client, key)
    assert html.count("Does this match your trading?</h2>") == 1
    assert f'hx-post="/scope/hero/{key}/feedback"' in html
    assert f'action="/scope/hero/{key}/feedback"' in html  # works with JavaScript off
    for value, label in (("accurate", "Accurate"), ("not_sure", "Not sure"), ("wrong", "Wrong")):
        assert f'name="answer" value="{value}">{label}</button>' in html
    rule = html.index('data-hero-part="rule"')
    # just above the place for his rule: the screen ends on "Set this as my rule" (1250)
    assert html.index('id="feedback"') < rule, "above the place for his rule"


def test_the_answer_is_kept_against_the_screens_key_once(client, engine):
    r = answer(client, "clock", answer="accurate")
    assert r.status_code == 200 and "<html" not in r.text
    assert '<p class="feedback__done" role="status">Recorded. Thank you.</p>' in r.text
    answer_again = client.post(
        "/scope/hero/clock/feedback",
        data={"csrf_token": TOKEN.search(hero(client, "behaviour"))[1], "answer": "wrong"},
        headers=HTMX,
    )
    assert answer_again.status_code == 200
    assert kept(engine) == ([("clock", "accurate")], []), "a second tap is not a second vote"
    assert "Recorded. Thank you." in hero(client, "clock")


def test_one_screens_answer_is_not_another_screens_or_a_chapters(client, engine):
    answer(client, "clock", answer="not_sure")
    assert "Recorded. Thank you." not in hero(client, "behaviour")
    assert 'name="answer" value="accurate"' in hero(client, "behaviour")
    chapter = client.get(SM.chapter_href(2)).text
    assert 'name="answer" value="accurate"' in chapter, "chapter 2 still asks for itself"
    with make_session(engine) as sess:
        assert sess.scalars(select(m.ChapterFeedback)).first() is None


def test_after_wrong_one_reason_may_follow(client, engine):
    r = answer(client, "behaviour", answer="wrong")
    assert "If you like, tell us which:" in r.text
    token = TOKEN.search(r.text)[1]
    client.post(
        "/scope/hero/behaviour/feedback",
        data={"csrf_token": token, "reason": "wrong_reading"},
        headers=HTMX,
    )
    assert kept(engine) == ([("behaviour", "wrong")], ["wrong_reading"])


def test_without_javascript_the_post_comes_back_to_the_screen(client, engine):
    r = answer(client, "after-loss", headers={}, answer="accurate")
    assert r.status_code == 303
    assert r.headers["location"] == f"{SM.hero_href('after-loss')}#feedback"
    assert kept(engine) == ([("after-loss", "accurate")], [])


def test_an_undeclared_screen_takes_no_answer(client, engine):
    token = TOKEN.search(hero(client, "clock"))[1]
    r = client.post(
        "/scope/hero/no-such-screen/feedback",
        data={"csrf_token": token, "answer": "accurate"},
        headers=HTMX,
    )
    assert r.status_code == 404
    assert kept(engine) == ([], [])


def test_an_answer_needs_the_form_token(client, engine):
    r = client.post("/scope/hero/clock/feedback", data={"answer": "accurate"}, headers=HTMX)
    assert r.status_code == 403
    assert kept(engine) == ([], [])


# ---------- gate 3: the sample links to every declared hero screen ----------


def test_the_sample_links_to_every_declared_hero_screen(engine):
    v = worlds.signed_out()
    linked = set()
    for c in SM.CHAPTERS:
        page = v.get(f"/sample/chapter/{c.number}").text
        linked |= set(re.findall(r'href="/sample/hero/([\w-]+)"', page))
    assert linked == set(HEROES)


@pytest.mark.parametrize("key", HEROES)
def test_each_hero_screen_opens_on_the_invented_trader(engine, key):
    r = worlds.signed_out().get(f"/sample/hero/{key}")
    assert r.status_code == 200
    main = main_of(r.text)
    assert "Sample trader, invented. These aren&#39;t your trades." in main or (
        "Sample trader, invented. These aren't your trades." in main
    )
    assert SM.HERO[key].screen_title in r.text


@pytest.mark.parametrize("key", HEROES)
def test_the_samples_hero_screen_stays_inside_the_sample_and_posts_nothing(engine, key):
    html = worlds.signed_out().get(f"/sample/hero/{key}").text
    assert 'href="/mirror' not in html and 'href="/scope/' not in html
    assert "<form" not in main_of(html), "nothing to post on /sample"
    assert "Does this match your trading?" not in html
    back = re.search(r'<a class="link link--back" href="([^"]+)">', html)
    assert back and back[1] == "/sample"  # the sample's Home, the page with its dial


def test_every_link_on_the_samples_hero_screens_opens(engine):
    client = worlds.signed_out()
    links = set()
    for key in HEROES:
        html = client.get(f"/sample/hero/{key}").text
        links |= {
            h.split("#", 1)[0]
            for h in re.findall(r'href="(/sample[^"]*)"', unescape(html))
            if h.split("#", 1)[0]
        }
    for link in sorted(links):
        assert client.get(link, follow_redirects=False).status_code == 200, link


# ---------- gate 4: the line under a block says which trades they are ----------

CLOCK_LINES = {
    "by-hour": "40 trades you opened and closed the same day",
    "grid": "40 trades in the grid, by the weekday and hour you opened them",
    "first-30": "40 trades in your first 30 minutes and the rest",
    "overnight": "40 trades held past the day or closed the same day",
}


def behind_lines(html: str) -> list[str]:
    return [said(p) for p in re.findall(r'<p class="body-small hero-behind">(.*?)</p>', html, re.S)]


@pytest.mark.parametrize("key", HEROES)
def test_no_hero_screen_says_behind_this(client, key):
    assert "behind this" not in said(hero(client, key))


@pytest.mark.parametrize("key", HEROES)
def test_each_line_that_opens_trades_says_which_they_are(client, key):
    lines = behind_lines(hero(client, key))
    assert lines, key
    for line in lines:
        m_ = re.fullmatch(r"[\d,]+ (trades?|lots?|orders?) (.{12,})", line)
        assert m_, line
    assert len(set(lines)) == len(lines), "two blocks, two different sets of trades"


def test_the_clock_screens_lines_name_their_trades(client):
    html = hero(client, "clock")
    for block, line in CLOCK_LINES.items():
        at = html.index(f'data-hero-block="{block}"')
        nxt = html.find("data-hero-block=", at + 1)
        part = html[at : nxt if nxt > 0 else len(html)]
        assert behind_lines(part) == [line], block


def test_the_number_still_opens_the_trades(client):
    html = hero(client, "clock")
    for p in re.findall(r'<p class="body-small hero-behind">(.*?)</p>', html, re.S):
        assert re.search(r'<a [^>]*href="/mirror/fact/[\w-]+/trades', p), p


# ---------- gate 5: one frame, one route, one declaration, no calculation ----------


def test_one_template_draws_a_hero_screen():
    pages = [
        p.relative_to(TEMPLATES).as_posix()
        for p in (TEMPLATES / "scope" / "hero").rglob("*.html")
        if "{% extends" in p.read_text(encoding="utf-8")
    ]
    assert pages == ["scope/hero/frame.html"]


def test_one_route_draws_it_and_the_sample_wraps_that_one():
    import importlib

    paths = set()
    for source in sorted(Path("services/production/api").glob("routes_*.py")):
        module = importlib.import_module(f"services.production.api.{source.stem}")
        for r in getattr(getattr(module, "router", None), "routes", []):
            if "/hero" in getattr(r, "path", ""):
                paths.add((r.path, tuple(sorted(r.methods))))
    assert paths == {
        ("/scope/hero/{key}", ("GET",)),
        ("/scope/hero/{key}/feedback", ("POST",)),
        ("/sample/hero/{key}", ("GET",)),
    }
    sample = Path("services/production/api/routes_sample.py").read_text(encoding="utf-8")
    assert "routes_hero.hero_screen(request, key)" in sample


def test_the_frame_holds_no_calculation():
    frame = (TEMPLATES / "scope" / "hero" / "frame.html").read_text(encoding="utf-8")
    for expr in re.findall(r"\{[{%](.*?)[%}]\}", frame, re.S):
        code = re.sub(r"(\"[^\"]*\"|'[^']*')", "", expr)  # its words are not arithmetic
        assert not re.search(r"\s[-+*/%]\s|\|\s*(sum|round|abs)\b", code), expr


def test_the_screens_are_declared_once():
    assert len(HEROES) == len(set(HEROES))
    assert set(SM.HERO) == set(HEROES)
    assert {h.key for n in (1, 2, 3, 4) for h in SM.heroes_in(n)} == set(HEROES)


# ---------- the founder's note of 20 Dec: the chapter's hero links are easy to find ----------


@pytest.mark.parametrize("n", sorted({h.chapter for h in SM.HEROES}))
def test_a_chapters_hero_links_sit_above_its_story_cards_as_cards(client, n):
    html = client.get(SM.chapter_href(n)).text
    nav = re.search(r'<nav class="chapter__heroes"[^>]*>(.*?)</nav>', html, re.S)
    assert nav, n
    assert html.index('class="chapter__heroes"') < html.index('class="story-list"')
    cards = re.findall(r'<a class="hero-link" href="([^"]+)">(.*?)</a>', nav[1], re.S)
    assert [href for href, _ in cards] == [SM.hero_href(h.key) for h in SM.heroes_in(n)]
    assert [said(words) for _, words in cards] == [h.title for h in SM.heroes_in(n)]
