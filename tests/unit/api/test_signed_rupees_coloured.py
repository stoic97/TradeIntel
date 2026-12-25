"""TICKET-1344: every signed rupee is red or green, the sentence's amounts are coloured by lost
or made, a one-instrument book names it, and the sample's panel starts level.

rikk's ruling of 19 Dec 2026, reading /sample: "any + or - we are showing should appear in red,
green". It reverses TICKET-1223's "never coloured" for a thin book's figure only: its bar stays
hatched and its note stays. Read on the sample report, whose trades are invented; each check
reads the page's own figure and asks only that its colour follows its sign or its word.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from tests.helpers import worlds
from tests.helpers.read_again import words

BOOK_ROW = r'<li class="books-chart__row" data-book="([^"]+)" data-state="([^"]+)">(.*?)</li>'


@pytest.fixture()
def sample() -> str:
    return worlds.signed_out().get("/sample").text


def books(page: str) -> dict[str, tuple[str, str]]:
    return {name: (state, html) for name, state, html in re.findall(BOOK_ROW, page, re.DOTALL)}


def test_every_book_figure_takes_its_signs_colour_a_thin_book_included(sample):
    rows = books(sample)
    assert any(state == "thin" for state, _ in rows.values()), "the sample has a thin book"
    for name, (state, html) in rows.items():
        result = re.search(
            r'class="books-chart__result num num--(\w+)">(.*?)</span>', html, re.DOTALL
        )
        assert result, name
        tone, said = result.group(1), words(result.group(2))
        want = "loss" if said.startswith("−") else "gain" if said.startswith("+") else "plain"
        assert tone == want, (name, state, said, tone)
        if state == "thin":  # the bar still says too few trades for a win rate
            fill = re.search(r"<rect[^>]*books-chart__fill[^>]*>", html).group(0)
            assert "chart__hatch" in fill and "--gain" not in fill and "--loss" not in fill


def test_the_sentence_colours_lost_red_and_made_back_green(sample):
    sentence = sample.split('<h1 class="title fact__title home__verdict">', 1)[1].split("</h1>", 1)[0]
    lost = re.search(r'lost <span class="num num--(\w+)">', sentence)
    back = re.search(r'made back <span class="num num--(\w+)">', sentence)
    assert lost and lost.group(1) == "loss", sentence
    assert back and back.group(1) == "gain", sentence
    assert "−" not in words(sentence) and "+" not in words(sentence)  # the words carry the sign


def test_a_book_of_one_instrument_names_it_and_an_option_book_does_not(sample):
    sentence = words(sample.split('<h1 class="title fact__title home__verdict">', 1)[1].split("</h1>", 1)[0])
    symbol = re.search(r"\. ([A-Z][A-Z0-9&-]+), held", sentence).group(1)
    rows = books(sample)
    stocks = rows["Stocks and ETFs"][1]
    assert f'<span class="books-chart__only">· {symbol}</span>' in stocks
    for name, (_state, html) in rows.items():
        if name.endswith("options"):
            assert "books-chart__only" not in html, name


def test_with_no_nav_bar_the_panel_starts_level_with_its_column():
    path = Path("services/production/api/static/css/pages/report-stage.css")
    css = path.read_text() if path.exists() else ""
    rule = ".screen:has(> .stage:not(.stage--door)):not(:has(> .bottom-nav)) > .stage"
    assert re.search(re.escape(rule) + r" \{ top: var\(--space-8\); \}", css), css
