"""Numbers to carry [TICKET-1228]: what each book under break-even would need, in one place.

The card reads the wins-and-losses page's own figures for a book, "₹X more per winner" and
"N more winners in every 100", each drawn against its break-even mark. It ends that page, and a
short form sits at the top of "Before the session". It adds no calculation, ranks no book and
says no target; on "Before the session" it chooses, marks and proposes nothing.
"""

from __future__ import annotations

import re
from html import unescape
from pathlib import Path

import pytest

from services.production.api import formatting
from services.production.api import scope_facts as SF
from services.production.api import scope_map as S
from services.production.api import wins_gap
from services.production.api.routes_rules import loader
from services.production.mirror import metrics as mx
from tests.helpers.math_of_trading import make
from tests.helpers.read_again import words
from tests.helpers.scope_chapters import IMP, readable
from tests.helpers.scope_facts import fact_page

TITLE = "Numbers to carry"
CARD = re.compile(r'<section class="numbers-to-carry.*?</section>', re.DOTALL)
FIGURE_LINK = re.compile(r'<a class="figure-link[^"]*" href="([^"]*)"')


def losing(symbol, n=30, start_id=0):
    """Two winners of 100 for each loser of 300: under break-even in its book."""
    return make(([100, 100, -300] * n)[:n], symbol=symbol, start_id=start_id)


def winning(symbol, n=30, start_id=0):
    """Two winners of 300 for each loser of 100: past break-even."""
    return make(([300, 300, -100] * n)[:n], symbol=symbol, start_id=start_id)


MIXED = losing("WIDGET") + winning("GADGET", start_id=100) + losing("TINYOIL", 10, start_id=200)
ALL_PAST = winning("GADGET") + winning("GIZMO", 30, start_id=100)


def the_card(html: str) -> str:
    found = CARD.findall(html)
    assert len(found) == 1, f"{len(found)} cards"
    return found[0]


def page_of(trips) -> str:
    return fact_page("math", trips)


def book_math(trips):
    return mx.math_by_book(mx.same_day_trips(trips))


def bars_of(trips):
    return {b["book"]: b for b in wins_gap.view(book_math(trips))["bars"]}


def text(html: str) -> str:
    return readable(unescape(html))


# ---------- the wins-and-losses page ----------


def test_the_page_ends_with_one_card_titled_in_the_tickets_words():
    html = page_of(MIXED)
    card = the_card(html)
    assert TITLE in text(card)
    assert "wins-gap" not in html[html.index(card) + len(card) :]
    assert "math__book" not in html[html.index(card) + len(card) :]


def test_a_book_under_break_even_has_the_pages_own_two_lines():
    row = next(b.whole for b in book_math(MIXED) if b.whole.label == "WIDGET options")
    gap = bars_of(MIXED)["WIDGET options"]["gap"]
    said = text(the_card(page_of(MIXED)))
    assert "WIDGET options" in said
    assert f"{formatting.rupees(row.winner_gap, signed=False)} more per winner" in said
    assert f"{gap} more winners in every 100" in said
    assert gap > 0 and row.winner_gap > 0


def test_the_cards_rupees_are_the_overviews_lead_line_figure():
    lines = SF.facts(SF.record_context(MIXED), IMP)["math"]["lead_lines"]
    said = text(the_card(page_of(MIXED)))
    for line in lines:
        assert f"{formatting.rupees(line['more'], signed=False)} more per winner" in said


def test_a_book_past_break_even_or_under_the_minimum_has_no_line():
    said = text(the_card(page_of(MIXED)))
    assert "GADGET" not in said
    assert "TINYOIL" not in said


def test_the_books_keep_the_pages_order_and_are_not_ranked():
    trips = losing("SMALLER", 30) + losing("BIGGER", 60, start_id=100)
    shown = re.findall(r"(BIGGER|SMALLER) options", text(the_card(page_of(trips))))
    on_the_page = [name for name in bars_of(trips) if bars_of(trips)[name]["gap"] > 0]
    assert [f"{n} options" for n in shown] == on_the_page
    assert on_the_page == ["BIGGER options", "SMALLER options"]


def test_with_no_book_under_break_even_there_is_no_card():
    assert TITLE not in text(page_of(ALL_PAST))
    assert "numbers-to-carry" not in page_of(ALL_PAST)


def test_no_target_should_or_must():
    said = text(the_card(page_of(MIXED))).lower()
    for word in ("target", "should", "must", "aim", "goal", "try ", "better"):
        assert word not in said, word


def test_every_number_in_the_lines_opens_the_books_trades():
    card = the_card(page_of(MIXED))
    href = S.see_all_href("math", book="WIDGET options")
    lines = re.findall(r'<p class="numbers-to-carry__line.*?</p>', card, re.DOTALL)
    assert len(lines) == 2
    for line in lines:
        assert [unescape(h) for h in FIGURE_LINK.findall(line)] == [href]
        assert re.sub(r"<[^>]+>", "", line).strip()
        assert 'class="num"' in line


def test_colour_is_for_rupees_only():
    card = the_card(page_of(MIXED))
    assert "num--gain" not in card and "num--loss" not in card
    assert not re.search(r"#[0-9a-fA-F]{3,6}\b|rgb\(|fill=\"(?!none)", card)


# ---------- the drawing ----------


def test_each_line_is_drawn_against_its_break_even_mark_with_its_figures_as_text():
    card = the_card(page_of(MIXED))
    assert card.count("<svg") == 1
    svg = card[card.index("<svg") : card.index("</svg>")]
    assert 'role="img"' in svg and "aria-label=" in svg
    assert svg.count('class="ntc-mark"') == 2  # one break-even mark on each line's row
    hidden = re.search(r'<div class="visually-hidden">(.*?)</div>', card, re.DOTALL).group(1)
    assert "<table" in hidden
    assert "<a " not in hidden and "tabindex" not in hidden and "href" not in hidden
    row = next(b.whole for b in book_math(MIXED) if b.whole.label == "WIDGET options")
    said = text(hidden)
    assert formatting.rupees(row.average_winner, signed=False) in said
    assert formatting.rupees(row.winner_needed, signed=False) in said


def test_the_style_is_a_page_file_and_the_kits_files_do_not_hold_it():
    css = Path("services/production/api/static/css")
    page_file = css / "pages" / "numbers-to-carry.css"
    assert page_file.exists()
    assert ".numbers-to-carry" in page_file.read_text("utf-8")
    for kit in ("app.css", "components.css"):
        assert "numbers-to-carry" not in (css / kit).read_text("utf-8")


# ---------- Before the session ----------


@pytest.fixture
def record(monkeypatch):
    def use(trips):
        monkeypatch.setattr(loader, "load_for", lambda _sess, _trader: (trips, IMP))

    return use


def rules_page(client) -> str:
    return client.get("/rules/today").text


def below_the_card(html: str) -> str:
    """The chips and the rows round them: from the first row on, whatever sits above is the card."""
    main = html.split("<main", 1)[1]
    return main[main.index('<section class="import__section">') :]


def test_before_the_session_opens_with_the_short_card(client, record):
    record(MIXED)
    html = rules_page(client)
    card = the_card(html)
    assert html.index(card) < html.index('<section class="import__section">')
    said = text(card)
    row = next(b.whole for b in book_math(MIXED) if b.whole.label == "WIDGET options")
    gap = bars_of(MIXED)["WIDGET options"]["gap"]
    assert TITLE in said
    assert f"{formatting.rupees(row.winner_gap, signed=False)} more per winner" in said
    assert f"{gap} more winners in every 100" in said
    assert "GADGET" not in said and "TINYOIL" not in said
    assert "<svg" not in card


def test_the_rules_and_chips_are_the_same_with_and_without_the_card(client, record):
    record(ALL_PAST)
    without = rules_page(client)
    record(MIXED)
    with_card = rules_page(client)
    assert TITLE not in text(without) and TITLE in text(with_card)
    assert below_the_card(with_card) == below_the_card(without)


def test_nothing_on_the_page_is_chosen_marked_or_nudged_because_of_the_card(client, record):
    record(MIXED)
    html = rules_page(client)
    assert TITLE in text(html)
    for mark in ("checked", "selected", 'aria-pressed="true"', "recommended", "btn--primary"):
        assert mark not in html.split("<main", 1)[1], mark
    said = words(html).lower()
    for nudge in ("recommend", "suggest", "should", "must", "target", "you need to", "try "):
        assert nudge not in said, nudge


def test_with_no_book_under_break_even_before_the_session_has_no_card(client, record):
    record(ALL_PAST)
    assert "numbers-to-carry" not in rules_page(client)


def test_a_trader_with_no_trades_still_opens_before_the_session(client, record):
    record([])
    assert client.get("/rules/today").status_code == 200
