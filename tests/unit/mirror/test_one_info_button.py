"""TICKET-1235: one info button on each report page; the notes and checks move behind it.

The list is the owner's, posted on the ticket for the founder to sign (comment 18352, 17 Dec 2026).
Its "behind the button" lines that this file holds to: the five marks (line 5), their words
(line 7), the provenance line (line 8), how a page was counted (line 11), and the charges sentence
(lines 1 and 15). For that one the founder ruled on 12 Nov 2026 (tracker row FB-0152): "Before
charges" beside the figure, one line behind it, the full wording once. So the two words stay on the
page and open the sentence, and home still says it in full. Its "stays" lines: the step reached
(line 6), how many a figure rests on (line 12) and every line that says a comparison has not
passed (line 13). The sentences below
are typed from the pages as they stood on main at f5abdea2, not read from the templates.
"""

from __future__ import annotations

import html as htmllib
import re

import pytest

from services.production.api import scope_map as S

CHAPTERS = [f"/mirror/chapter/{c.number}" for c in S.CHAPTERS]
FACTS = [f"/mirror/fact/{f.key}" for c in S.CHAPTERS for f in c.facts]

PANEL = re.compile(r'<details class="page-notes"[^>]*>.*?</div>\s*</details>', re.DOTALL)

# line 11: how it was counted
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
# line 7: the five marks in words
WORDS = (
    "What the five marks mean",
    "Seen — it appears in your file.",
    "Would you have known? — it still holds when picked using only earlier trades.",
    "Set as a rule — you set it as a rule, by tapping, dated, before it was tested on anything new.",
)
PROVENANCE = "Computed from import 1 by Scope version fixturesha, reading 40 rows. Every figure above can be reproduced from your file and these versions."
GROSS = "Your export has no charges column, so every rupee figure below is gross"


def said(html: str) -> str:
    text = htmllib.unescape(" ".join(re.sub(r"<[^>]+>", " ", html).split()))
    return re.sub(r" ([,.;])", r"\1", text)


READ: dict[str, str] = {}
"""Each page as first read: the record never changes here, so a page is rendered once a process."""


def page_of(client, url: str) -> str:
    if url not in READ:
        response = client.get(url)
        assert response.status_code == 200, url
        READ[url] = response.text
    return READ[url]


def main_of(client, url: str) -> str:
    return page_of(client, url).split("<main", 1)[1].split("</main>", 1)[0]


def parts(client, url: str) -> tuple[str, str]:
    """The page's one panel, and the page without it."""
    main = main_of(client, url)
    found = PANEL.findall(main)
    assert len(found) == 1, f"{url}: {len(found)} info panels"
    return found[0], PANEL.sub("", main)


# ---------- gate 2: one button, in one place, that says what is behind it ----------


@pytest.mark.parametrize("url", CHAPTERS + FACTS)
def test_every_report_page_has_one_info_button_in_the_same_place(client, url):
    panel, _ = parts(client, url)
    main = main_of(client, url)
    assert main.index('class="page-notes"') < main.index("<h1"), (
        "beside the page's label, over its title"
    )
    assert re.search(r'<summary class="page-notes__button" title="[^"]{10,}">', panel)
    assert "<details" in panel and "<script" not in panel, "works with JavaScript off"
    assert " open" not in panel.split(">", 1)[0], "closed until he asks"


@pytest.mark.parametrize(
    "url", ["/mirror/fact/back-in", "/mirror/fact/worst-days", "/mirror/chapter/4"]
)
def test_its_first_line_says_what_he_will_find(client, url):
    panel, _ = parts(client, url)
    line = said(re.search(r'<p class="page-notes__what[^"]*">(.*?)</p>', panel, re.DOTALL).group(1))
    counted, came = "How this page was counted" in line, "Which file and version" in line
    assert counted is (url == "/mirror/fact/back-in"), line
    assert came is (url == "/mirror/chapter/4"), line
    assert "the marks" in line, line
    assert "finding" not in line, "not every page's count is one: the hidden page says so itself"


# ---------- gate 5: everything that moved is served inside the panel, word for word, and once ----------


@pytest.mark.parametrize("url", CHAPTERS + FACTS)
def test_the_marks_and_their_words_are_in_the_panel_and_nowhere_else(client, url):
    panel, rest = parts(client, url)
    keys = (
        [f.key for f in S.chapter(int(url[-1])).facts]
        if "chapter" in url
        else [url.rsplit("/", 1)[1]]
    )
    assert re.findall(r'data-ladder="([^"]+)"', panel) == keys
    for words in WORDS:
        assert words in said(panel), words
        assert words not in said(rest), words
    assert "data-ladder" not in rest


@pytest.mark.parametrize("key", list(HOW))
def test_how_a_page_was_counted_is_in_the_panel_word_for_word(client, key):
    panel, rest = parts(client, f"/mirror/fact/{key}")
    assert HOW[key] in said(panel)
    assert HOW[key] not in said(rest)


@pytest.mark.parametrize(
    "url", ["/mirror/chapter/4", "/mirror/fact/unread", "/mirror/fact/not-told"]
)
def test_the_provenance_line_is_in_the_panel(client, url):
    panel, rest = parts(client, url)
    assert PROVENANCE in said(panel)
    assert "Computed from import" not in said(rest)


# ---------- what stays on the page ----------


RUPEES_ON = CHAPTERS + [u for u in FACTS if u.rsplit("/", 1)[1] not in ("unread", "not-told")]


@pytest.mark.parametrize("url", RUPEES_ON)
def test_before_charges_stays_by_the_figures_and_opens_the_whole_sentence(client, url):
    panel, rest = parts(client, url)
    assert re.findall(r'<a class="note-link" href="#before-charges">([^<]+)</a>', rest) == [
        "Before charges"
    ]
    assert GROSS not in said(rest)
    noted = panel.split('id="before-charges"', 1)[1]
    assert said(noted).count(GROSS) == 1
    what = re.search(r'<p class="page-notes__what[^"]*">(.*?)</p>', panel, re.DOTALL).group(1)
    assert "before charges" in what, "the button's line says it is in there"


def test_the_words_stand_under_the_figure_and_before_the_rest_of_the_page(client):
    _, rest = parts(client, "/mirror/fact/clock")
    assert rest.index("num--hero") < rest.index('href="#before-charges"')
    assert rest.index('href="#before-charges"') < rest.index('class="evidence"')


@pytest.mark.parametrize("key", ["unread", "not-told"])
def test_a_page_with_no_rupee_result_does_not_mention_charges(client, key):
    panel, rest = parts(client, f"/mirror/fact/{key}")
    assert "#before-charges" not in rest and GROSS not in said(panel)


def test_home_and_the_trade_lists_still_say_it_in_full(client):
    for url in ("/mirror", "/mirror/fact/worst-days/trades"):
        assert said(client.get(url).text).count(GROSS) == 1, url


@pytest.mark.parametrize("url", CHAPTERS + FACTS)
def test_the_step_a_finding_has_reached_stays_and_opens_its_meaning(client, url):
    """Never hide the level: the name stays by each finding, and leads into the panel."""
    panel, rest = parts(client, url)
    links = re.findall(r'<a class="rung" href="#([^"]+)">([^<]+)</a>', rest)
    expected = len(S.chapter(int(url[-1])).facts) if "chapter" in url else 1
    assert len(links) == expected
    for target, name in links:
        assert f'id="{target}"' in panel
        assert f"{name} —" in said(panel), "the panel says what the name means"


def test_what_a_figure_rests_on_and_a_comparison_that_has_not_passed_stay(client):
    _, same_way = parts(client, "/mirror/fact/same-way")
    assert "Counted over 30 pairs: 27 after a loss, 3 after a win." in said(same_way)
    assert "Too few for a rate" in said(same_way)
    _, down = parts(client, "/mirror/fact/down")
    assert "No difference we can stand behind." in said(down)
    assert "These are the 24 trades you opened" in said(down), "it holds figures, so it stays"


# ---------- gate 4: the filter once ----------


@pytest.mark.parametrize("url", CHAPTERS + FACTS)
def test_the_period_and_book_choice_is_printed_once(client, url):
    assert page_of(client, url).count('<nav class="report-filter"') == 1


# ---------- what must never happen ----------


def test_a_fact_in_a_state_says_so_on_the_page_and_never_only_in_the_panel(client):
    """ "Not enough trades yet" is the page's own answer, not a note about it."""
    seen = 0
    for url in FACTS:
        panel, rest = parts(client, url)
        assert 'class="result-state' not in panel, url
        seen += 'class="result-state' in rest
    assert seen, "the fixture has a fact in a state"


def test_home_and_the_trade_lists_have_no_info_button(client):
    for url in ("/mirror", "/mirror/fact/worst-days/trades"):
        assert 'class="page-notes"' not in client.get(url).text, url
