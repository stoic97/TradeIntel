"""Scope home reads as one story (rikk's review of the page on localhost, 25 Dec 2026).

"Dial looks small even before scroll ... do we need start here with scope dial? ... right side
feels too verbose, no hook, flow doesn't have proper story." Read through the real route, signed
in, on the 40-trade contract record: the dial card holds the dial only; on the right, the filter
and broker, then, since Scope's first page tells one story (26 Dec 2026), the count and the
result, where the money went (the charges basis with it), Start here, the books, the rest of the
dial, and the way on.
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
    """Filter and broker, the headline, where the money went, Start here, the books, the other
    three parts of the dial, then the way on."""
    # Changed by hand (Scope's first page as one story, 26 Dec 2026): the count and the result,
    # where the money went, Start here, the books, then the rest of the dial, then the way on.
    body = body_of(client.get("/mirror").text)
    order = [
        'class="report-filter"' if 'class="report-filter"' in body else None,
        "Counted from your file",
        'id="money"',
        "data-start-here=",
        "Your books",
        "more to look at",
        'class="home-groups home-rest"',
        'class="body home__report"',
    ]
    at = [body.index(mark) for mark in order if mark]
    assert at == sorted(at), [mark for mark in order if mark]


def test_start_here_is_said_once_and_the_list_holds_the_other_three(client):
    body = body_of(client.get("/mirror").text)
    card = body[body.index("data-start-here=") :]
    key = re.match(r'data-start-here="([^"]+)"', card).group(1)
    groups = body[body.index('class="home-groups home-rest"') :]  # the rest of the dial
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


def test_scope_home_leaves_your_process_to_home(client):
    """rikk: "Your process ... it is part of home right? then why are we repeating here?" Home's
    Your process card links it; Scope home no longer repeats it."""
    assert 'href="/process"' not in body_of(client.get("/mirror").text)


# ---------- rikk's sixth review (26 Dec 2026): one structure, the dial's ----------
# "in scope dials headers ... then below chapters, how trader will connect? ideally, scope dial
# should have these 4 chapters." Home tells the dial's story in the dial's own names; the four
# chapters, named and cut another way, leave home (the chapter pages are rebuilt next).


def test_home_lists_no_chapters_only_the_way_into_the_whole_report(client):
    from services.production.api import scope_map as S

    body = body_of(client.get("/mirror").text)
    assert 'class="home__chapter' not in body
    for chapter in S.CHAPTERS:
        assert f"{chapter.number} · {chapter.name}" not in body, chapter.name
    line = body[body.index('class="body home__report"') :]
    line = line[: line.index("</p>")]
    # rikk's seventh review: the whole report opens at its first page, not chapter 1's overview.
    first = S.fact_href(S.PAGES[0].key).replace("&", "&amp;")
    assert f'<a class="link" href="{first}">The full report, all {len(S.PAGES)} pages ›</a>' in line


def test_the_three_rows_are_named_as_the_rest_of_the_dial(client):
    # Changed by hand (one story, 26 Dec 2026): "The rest of your dial" became "Three more to look
    # at", the count of the rows a trader sees; still after Start here, over its rows.
    body = body_of(client.get("/mirror").text)
    heading = body.index("Three more to look at")
    assert heading < body.index('class="home-groups home-rest"'), (
        "the rows read as the dial's other parts"
    )
    assert body.index("data-start-here=") < heading
    assert "The rest of your dial" not in body


def test_once_reading_has_begun_home_still_has_one_place_to_start(client, monkeypatch):
    """Rewritten by hand (rikk's tenth review, 26 Dec 2026): "Next to read: <page>" beside the
    whole report was a second first step under Start here, and named whatever page followed the
    last one opened. Start here is home's one recommendation; the report's own Next links move a
    reader on, page by page."""
    from services.production.api import routes_mirror
    from services.production.api import scope_map as S

    monkeypatch.setattr(routes_mirror, "_read_pages", lambda request: frozenset({S.PAGES[0].key}))
    body = body_of(client.get("/mirror").text)
    assert "Next to read" not in body and "home__report-next" not in body
    line = body[body.index('class="body home__report"') :]
    line = line[: line.index("</p>")]
    assert line.count("<a ") == 1 and "The full report, all" in line, line


# ---------- rikk's seventh review (26 Dec 2026): links that tell the story, charges folded ----------


def test_home_has_no_second_way_into_the_money_page(client):
    """The dial's centre opens "Where your money went"; a link under the books to the same page
    was a third way in, named another way."""
    body = body_of(client.get("/mirror").text)
    assert "Scope into your tradebook" not in body
    assert 'href="/scope/hero/money"' not in body


def test_a_books_win_rate_says_it_counts_its_same_day_trades(client):
    """rikk's seventh review: a green book beside a win rate under its break-even read as "if I
    am below break-even how come I am green?" The rate is the wins-and-losses page's, over a
    book's same-day trades; the result is the whole book, held positions too. The row says so."""
    body = body_of(client.get("/mirror").text)
    rates = re.findall(r'<span class="books-chart__rate-text">([^<]*)</span>', body)
    assert rates, "the rated books say their rate"
    for said in rates:
        assert re.fullmatch(
            r"Over its [\d,]+ same-day trades?: win rate \d+ of 100 · break-even \d+ of 100", said
        ), said


# ---------- rikk's eleventh review (26 Dec 2026): Start here says what its two lines count ----------


def test_start_here_carries_the_title_of_the_block_its_two_lines_come_from():
    """ "7 or more trades: ... across N trades" never said it counts days: on the Behaviour
    page the same two sides sit under "Your days by how many trades you took". Start here carries
    that title, the words of the page its button opens."""
    from decimal import Decimal
    from types import SimpleNamespace as NS

    from services.production.api import heroes as H
    from services.production.api import home_groups as HG

    most = H.Side("7 or more trades", Decimal(-900), 30, None, True, "days")
    quiet = H.Side("1–2 trades", Decimal(200), 10, None, True, "days")
    aha = NS(
        title="Your days by how many trades you took",
        gap=Decimal(1),
        sides=(most, quiet),
        worse=most,
    )
    screen = NS(aha=aha, hero=NS(key="behaviour", title="Scope into your behaviour"), blocks=[aha])
    item = HG.hero_item(NS(name="Behaviour"), screen)
    assert item["frame"] == "Your days by how many trades you took"


def test_home_says_the_frame_above_the_two_lines():
    from pathlib import Path

    home = (
        Path(__file__).resolve().parents[3] / "services/production/api/templates/scope/home.html"
    ).read_text(encoding="utf-8")
    lead = home[
        home.index('<section class="home-lead"') : home.index(
            "</section>", home.index('<section class="home-lead"')
        )
    ]
    # Changed by hand (one story): the frame names the two sides a trade, under it, with no colon.
    frame = lead.index('<p class="home-lead__frame">{{ starts.frame }}</p>')
    assert frame < lead.index("{%- for s in starts.pt_sides %}"), lead
