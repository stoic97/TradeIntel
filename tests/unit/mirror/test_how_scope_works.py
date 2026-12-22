"""TICKET-1357: Home's "Guide me" opens with one card, "How Scope works": four short steps, each
pointing at the place on Home it names.

The words are typed here from the ticket's gate and the PR's D9 list, not read back from
scope_map.py. Home gets no new card, banner or page: the guide is the hidden tour of 1296 (#431),
and on Home it opens only when he taps Guide me, never by itself.
"""

from __future__ import annotations

import re
from datetime import date, timedelta
from html import unescape
from html.parser import HTMLParser
from pathlib import Path

import pytest
from sqlalchemy import select

from services.production.api import scope_map as S
from services.production.api import week_card as W
from services.production.db import models as m
from services.production.db.session import make_session
from services.production.mirror import loader
from tests.helpers.no_claims import CLAIM_PATTERNS, NEVER_USED, verdict_words_in

ROOT = Path(__file__).resolve().parents[3]
TOUR_JS = ROOT / "services/production/api/static/js/tour.js"

# --- the words, typed from the gate (D9 on the ticket) -------------------------------------
TITLE = "How Scope works"
TEXT = "Four steps. Tap one to see where it is on Home."
# Ruled on 1364 (comment 18928, D9 signed there): the four steps' words, and each step's place
# with the place that holds it when that is not on Home.
WORDS = (
    "After each session, your trades come in: sync your broker, or upload a file.",
    "Read your edge, then tap Why?",
    "Check your rules: tap Your rules.",
    "On Sunday, see your week: tap Your week.",
)
PLACES = (
    ("#how", "#how"),  # Account progress, always there
    (".hs-find", "#how"),  # the Your edge chip, or Account progress
    ('.hm-focus a[href="/rules"]', '.bottom-nav a[href="/rules"]'),  # Your rules ›, or the nav's
    (".hn-week__link", ".hn-recent"),  # Your week ›, or the Recently row
)
STEPS = tuple((place, said) for (place, _), said in zip(PLACES, WORDS, strict=True))


class _Tour(HTMLParser):
    """The Guide me button, the tour's root and its cards, as the page has them."""

    def __init__(self) -> None:
        super().__init__()
        self.button: dict | None = None
        self.root: dict | None = None
        self.cards: list[dict] = []
        self._in: list[str] = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if "data-tour-open" in a:
            self.button = a
        if "data-tour" in a:
            self.root = a
        if "data-tour-card" in a:
            self.cards.append({**a, "text": ""})
            self._in.append("card")
        elif self._in:
            self._in.append(tag)

    def handle_endtag(self, tag):
        if self._in:
            self._in.pop()

    def handle_data(self, data):
        if self._in and self.cards:
            self.cards[-1]["text"] += data


STEP = re.compile(r'<button[^>]*\bdata-tour-step="([^"]*)"[^>]*>(.*?)</button>', re.S)


def steps_of(html: str) -> list[tuple[str, str]]:
    """Each step of the guide's first card: the place it points at, and its words."""
    first = html[html.index("data-tour-card") :]
    first = first[: first.index("data-tour-action")]
    return [(unescape(t), words(w)) for t, w in STEP.findall(first)]


def tour_of(html: str) -> _Tour:
    parsed = _Tour()
    parsed.feed(html)
    return parsed


def words(text: str) -> str:
    return re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", " ", text))).strip()


def _trips(engine):
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader).order_by(m.Trader.id)).first()
        trips, _ = loader.load_for(sess, trader)
        return trips


def _a_sunday_after_his_last_week(trips) -> date:
    last = max(t.exit_ts.date() for t in trips)
    return last - timedelta(days=last.weekday()) + timedelta(days=6)


def _home(client, engine, monkeypatch) -> str:
    """Home on the Sunday after his last week, so the Your week card is on it."""
    sunday = _a_sunday_after_his_last_week(_trips(engine))
    monkeypatch.setattr(W, "today", lambda: sunday)
    return client.get("/").text


# ---------- gate 1: the first card is "How Scope works", four steps, each at its place ----------


def test_homes_guide_is_declared_once_in_scope_map_and_opens_with_how_scope_works():
    tour = S.home_tour()
    first = tour[0]
    assert (first.title, first.text) == (TITLE, TEXT)
    assert [(s.target, s.text) for s in first.steps] == list(STEPS)


def test_home_carries_the_button_and_the_card_with_its_four_steps(client, engine, monkeypatch):
    html = _home(client, engine, monkeypatch)
    tour = tour_of(html)
    assert tour.button is not None and "Guide me" in words(html)
    assert tour.root is not None and tour.root.get("data-tour") == "home"
    first = tour.cards[0]
    said = words(first["text"])
    assert TITLE in said and TEXT in said
    steps = steps_of(html)
    assert [t for _, t in steps] == list(WORDS)
    for (target, _), places in zip(steps, PLACES, strict=True):
        assert target in places, target


@pytest.mark.parametrize("shown", [(e, f, w) for e in (1, 0) for f in (1, 0) for w in (1, 0)])
def test_each_step_falls_back_to_the_place_that_holds_it(shown):
    edge, focus, week = map(bool, shown)
    steps = S.home_tour(edge=edge, focus=focus, week=week)[0].steps
    assert [s.text for s in steps] == list(WORDS)
    assert [s.target for s in steps] == [
        PLACES[0][0],
        PLACES[1][0 if edge else 1],
        PLACES[2][0 if focus else 1],
        PLACES[3][0 if week else 1],
    ]


def test_without_the_edge_focus_or_week_home_lights_each_steps_fallback(
    client, engine, monkeypatch
):
    """No Your edge chip, no focus card and no Your week link on this Home: every step still
    lights a place that is on it."""
    from services.production.api import home_habits as HH
    from services.production.api import home_progress as HP
    from services.production.api import home_recent as HR

    monkeypatch.setattr(HP, "finding", lambda card: None)
    monkeypatch.setattr(HR, "week_href", lambda week: None)
    real = HH.home_context

    def no_focus(*args):
        hm = real(*args)
        return hm | {"focus": None, "focus_opts": []}

    monkeypatch.setattr(HH, "home_context", no_focus)
    html = client.get("/").text
    assert "hs-find" not in html and 'id="hm-focus"' not in html and "hn-week__link" not in html
    assert [t for t, _ in steps_of(html)] == [fallback for _, fallback in PLACES]
    for target, _ in steps_of(html):
        _assert_on_home(html, target)


def _element(html: str, name: str) -> str:
    """The first element whose class names ``name``, to its own closing tag (nesting counted)."""
    start = re.search(rf'<(\w+) class="[^"]*\b{re.escape(name)}\b', html)
    assert start is not None, name
    tag, depth = start.group(1), 0
    for found in re.finditer(rf"<(/?){tag}\b", html[start.start() :]):
        depth += -1 if found.group(1) else 1
        if depth == 0:
            return html[start.start() : start.start() + found.end()]
    return html[start.start() :]


def _assert_on_home(html: str, target: str) -> None:
    """The place a step lights is on the page: its class or id, and a link inside it."""
    if target.startswith("#"):
        assert f'id="{target[1:]}"' in html, target
        return
    name, _, inside = target.lstrip(".").partition(" ")
    assert re.search(rf'class="[^"]*\b{re.escape(name)}\b', html), target
    if inside:  # a link inside that place: Your focus's or the nav's "Your rules"
        href = re.search(r'href="([^"]+)"', inside).group(1)
        assert f'href="{href}"' in _element(html, name), target


def test_each_step_points_at_a_place_that_is_on_home(client, engine, monkeypatch):
    html = _home(client, engine, monkeypatch)
    for target, _ in steps_of(html):
        _assert_on_home(html, target)
    # Trades come in at the top row's Upload new trades: it opens the page that syncs a broker or
    # takes a file.
    row = re.search(r'<div class="hs-actions">(.*?)</div>\s*</div>', html, re.S)
    assert row is not None and 'href="/connect">Upload new trades' in row.group(1)


def test_on_sunday_your_week_is_on_home(client, engine, monkeypatch):
    """The fourth step's words claim a behaviour: walk the route on a Sunday and see it. The
    week card left Home; "Your week ›" opens the week just closed."""
    html = _home(client, engine, monkeypatch)
    assert re.search(
        r'<p class="hn-week"><a class="link hn-week__link" href="[^"]+">Your week ›</a>', html
    )


def test_the_script_lets_a_step_light_its_place():
    js = TOUR_JS.read_text(encoding="utf-8")
    assert "data-tour-step" in js
    assert "data-tour-auto" in js


# ---------- gate 2: no new card, banner or page; it opens only when he taps Guide me ----------


def test_the_guide_is_hidden_and_never_opens_by_itself_on_home(client, engine, monkeypatch):
    html = _home(client, engine, monkeypatch)
    tour = tour_of(html)
    assert "hidden" in tour.button
    assert "hidden" in tour.root
    assert all("hidden" in card for card in tour.cards)
    assert tour.root.get("data-tour-auto") == "off"


def test_the_words_are_only_inside_the_hidden_guide(client, engine, monkeypatch):
    html = _home(client, engine, monkeypatch)
    assert html.count(TITLE) == 1
    assert html.index(TITLE) > html.index("data-tour=")


def test_the_script_is_loaded_on_home(client, engine, monkeypatch):
    html = _home(client, engine, monkeypatch)
    assert re.search(r'<script src="/static/js/tour\.js\?v=[0-9a-f]{10}" defer></script>', html)


def test_report_pages_still_open_their_own_guide_by_themselves(client):
    html = client.get(S.fact_href("worst-days", lens=False)).text
    tour = tour_of(html)
    assert tour.root is not None and tour.root.get("data-tour-auto") is None


# ---------- gate 3: no score, advice or claim; the steps only say where things are ----------


def test_no_step_holds_a_figure_a_never_used_word_a_verdict_or_a_claim():
    first = S.home_tour()[0]
    for said in (first.title, first.text, *(s.text for s in first.steps)):
        assert not re.search(r"\d", said), said
        # "your edge" is signed for step 2 (1364, comment 18928), as for Account progress's chip
        # (no_claims.SIGNED_PHRASES); "edge" anywhere else stays refused.
        low = said.lower().replace("read your edge,", "read ,")
        for word in NEVER_USED:
            assert not re.search(rf"\b{re.escape(word)}\b", low), (word, said)
        for pattern, why in CLAIM_PATTERNS:
            assert not re.search(pattern, low), (why, said)
        assert verdict_words_in(said) == [], said
