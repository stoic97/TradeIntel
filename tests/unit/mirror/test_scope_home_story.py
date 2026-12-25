"""Scope home reads as one story (rikk's review of the page on localhost, 25 Dec 2026).

"Dial looks small even before scroll ... do we need start here with scope dial? ... right side
feels too verbose, no hook, flow doesn't have proper story." Read through the real route, signed
in, on the 40-trade contract record: the dial card holds the dial only; on the right, the filter
and broker, the charges basis (above the result, as TICKET-828 rules), the headline, Start here,
the dial's other three parts, the books, the chapters, and the way on.
"""

from __future__ import annotations

import re


def stage_of(html: str) -> str:
    return html[html.index('<header class="stage') : html.index("</header>")]


def body_of(html: str) -> str:
    return html[html.index('<main class="screen__body') :]


def test_the_dial_card_holds_the_dial_and_nothing_under_it(client):
    html = client.get("/mirror").text
    assert "data-start-here=" not in stage_of(html)
    assert "data-start-here=" in body_of(html)


def test_the_right_side_reads_as_one_story_in_order(client):
    """Filter and broker, the charges basis (above the result, as TICKET-828 rules), the headline,
    Start here, the other three parts of the dial, the books, the chapters, then the way on."""
    body = body_of(client.get("/mirror").text)
    order = [
        'class="report-filter"' if 'class="report-filter"' in body else None,
        "Counted from your file",
        "data-start-here=",
        'class="home-groups"',
        "Your books",
        "The full report, page by page",
    ]
    at = [body.index(mark) for mark in order if mark]
    assert at == sorted(at), [mark for mark in order if mark]


def test_start_here_is_said_once_and_the_list_holds_the_other_three(client):
    body = body_of(client.get("/mirror").text)
    card = body[body.index("data-start-here=") :]
    key = re.match(r'data-start-here="([^"]+)"', card).group(1)
    groups = body[body.index('class="home-groups"') :]
    groups = groups[: groups.index("</ul>")]
    # Every wedge keeps its row, so a screen reader hears the whole dial (test_dial_press_and_hold);
    # Start here's row is the marked one, which home hides from sight: the hook above says it.
    marked = re.findall(r'home-groups__row--marked" data-group="([^"]+)"', groups)
    assert marked == [key], (key, marked)


def test_start_here_reads_as_the_why_under_the_headline(client):
    """Not a boxed card: the dial's shaded part named, each side of it on its own line, one
    button (rikk's second review: "i dont see any hook")."""
    body = body_of(client.get("/mirror").text)
    at = body.index("data-start-here=")
    lead = body[body.rindex("<section", 0, at) : body.index("</section>", at)]
    assert lead.startswith('<section class="home-lead"'), lead[:80]
    # rikk's third review (25 Dec 2026): "Start here: Behaviour" then "Scope into your behaviour"
    # named the part twice; the button names it, the shaded wedge shows it.
    assert re.search(r'<h2 class="home-lead__title"[^>]*>Start here</h2>', lead), lead[:300]
    sides = re.findall(r'<p class="home-lead__side">', lead)
    assert len(sides) in (1, 2), lead
    assert 'class="btn btn--primary"' in lead and "btn--block" not in lead


def test_several_years_each_have_their_review(client, monkeypatch):
    """rikk's third review: "Your 2026 in review ... if there are multiple years, how do we show
    this?" Each year he traded, oldest first, one link each."""
    from services.production.api import routes_mirror

    monkeypatch.setattr(routes_mirror.YV, "years", lambda trips: [2024, 2025, 2026])
    body = body_of(client.get("/mirror").text)
    said = body[body.index('class="body home__year"') :]
    said = said[: said.index("</p>")]
    assert re.findall(r'href="/year/(\d{4})"', said) == ["2024", "2025", "2026"], said
    assert "Your years in review:" in said


def test_one_year_keeps_its_one_line(client, monkeypatch):
    from services.production.api import routes_mirror

    monkeypatch.setattr(routes_mirror.YV, "years", lambda trips: [2026])
    body = body_of(client.get("/mirror").text)
    assert '<a class="link" href="/year/2026">Your 2026 in review</a>' in body
    assert "Your years in review:" not in body


# ---------- rikk's fourth review: one way to start, nothing Home already says ----------


def test_a_first_visit_has_one_way_to_start_and_no_second_button(client):
    """rikk: "saying start here and then giving another tab, is it good experience or confuse
    traders?" With nothing read there is nothing to continue: Start here is the one way in, and the
    chapter titles are the report's (the report stays whole, ruling 5 of 20 Dec 2026)."""
    body = body_of(client.get("/mirror").text)
    assert ">Continue: " not in body
    assert "Next to read" not in body


def test_once_reading_has_begun_the_chapter_holding_the_next_page_says_so(client, monkeypatch):
    from services.production.api import routes_mirror
    from services.production.api import scope_map as S

    monkeypatch.setattr(routes_mirror, "_read_pages", lambda request: frozenset({S.PAGES[0].key}))
    body = body_of(client.get("/mirror").text)
    chapter, _ = S.chapter_of(S.PAGES[1].key)
    row = body[body.index(f'href="{S.chapter_href(chapter.number, from_home=True).replace("&", "&amp;")}"') :]
    row = row[: row.index("</li>")]
    assert f">Next to read: {S.PAGES[1].title} ›</a>" in row, row[:400]
    assert ">Continue: " not in body


def test_scope_home_leaves_your_process_to_home(client):
    """rikk: "Your process ... it is part of home right? then why are we repeating here?" Home's
    Your process card links it; Scope home no longer repeats it."""
    assert 'href="/process"' not in body_of(client.get("/mirror").text)


# ---------- rikk's fifth review: the dial's parts and the chapters said the same thing twice ----------


def test_the_chapters_are_a_table_of_contents_not_a_second_story(client):
    """The dial's four parts carry the page's findings; three chapter teasers repeated them with
    other numbers (Crude's 29 of 100 needs 39 beside every book's 29 of 100 at 38). On home the
    chapters list the report: each title, its pages, no teaser."""
    from services.production.api import scope_map as S

    body = body_of(client.get("/mirror").text)
    assert "The full report, page by page" in body
    rows = re.findall(r'<li class="home__chapter[^"]*">(.*?)</li>', body, flags=re.DOTALL)
    assert len(rows) == 4, rows
    for chapter, row in zip(S.CHAPTERS, rows):
        assert '<p class="body">' not in row, row
        pages = len(chapter.facts)
        assert f'<span class="home__chapter-pages">{pages} pages</span>' in row, row
    assert "same-day trades made money" not in body
