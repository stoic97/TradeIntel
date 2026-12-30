"""TICKET-1296: "Guide me" on each report page, a short tour that points at what the page shows.

The words are typed from the D9 request on the ticket (comment 18567, signed by rikk in comment
18568), not read back from scope_map.py. The tour opens by itself on his first visit to a page only
(kept in the browser's local storage, no new table), opens again from the button, and Close, Next
and Esc always work. With JavaScript off the button is hidden and the page reads as it did.
"""

from __future__ import annotations

import re
from html import unescape
from html.parser import HTMLParser
from pathlib import Path

import pytest

from services.production.api import scope_map as S
from tests.helpers.no_claims import CLAIM_PATTERNS, NEVER_USED

ROOT = Path(__file__).resolve().parents[3]
TOUR_JS = ROOT / "services/production/api/static/js/tour.js"
TOUR_CSS = ROOT / "services/production/api/static/css/pages/tour.css"

# --- the words, typed from comment 18567 (D9-signed by rikk, comment 18568) ------------------
BUTTON = "Guide me"
CARDS = (
    (None, "What this page shows, counted trade by trade from the file."),
    ("Under the title", "The figures, and the lines that say what each one counts."),
    (
        # The Notes button is gone (29 Dec 2026): the card points at the figure's opener. New
        # words, for D9.
        "How it was counted",
        "Tap How it's worked under the figure to read how this page was counted. Which file it "
        "came from is at the page's foot.",
    ),
    ("The trades behind this", "Every trade behind these figures is listed here."),
)
CONTROLS = ("Next", "Close", "Done")
PAGES = [f.key for c in S.CHAPTERS for f in c.facts]


class _Tour(HTMLParser):
    """The Guide me button, the tour's root and its cards, as the page has them."""

    def __init__(self) -> None:
        super().__init__()
        self.button: dict | None = None
        self.root: dict | None = None
        self.cards: list[dict] = []
        self._in: list[str] = []
        self._text: list[str] = []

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


def tour_of(html: str) -> _Tour:
    parsed = _Tour()
    parsed.feed(html)
    return parsed


def words(text: str) -> str:
    return re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", " ", text))).strip()


# ---------- gate 1: each report page has a button and a tour of 3 or 4 cards ----------


@pytest.mark.parametrize("key", PAGES)
def test_every_report_page_declares_its_tour_once_in_scope_map(key):
    tour = S.tour(key)
    assert 3 <= len(tour) <= 4
    title = S.FACTS[key].title
    assert [(c.title, c.text) for c in tour] == [
        (title if t is None else t, text) for t, text in CARDS
    ]
    for card in tour:
        assert card.target.startswith("."), card.target


@pytest.mark.parametrize("key", ["worst-days", "clock", "not-told"])
def test_the_page_carries_the_button_and_its_cards_in_order(client, key):
    html = client.get(S.fact_href(key, lens=False)).text
    tour = tour_of(html)
    assert tour.button is not None and BUTTON in words(html)
    assert tour.root is not None and tour.root.get("data-tour") == key
    assert len(tour.cards) == len(S.tour(key))
    for n, (card, declared) in enumerate(zip(tour.cards, S.tour(key), strict=True), start=1):
        said = words(card["text"])
        assert card["data-tour-target"] == declared.target
        assert declared.title in said and declared.text in said
        assert f"{n} of {len(tour.cards)}" in said
    last = words(tour.cards[-1]["text"])
    assert "Done" in last and "Next" not in last
    assert "Next" in words(tour.cards[0]["text"])


def test_each_cards_part_is_on_a_page_with_trades(client):
    html = client.get(S.fact_href("worst-days", lens=False)).text
    for card in S.tour("worst-days"):
        name = card.target.lstrip(".")
        assert re.search(rf'class="[^"]*\b{re.escape(name)}\b', html), card.target


# ---------- gate 2: first visit only, then from the button; Close, Next and Esc ----------


def test_the_script_is_loaded_on_the_fact_page(client):
    html = client.get(S.fact_href("worst-days", lens=False)).text
    assert re.search(r'<script src="/static/js/tour\.js\?v=[0-9a-f]{10}" defer></script>', html)


def test_the_script_opens_by_itself_once_and_answers_close_next_and_esc():
    js = TOUR_JS.read_text(encoding="utf-8")
    assert "localStorage" in js and "scope-tour-seen:" in js
    assert '"Escape"' in js
    for action in ('"next"', '"close"'):
        assert action in js
    assert 'removeAttribute("hidden")' in js or ".hidden = false" in js
    # It never posts anything: the seen mark stays in his browser.
    for sent in ("fetch(", "XMLHttpRequest", "sendBeacon", "htmx.ajax"):
        assert sent not in js


# ---------- gate 4: with JavaScript off the button is hidden and the page reads as it did ----------


def test_the_button_and_the_tour_are_hidden_until_the_script_runs(client):
    html = client.get(S.fact_href("worst-days", lens=False)).text
    tour = tour_of(html)
    assert "hidden" in tour.button
    assert "hidden" in tour.root
    assert all("hidden" in card for card in tour.cards)


def test_the_tour_sits_after_the_report_so_the_page_reads_as_before(client):
    html = client.get(S.fact_href("worst-days", lens=False)).text
    assert html.index("data-tour=") > html.index('id="evidence-title"')


# ---------- gate 5: no card holds a figure, a verdict or a cause ----------


@pytest.mark.parametrize("key", PAGES)
def test_no_card_holds_a_figure_a_never_used_word_or_a_claim(key):
    for card in S.tour(key):
        said = f"{card.title}. {card.text}"
        assert not re.search(r"\d", said), said
        low = said.lower()
        for word in NEVER_USED:
            assert not re.search(rf"\b{re.escape(word)}\b", low), (word, said)
        for pattern, why in CLAIM_PATTERNS:
            assert not re.search(pattern, low), (why, said)


def test_the_counter_goes_through_figure():
    """Every number a trader reads goes through Figure; test_figures checks the page itself."""
    tour = (ROOT / "services/production/api/templates/scope/_tour.html").read_text(encoding="utf-8")
    count = re.search(r'class="tour__count"[^>]*>(.*?)</p>', tour, re.S)
    assert count is not None
    assert count.group(1).count("Figure(") == 2


# ---------- the phone: its own stylesheet, a sheet at the foot that keeps the part in view ----------


def test_the_tour_has_its_own_page_stylesheet():
    css = TOUR_CSS.read_text(encoding="utf-8")
    assert ".tour" in css and "position: fixed" in css
    assert "tour-lit" in css
