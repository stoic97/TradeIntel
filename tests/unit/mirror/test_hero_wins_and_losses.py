"""TICKET-1245: the wins-and-losses hero screen, "Your wins and losses, book by book" (D9: the
request in comment 18811, signed in 18812), in the frame 1246 built.

Gate (the ticket, accepted as written by the founder in comment 18809):
1. Reached from the Wins and losses chapter in one tap, under "Scope into your wins and losses";
   it opens on one aha picked by the home standard's rule (home_standard_v1.md, B3).
2. For each book with enough trades: how far his win rate is from break-even, with "₹X more per
   winner" and the more-winners line as the wins-and-losses page prints them; what his biggest
   losers came to; how the trades he closed within five minutes did.
3. It ends on the "Numbers to carry" card (1228) and the place for "Set this as my rule".
4. Every figure equals the one the wins-and-losses page prints for that book (wins_gap, and the
   biggest-losers and quick-closes lines of facts/math.html). No new calculation, no second
   break-even.

The record is the contract fixture (tests/fixtures/mirror_contract/main.json, made up): 40
same-day WIDGETOIL option trades, one book. Counted by hand from the JSON:
    winners 6, summing +5,000: average 833.33
    losers 32, summing -30,000: average 937.50
    level 2, in neither count; decided 38
    win rate 6 / 38 = 15.79, shown 16 of 100
    break-even 937.50 / (833.33 + 937.50) = 52.94, shown 53 of 100; gap 53 - 16 = 37
    average winner needed 30,000 / 6 = 5,000; 5,000 - 833.33 = 4,166.67, rounded half away
    from zero: ₹4,167
    losers past ₹1,000: 8 of the 40 trades (20 of 100), 52 of every 100 rupees lost
    losers closed within 5 minutes: 8 of 32 (25 of 100); winners: 0 of 6
No block prints two rupee sides, so the aha is the first block that compares (B3): the book's
win rate against break-even.
"""

from __future__ import annotations

import re
from html import unescape
from urllib.parse import parse_qsl, urlsplit

import pytest

from services.production.api import scope_map as SM
from services.production.api import trade_list as TL
from services.production.mirror import metrics as mx
from tests.helpers.math_of_trading import make
from tests.helpers.openers import split
from tests.helpers.scope_chapters import IMP, TRIPS
from tests.helpers.scope_facts import fact_page
from tests.unit.api.templating import template_env

try:
    from services.production.api import heroes as H
    from services.production.api import scope_facts as SF
except ImportError:  # pragma: no cover
    H = None

KEY = "wins-and-losses"
HERO = f"/scope/hero/{KEY}"
BOOK = "WIDGETOIL options"
BOOK_TRADES = "/mirror/fact/math/trades?book=WIDGETOIL+options"
BLOCK_ORDER = ["even-1", "losers-1", "quick-1", "carry"]


def text(html: str) -> str:
    said = re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", " ", html))).strip()
    return re.sub(r" ([,.:;)%])", r"\1", said).replace("( ", "(")


def section(html: str, marker: str) -> str:
    """The element that opens at `marker` (an attribute), up to its matching close tag."""
    at = html.index(marker)
    start = html.rindex("<", 0, at)
    tag = re.match(r"<(\w+)", html[start:]).group(1)
    depth, i = 0, start
    for m in re.finditer(rf"<(/?){tag}\b[^>]*>", html[start:]):
        depth += -1 if m.group(1) else 1
        if depth == 0:
            i = start + m.end()
            break
    return html[start:i]


def block(html: str, key: str) -> str:
    return section(html, f'data-hero-block="{key}"')


def page_line(html: str, cls: str, starts: str) -> str:
    """The math page's line of this class whose words start so, as text."""
    for p in re.findall(rf'<p class="{cls}">.*?</p>', html, re.DOTALL):
        if text(p).startswith(starts):
            return text(p)
    raise AssertionError(f"no {cls} line starting {starts!r}")


# ---------- gate 1: declared, one tap from the wins-and-losses chapter, one aha ----------


def test_the_screen_is_declared_for_the_wins_and_losses_chapter():
    assert SM.chapter_of("math")[0].number == 2  # "Your wins and losses" sits in chapter 2
    hero = SM.HERO.get(KEY)
    assert hero is not None, "scope_map.HEROES has no wins-and-losses screen"
    assert hero.title == "Scope into your wins and losses"  # the gate's link words
    assert hero.chapter == 2
    # The D9 request (comment 18811) proposed it in place of the working name "Your numbers to
    # hit"; signed in 18812.
    assert hero.screen_title == "Your wins and losses, book by book"
    assert KEY in H.BUILDERS


def test_chapter_two_links_to_the_screen_in_one_tap(client):
    html = client.get("/mirror/chapter/2").text
    link = re.search(rf'<a [^>]*href="{HERO}"[^>]*>(.*?)</a>', html, re.DOTALL)
    assert link and text(link.group(1)) == "Scope into your wins and losses"
    assert client.get(HERO).status_code == 200


@pytest.mark.parametrize("n", [1, 3, 4])
def test_no_other_chapter_carries_the_link(client, n):
    assert f'href="{HERO}"' not in client.get(f"/mirror/chapter/{n}").text


def test_it_opens_on_one_aha_the_first_block_that_compares(client):
    html = client.get(HERO).text
    aha = section(html, 'data-hero-part="aha"')
    assert html.count('data-hero-part="aha"') == 1
    # B3: no block prints two rupee sides with enough trades, so the first block that compares.
    assert 'href="#hero-even-1"' in aha
    # The aha is a figure and a sentence from his file (home standard B3): the block's own line,
    # then its "more per winner". By hand: 16 of 100, needs 53, 37 more; ₹4,167 more per winner.
    assert text(split(aha)[1]) == (  # as it reads closed: its opener taken out
        f"{BOOK}: your win rate against break-even "
        "16 of 100 · needs 53 of 100 · 37 more winners in every 100 "
        "₹4,167 more per winner"
    )


def test_the_block_under_the_aha_starts_at_its_bar_and_does_not_repeat_it(client):
    b = block(client.get(HERO).text, "even-1")
    said = text(b)
    assert "· needs 53 of 100" not in said and "more per winner" not in said
    assert re.search(r'<h2 class="visually-hidden">[^<]*</h2>', b)  # named for a reader only
    assert '<svg class="wg-bar"' in b and "<table" in b


# ---------- gate 2: three blocks for each book with enough trades ----------


def test_the_frame_fills_its_parts_in_the_gates_order(client):
    html = client.get(HERO).text
    marks = [
        'data-hero-part="aha"',
        *[f'data-hero-block="{k}"' for k in BLOCK_ORDER],
        'data-hero-part="rule"',
    ]
    assert [m for m in marks if m not in html] == []
    at = [html.index(m) for m in marks]
    assert at == sorted(at)


def test_the_gap_to_break_even_is_the_pages_own_lines(client):
    said = text(section(client.get(HERO).text, 'data-hero-part="aha"'))  # said once, in the aha
    # By hand (module docstring): 16 of 100, needs 53 of 100, 37 more; ₹4,167 more per winner.
    assert "16 of 100 · needs 53 of 100 · 37 more winners in every 100" in said
    assert "₹4,167 more per winner" in said
    math = fact_page("math")  # the same 40 trades, as the wins-and-losses page prints them
    wins_gap_line = page_line(math, "body", BOOK)
    assert wins_gap_line == f"{BOOK} 16 of 100 · needs 53 of 100 · 37 more winners in every 100"
    assert wins_gap_line.removeprefix(f"{BOOK} ") in said
    carry = text(section(math, 'class="numbers-to-carry'))
    assert "₹4,167 more per winner" in carry


def test_the_biggest_losers_are_the_pages_own_line(client):
    said = text(block(client.get(HERO).text, "losers-1"))
    assert "8 trades (20 of 100) lost more than ₹1,000 each, 52% of this book's losses." in said
    page = page_line(fact_page("math"), "body-small math__secondary", "8 trades")
    assert page in said


def test_the_quick_closes_are_the_pages_own_line(client):
    said = text(block(client.get(HERO).text, "quick-1"))
    assert "25 of 100 losers closed within 5 minutes, against 0 of 100 winners." in said
    page = page_line(fact_page("math"), "body table-note", "25 of 100 losers")
    assert page in said


# Vishal's review of #492: each block opens its own trades, with its own count, never the whole
# book's. By hand from the contract fixture: the bar reads all 40; 8 losers lost more than ₹1,000;
# 8 losers and 0 winners were closed within 5 minutes.
OWN_LINES = {
    "even-1": (
        f"40 trades in {BOOK} you opened and closed the same day",
        BOOK_TRADES,
    ),
    "losers-1": (
        f"8 trades in {BOOK} that lost more than ₹1,000",
        BOOK_TRADES + "&big_loss=yes",
    ),
    "quick-1": (
        f"8 trades in {BOOK} won or lost and closed within 5 minutes",
        BOOK_TRADES + "&quick=yes",
    ),
}


def behind_line(b: str) -> str:
    lines = re.findall(r'<p class="body-small hero-behind">.*?</p>', b, re.DOTALL)
    assert len(lines) == 1
    return lines[0]


@pytest.mark.parametrize("key", list(OWN_LINES))
def test_each_block_opens_its_own_trades_with_its_own_count(client, key):
    line, href = OWN_LINES[key]
    p = behind_line(block(client.get(HERO).text, key))
    assert text(p) == line
    assert f'href="{href.replace("&", "&amp;")}"' in p


@pytest.mark.parametrize("key", list(OWN_LINES))
def test_the_count_is_the_rows_its_link_opens(client, key):
    line, href = OWN_LINES[key]
    count = int(line.split()[0])
    assert TL.listing("math", SF.record_context(TRIPS), query_of(href), {})["shown"] == count
    listed = client.get(href)
    assert listed.status_code == 200
    assert len(re.findall(r'<article class="trade">', listed.text)) == min(count, TL.PAGE_SIZE)


def test_the_gap_chart_carries_its_figures_as_a_table(client):
    b = block(client.get(HERO).text, "even-1")
    assert '<svg class="wg-bar"' in b
    table = re.search(r"<table.*?</table>", b, re.DOTALL)
    assert table, "the gap chart has no text table"
    said = text(table.group(0))
    assert "16 of 100" in said and "53 of 100" in said


# ---------- gate 3: it ends on Numbers to carry and the place for the rule ----------


def test_it_ends_on_the_pages_numbers_to_carry_then_the_rule(client):
    html = client.get(HERO).text
    card = section(block(html, "carry"), 'class="numbers-to-carry')
    page_card = section(fact_page("math"), 'class="numbers-to-carry')
    assert text(card) == text(page_card)
    assert "Numbers to carry" in text(card)
    rest = html[html.index('data-hero-block="carry"') :]
    assert "data-hero-block=" not in rest[len('data-hero-block="carry"') :]
    assert 'data-hero-part="remember"' not in html  # the card is this screen's numbers
    rule = section(html, 'data-hero-part="rule"')
    assert "Set this as my rule" in text(rule)


# ---------- gate 4 and the Do-not list, across books ----------

UNDER = make(([100, 100, -1300] * 12)[:36], symbol="WIDGET", minutes=[3, 10, 4] * 12)
PAST = make(([300, 300, -100] * 10)[:30], symbol="GADGET", start_id=100)
THIN = make([100, -300] * 5, symbol="TINYOIL", start_id=200)
BOOKS = UNDER + PAST + THIN


def screen(trips):
    ctx = SF.record_context(trips)
    return H.build(KEY, H.Record(trips, IMP, ctx, {}))


def drawn(b) -> str:
    return template_env().get_template(b.partial).render(b=b)


def test_each_counted_book_has_its_three_blocks_in_the_pages_order():
    s = screen(BOOKS)
    order = [b.whole.label for b in mx.math_by_book(mx.same_day_trips(BOOKS))]
    assert order[:2] == ["WIDGET options", "GADGET options"]  # the page's order, not ranked
    assert [b.key for b in s.blocks] == [
        "even-1",
        "losers-1",
        "quick-1",
        "even-2",
        "losers-2",
        "quick-2",
        "carry",
    ]
    assert all("TINYOIL" not in b.title for b in s.blocks)  # under the minimum: no blocks
    assert s.remember == []


def test_across_books_every_line_is_the_pages_line():
    math = fact_page("math", BOOKS)
    said = {b.key: text(drawn(b)) for b in screen(BOOKS).blocks}
    for i, book in ((1, "WIDGET options"), (2, "GADGET options")):
        line = page_line(math, "body", book).removeprefix(f"{book} ")
        assert line in said[f"even-{i}"], book
    # WIDGET: under break-even, so its "more per winner" is the card's; GADGET is past it.
    assert "more per winner" in said["even-1"]
    assert "above break-even" in said["even-2"] and "more per winner" not in said["even-2"]
    assert page_line(math, "body-small math__secondary", "12 trades") in said["losers-1"]
    assert page_line(math, "body table-note", "100 of 100 losers") in said["quick-1"]


def test_a_book_with_no_line_on_the_page_says_so_plainly():
    said = {b.key: text(drawn(b)) for b in screen(BOOKS).blocks}
    # GADGET: no loser past ₹1,000, and every trade held 10 minutes: the page prints neither line.
    # With none of its own trades to open, the block opens no list and says nothing of one.
    assert said["losers-2"].endswith("No loser in this book lost more than ₹1,000.")
    assert said["quick-2"].endswith("No winner or loser in this book was closed within 5 minutes.")
    assert "hero-behind" not in drawn(screen(BOOKS).blocks[4])


def test_no_target_no_should_or_must_no_would_have_no_ranking(client):
    html = client.get(HERO).text
    said = " ".join(text(block(html, k)) for k in BLOCK_ORDER).lower()
    said += " " + " ".join(text(drawn(b)) for b in screen(BOOKS).blocks).lower()
    for word in ("target", "should", "must", "would have", "would've", "saved", "cost you"):
        assert word not in said, word
    for word in ("best book", "worst book", "your best", "your worst", "ranked"):
        assert word not in said, word


def test_colour_is_for_rupees_only(client):
    html = client.get(HERO).text
    for key in BLOCK_ORDER:
        b = block(html, key)
        assert "num--gain" not in b and "num--loss" not in b, key


def test_with_no_book_at_the_minimum_one_block_says_so():
    # By hand: TINYOIL has 10 same-day trades, under the page's 30, so the page writes up no
    # book. The screen still opens, on one block in the home standard's too-few words (B4).
    s = screen(THIN)
    assert [b.key for b in s.blocks] == ["too-few"]
    assert s.aha.key == "too-few"
    said = text(drawn(s.blocks[0]))
    assert said == (
        "Not enough trades yet 1 smaller book, under 30 same-day trades. "
        "10 trades you opened and closed the same day, in all your books"
    )


def drawn_aha(s) -> str:
    return template_env().get_template(s.aha.aha_partial).render(b=s.aha)


@pytest.mark.parametrize(
    "trips", [BOOKS, PAST, THIN], ids=["under break-even", "past break-even", "too few"]
)
def test_the_aha_always_carries_a_figure_and_a_sentence(trips):
    s = screen(trips)
    assert s.aha.aha_partial, s.aha.key
    paragraphs = re.findall(r"<p\b.*?</p>", drawn_aha(s), re.DOTALL)
    assert len(paragraphs) == 2, s.aha.key
    figure, sentence = paragraphs
    assert 'class="num"' in figure and re.search(r"\d", text(figure)), s.aha.key
    assert len(text(sentence).split()) >= 3, s.aha.key


def test_past_break_even_the_aha_says_the_books_line_and_its_count():
    said = text(drawn_aha(screen(PAST)))
    # By hand: 20 winners of 300, 10 losers of 100; 20 / 30 = 66.7 -> 67 of 100; break-even
    # 100 / 400 = 25 of 100; 42 of 100 above it; 30 same-day trades.
    assert said == (
        "67 of 100 · needs 25 of 100 · 42 of 100 above break-even "
        "Over all 30 same-day trades in this book."
    )


# By hand from BOOKS: WIDGET's 36 trades repeat +100 held 3 min, +100 held 10 min, -1,300 held
# 4 min. 12 losers past ₹1,000; 12 winners and 12 losers closed within 5 minutes. GADGET's 30
# lose 100 at most and are held 10 minutes each: no loser past the line, none closed that fast.
ACROSS = {
    "even-1": (36, "?book=WIDGET+options"),
    "losers-1": (12, "?book=WIDGET+options&big_loss=yes"),
    "quick-1": (24, "?book=WIDGET+options&quick=yes"),
    "even-2": (30, "?book=GADGET+options"),
    "losers-2": (0, None),
    "quick-2": (0, None),
}


def query_of(href: str) -> dict[str, str]:
    return dict(parse_qsl(urlsplit(href).query))


def test_across_books_each_count_is_the_rows_its_link_opens():
    ctx = SF.record_context(BOOKS)
    got = {b.key: b for b in screen(BOOKS).blocks if b.key in ACROSS}
    for key, (count, query) in ACROSS.items():
        b = got[key]
        assert b.trades == count, key
        if query is None:
            assert b.href is None, key
            continue
        assert b.href == f"/mirror/fact/math/trades{query}", key
        assert TL.listing("math", ctx, query_of(b.href), {})["shown"] == count, key


def test_every_line_on_the_screen_differs():
    lines = [
        text(p)
        for b in screen(BOOKS).blocks
        for p in re.findall(r'<p class="body-small hero-behind">.*?</p>', drawn(b), re.DOTALL)
    ]
    assert len(lines) == 4  # the two blocks with none of their own trades draw no line
    assert len(set(lines)) == len(lines)
