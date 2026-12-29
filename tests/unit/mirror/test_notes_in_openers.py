"""A report page's Notes panel is gone: every line it held is in a "How it's worked ›" opener.

The gate as amended on the ticket (comment 19455, decisions 1, 2, 6). Each line of the old panel
goes into the opener of the figure it explains: how the figure was counted, the finding's five
marks and the before-charges sentence into the opener under the figure; what the page's marks
mean, the file and version it came from and the pages reached only from here into the page's own
"How this page was worked ›" opener at its foot. One opener per card. What a figure rests on, the
step a finding has reached and a fact's state stay on the page, outside every opener.

The lines below are typed from the pages as they stood on main (3e2120d9), inside the old panel,
not read from the templates. The record is the contract fixture (made up), with no charges column.
"""

from __future__ import annotations

import re

import pytest

from services.production.api import scope_map as S
from tests.helpers.openers import main_of, said, split

CHAPTERS = [f"/mirror/chapter/{c.number}" for c in S.CHAPTERS]
FACTS = [f"/mirror/fact/{f.key}" for c in S.CHAPTERS for f in c.facts]
HEROES = [S.hero_href(h.key) for h in S.HEROES]
REPORT = CHAPTERS + FACTS
WITH_NOTES = REPORT + HEROES
"""Every page that had a Notes panel on main."""

# How a page was counted (the old panel's line 11)
HOW = {
    "size": "These are trades you opened once an earlier trade that day had closed, on options and "
    "futures, each at its lots.",
    "back-in": "Each trade here opened once an earlier trade that day had closed, and is set against "
    "the last of those to close: after a loss, or after a win or a flat trade. A trade still open "
    "when the next one started is not the one before it.",
    "same-way": "Each trade is paired with the last trade that closed before it on the same day. "
    "Pairs after a flat trade are left out. A bought call and a sold put gain when the underlying "
    "rises; a bought put and a sold call gain when it falls.",
    "next-day": "Your days are the days you closed trades on.",
}
# The five marks in words (line 7)
WORDS = (
    "What the five marks mean",
    "Seen — it appears in your file.",
    "Would you have known? — it still holds when picked using only earlier trades.",
    "Set as a rule — you set it as a rule, by tapping, dated, before it was tested on anything new.",
)
PROVENANCE = (
    "Computed from import 1 by Scope version fixturesha, reading 40 rows. Every figure above can "
    "be reproduced from your file and these versions."
)
GROSS = "Your export has no charges column, so every rupee figure below is gross"
EVERY_FIGURE_HERE = (
    "Every figure here is one its own report page counts, for the same period and book."
)

READ: dict[str, str] = {}
"""Each page as first read: the record never changes here, so a page is rendered once a process."""


def page_of(client, url: str) -> str:
    if url not in READ:
        response = client.get(url)
        assert response.status_code == 200, url
        READ[url] = response.text
    return READ[url]


def parts(client, url: str) -> tuple[list[str], str]:
    return split(main_of(page_of(client, url)))


def page_opener(openers: list[str]) -> str:
    own = [o for o in openers if 'id="how-this-page-was-worked"' in o]
    assert len(own) == 1, f"{len(own)} page openers"
    return own[0]


def figure_openers(openers: list[str]) -> list[str]:
    return [o for o in openers if 'id="how-this-page-was-worked"' not in o]


# ---------- decision 1: no Notes panel, and nothing in it is lost ----------


@pytest.mark.parametrize("url", WITH_NOTES)
def test_no_page_keeps_its_notes_panel(client, url):
    page = page_of(client, url)
    assert 'class="page-notes' not in page
    assert ">Notes</summary>" not in page
    assert "ⓘ" not in page


@pytest.mark.parametrize("url", WITH_NOTES)
def test_the_page_opener_sits_at_the_foot_and_says_what_it_holds(client, url):
    main = main_of(page_of(client, url))
    openers, _ = split(main)
    own = page_opener(openers)
    assert main.index("<h1") < main.index(own)
    assert re.search(r'<summary class="fx__open">How this page was worked<', own)
    first = said(re.search(r'<p class="fx__what[^"]*">(.*?)</p>', own, re.S).group(1))
    if url in HEROES:
        assert first.startswith("Where each figure on this screen comes from."), first
    else:
        assert "the marks" in first, first


@pytest.mark.parametrize(
    "url", ["/mirror/fact/back-in", "/mirror/fact/worst-days", "/mirror/chapter/4"]
)
def test_its_first_line_still_says_what_he_will_find(client, url):
    openers, _ = parts(client, url)
    own = page_opener(openers)
    line = said(re.search(r'<p class="fx__what[^"]*">(.*?)</p>', own, re.S).group(1))
    assert ("How this page was counted" in line) is (url == "/mirror/fact/back-in"), line
    assert ("Which file and version" in line) is (url == "/mirror/chapter/4"), line


@pytest.mark.parametrize("url", REPORT)
def test_each_findings_marks_are_in_its_cards_opener_and_their_words_in_the_pages(client, url):
    openers, rest = parts(client, url)
    keys = (
        [f.key for f in S.chapter(int(url[-1])).facts]
        if "chapter" in url
        else [url.rsplit("/", 1)[1]]
    )
    figures = figure_openers(openers)
    assert [k for o in figures for k in re.findall(r'data-ladder="([^"]+)"', o)] == keys
    for words in WORDS:
        assert words in said(page_opener(openers)), words
        assert words not in said(rest), words
    assert "data-ladder" not in rest


@pytest.mark.parametrize("key", list(HOW))
def test_how_a_page_was_counted_is_in_the_figures_opener_word_for_word(client, key):
    openers, rest = parts(client, f"/mirror/fact/{key}")
    assert HOW[key] in said(" ".join(figure_openers(openers)))
    assert HOW[key] not in said(rest)


@pytest.mark.parametrize(
    "url", ["/mirror/chapter/4", "/mirror/fact/unread", "/mirror/fact/not-told"]
)
def test_the_file_and_version_line_is_in_the_page_opener(client, url):
    openers, rest = parts(client, url)
    assert PROVENANCE in said(page_opener(openers))
    assert "Computed from import" not in said(rest)


RUPEES_ON = CHAPTERS + [u for u in FACTS if u.rsplit("/", 1)[1] not in ("unread", "not-told")]


@pytest.mark.parametrize("url", RUPEES_ON + HEROES)
def test_before_charges_stays_by_the_figures_and_opens_the_whole_sentence(client, url):
    openers, rest = parts(client, url)
    assert re.findall(r'<a class="note-link" href="#before-charges">([^<]+)</a>', rest) == [
        "Before charges"
    ]
    assert GROSS not in said(rest)
    target = [o for o in openers if 'id="before-charges"' in o]
    assert len(target) == 1, "the two words open one opener"
    assert said(target[0].split('id="before-charges"', 1)[1]).count(GROSS) == 1


@pytest.mark.parametrize("key", ["unread", "not-told"])
def test_a_page_with_no_rupee_result_does_not_mention_charges(client, key):
    openers, rest = parts(client, f"/mirror/fact/{key}")
    assert "#before-charges" not in rest and GROSS not in said(" ".join(openers))


@pytest.mark.parametrize("url", HEROES)
def test_a_hero_screens_lines_moved_word_for_word(client, url):
    openers, rest = parts(client, url)
    assert EVERY_FIGURE_HERE in said(page_opener(openers))
    assert EVERY_FIGURE_HERE not in said(rest)


@pytest.mark.parametrize("url", REPORT)
def test_the_step_a_finding_has_reached_stays_and_opens_its_meaning(client, url):
    """Never hide the level: the name stays by each finding, and leads into the page's opener."""
    openers, rest = parts(client, url)
    links = re.findall(r'<a class="rung" href="#([^"]+)">([^<]+)</a>', rest)
    expected = len(S.chapter(int(url[-1])).facts) if "chapter" in url else 1
    assert len(links) == expected
    for target, name in links:
        assert f'id="{target}"' in page_opener(openers)
        assert f"{name} —" in said(page_opener(openers)), "the opener says what the name means"


def test_what_a_figure_rests_on_and_a_comparison_that_has_not_passed_stay(client):
    _, same_way = parts(client, "/mirror/fact/same-way")
    assert "Counted over 30 pairs: 27 after a loss, 3 after a win." in said(same_way)
    assert "Too few for a rate" in said(same_way)
    _, down = parts(client, "/mirror/fact/down")
    assert "No difference we can stand behind." in said(down)
    assert "These are the 24 trades you opened" in said(down), "it holds figures, so it stays"


def test_a_fact_in_a_state_says_so_on_the_page_and_never_only_in_an_opener(client):
    """ "Not enough trades yet" is the page's own answer, not a note about it."""
    seen = 0
    for url in FACTS:
        openers, rest = parts(client, url)
        assert 'class="result-state' not in " ".join(openers), url
        seen += 'class="result-state' in rest
    assert seen, "the fixture has a fact in a state"


def test_home_and_the_trade_lists_still_say_it_in_full(client):
    for url in ("/mirror", "/mirror/fact/worst-days/trades"):
        assert said(client.get(url).text).count(GROSS) == 1, url


@pytest.mark.parametrize("url", REPORT)
def test_the_period_and_book_choice_is_printed_once(client, url):
    assert page_of(client, url).count('<nav class="report-filter"') == 1


# ---------- decision 2: one opener per card, and no more ----------


@pytest.mark.parametrize("url", CHAPTERS)
def test_a_chapter_has_one_opener_per_card_and_its_own(client, url):
    openers, _ = parts(client, url)
    assert len(figure_openers(openers)) == len(S.chapter(int(url[-1])).facts)


@pytest.mark.parametrize("url", FACTS)
def test_a_fact_page_has_one_opener_under_its_figure_and_its_own(client, url):
    main = main_of(page_of(client, url))
    openers, _ = split(main)
    assert len(figure_openers(openers)) == 1
    assert main.index('class="fact__notes"') < main.index(figure_openers(openers)[0])


@pytest.mark.parametrize("url", HEROES)
def test_a_hero_screens_aha_card_has_one_opener(client, url):
    main = main_of(page_of(client, url))
    aha = main.split('data-hero-part="aha"', 1)[1].split("</section>", 1)[0]
    openers, _ = split(aha)
    assert len(openers) == 1 and "fx--aha" in openers[0]


# ---------- gate 1: it works with no script ----------


@pytest.mark.parametrize("url", WITH_NOTES)
def test_every_opener_is_a_closed_details_element_that_needs_no_script(client, url):
    openers, _ = parts(client, url)
    assert openers
    for o in openers:
        first = o.split(">", 1)[0]
        assert " open" not in first, "closed until he asks"
        assert re.match(r'<details class="fx[^"]*"[^>]*>\s*<summary class="fx__open"', o)
        assert "<script" not in o
