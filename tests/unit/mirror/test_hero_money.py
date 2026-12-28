"""TICKET-1243: "Where your money went", a hero screen in the frame 1246 built.

The gate, as accepted by the founder (comment 18808):
1. Reached from home in one tap, under its line "Scope into your tradebook". It opens on one
   aha, picked by the signed home standard's rule (home_standard_v1.md B3, heroes.pick_aha).
2. Three blocks, in this order: his books as one chart (1223, books_chart); his five best days
   beside his five worst (1224); then one book at a time: its break-even, how long he holds
   winners against losers, and its result by year, from the figures the wins-and-losses page
   prints for that book.
3. It ends on two or three numbers to remember, each a figure a block above prints, and the
   place for "Set this as my rule".
4. Every figure equals the figure its own page prints for the same period and book. Nothing is
   counted a second way. A block with too few trades says so.
Do not: say keep, drop, best or worst of a book; say what trading one book or skipping days
would have made.

The record is the contract fixture (tests/fixtures/mirror_contract/main.json, made up): 40
same-day WIDGETOIL option trades, one book. Counted by hand from the JSON, by the day each
opened (and closed):
    01 Sep  3 trades     -300      07 Sep  8 trades  -12,000
    02 Sep  6 trades   -8,000      08 Sep  4 trades     -500
    03 Sep  4 trades     -200      09 Sep  6 trades   -1,000
    04 Sep  5 trades   -2,000      10 Sep  4 trades   -1,000
Five worst: 07, 02, 04, 09, 10 Sep = -24,000 across 8+6+5+6+4 = 29 trades.
Five best:  03, 01, 08, 09, 10 Sep = -3,000 across 4+3+4+6+4 = 21 trades.
They share 09 and 10 Sep: eight days, under the ten the picture needs, so the two fives are not
apart and the days block is not in the aha's running (too few days). One book, so the books
block has no two sides either: the aha is the first block, the books.
Winners: t01 t07 t16 t27 t31 t35 (6); level: t11 t13; losers: 32. Winners were open 30 30 30 30
20 20 minutes: median 30 min. Losers: eight of 5 min, twenty of 10, then 15 20 30 60: the 16th
and 17th are 10, so the median is 10 min. Win rate 6 of 38 decided = 15.8, so 16 of 100.
"""

from __future__ import annotations

import re
from html import unescape

import pytest

from services.production.api import scope_map as SM
from tests.helpers import worlds

try:
    from services.production.api import heroes as H
except ImportError:  # the frame is on main; kept defensive as the other hero tests are
    H = None

HERO = "/scope/hero/money"
BOOK = "WIDGETOIL options"
BLOCK_ORDER = ["books", "days", "each-book"]
LINK_WORDS = "Scope into your tradebook"  # the gate's line 1
HEADING = "Where your money went"  # the ticket's name for the screen


def text(html: str) -> str:
    said = re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", " ", html))).strip()
    return re.sub(r" ([,.:;)])", r"\1", said)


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


def _reading(engine, mark: str, change, extra=None) -> None:
    """A second reading of the same made-up record, as a new import (trips are insert-only):
    `change(row)` edits each trip's row in place; `extra(row)` returns more rows to add."""
    from datetime import UTC, datetime

    from sqlalchemy import select

    from services.production.db import models as m
    from services.production.db.session import make_session

    with make_session(engine) as sess:
        first = sess.scalars(select(m.Import)).one()
        raw = sess.get(m.RawFile, first.raw_file_id)
        cols = lambda row: {  # noqa: E731
            c.name: getattr(row, c.name) for c in row.__table__.columns if c.name != "id"
        }
        new_raw = m.RawFile(**{**cols(raw), "sha256": mark * 64})
        sess.add(new_raw)
        sess.flush()
        again = m.Import(
            **{**cols(first), "raw_file_id": new_raw.id, "created_at": datetime.now(UTC)}
        )
        sess.add(again)
        sess.flush()
        for t in sess.scalars(select(m.Trip).where(m.Trip.import_id == first.id)).all():
            row = {**cols(t), "import_id": again.id}
            change(row)
            sess.add(m.Trip(**row))
            for more in extra(dict(row)) if extra else []:
                sess.add(m.Trip(**more))
        sess.commit()


def _second_book(engine) -> None:
    """Moves t01-t10 (01-03 Sep: -300, -8,000, -100 of 03 Sep's -200) to a made-up second
    underlying, WIDGETGAS, so the record has two option books."""
    moved = {f"t{n:02d}" for n in range(1, 11)}

    def change(row):
        if row["trip_id"] in moved:
            row["symbol"] = "WIDGETGAS"

    _reading(engine, "b", change)


def _a_year_earlier(engine) -> None:
    """Every trip again, a year earlier (made up): 2025 and 2026 each hold the same 40 trades,
    38 decided, past the 30 a year's rate needs, so the book has two counted years."""

    def earlier(row):
        from datetime import timedelta

        year = timedelta(days=365)
        return [
            {
                **row,
                "trip_id": row["trip_id"] + "y",
                "trading_day": "2025" + row["trading_day"][4:],
                "entry_ts": row["entry_ts"] - year,
                "exit_ts": row["exit_ts"] - year,
            }
        ]

    _reading(engine, "c", lambda row: None, earlier)


# ---------- gate 1: declared, and one tap from home ----------


def test_money_is_declared_for_chapter_one():
    hero = SM.HERO.get("money")
    assert hero is not None, "scope_map.HEROES has no money screen"
    assert hero.title == LINK_WORDS
    assert hero.screen_title == HEADING
    assert hero.chapter == 1
    assert "money" in H.BUILDERS


def test_home_links_to_the_screen_in_one_tap(client):
    html = client.get("/mirror").text
    links = re.findall(r'<a [^>]*href="/scope/hero/money"[^>]*>(.*?)</a>', html, re.DOTALL)
    # Moved by hand (rikk's seventh review of Scope home, 26 Dec 2026): the dial's centre (Basics) is the one tap, on both dials (1242);
    # the link in words under the books was a second way to the same page and left home.
    centre = [a for a in links if "scope__centre-hit" in a]
    words = [a for a in links if "scope__centre-hit" not in a]
    assert len(centre) == 2 and words == [], links


def test_the_link_sits_under_the_books(client):
    # Moved by hand (rikk's seventh review of Scope home, 26 Dec 2026): no link in words sits under the books any more.
    html = client.get("/mirror").text
    assert 'class="body-small home__hero"' not in html


def test_the_samples_home_links_to_the_samples_screen(engine):
    """1238's gate 3: the sample reaches every hero screen, this one from its home too."""
    html = worlds.signed_out().get("/sample").text
    links = re.findall(r'<a [^>]*href="/sample/hero/money"[^>]*>(.*?)</a>', html, re.DOTALL)
    # Moved by hand (rikk's seventh review of Scope home, 26 Dec 2026): the sample's home reaches it through its dial's centre.
    centre = [a for a in links if "scope__centre-hit" in a]
    words = [a for a in links if "scope__centre-hit" not in a]
    assert centre and words == [], links


def test_chapter_one_links_to_the_screen(client):
    html = client.get("/mirror/chapter/1").text
    link = re.search(r'<a [^>]*href="/scope/hero/money"[^>]*>(.*?)</a>', html, re.DOTALL)
    assert link and text(link.group(1)) == LINK_WORDS


def test_the_screen_is_headed_with_its_name(client):
    r = client.get(HERO)
    assert r.status_code == 200
    title = re.search(r'<h1 class="title">(.*?)</h1>', r.text, re.DOTALL)
    assert title and text(title.group(1)) == HEADING


def test_the_frame_fills_its_parts_in_the_tickets_order(client):
    html = client.get(HERO).text
    marks = [
        'data-hero-part="aha"',
        *[f'data-hero-block="{k}"' for k in BLOCK_ORDER],
        'data-hero-part="remember"',
        'data-hero-part="rule"',
    ]
    assert [m for m in marks if m not in html] == []
    at = [html.index(m) for m in marks]
    assert at == sorted(at)


# ---------- block 1: the books as one chart (1223), home's own ----------


def test_books_block_is_homes_books_chart(client):
    hero = block(client.get(HERO).text, "books")
    home = section(client.get("/mirror").text, 'class="books-chart"')
    chart = re.search(r'<ol class="books-chart__rows".*?</ol>', home, re.DOTALL)
    assert chart, "home draws no books chart"
    assert chart.group(0) in hero
    assert text(home) in text(hero)


def test_books_block_opens_every_trade(client):
    said = text(block(client.get(HERO).text, "books"))
    assert "40 trades in every book on the chart" in said  # the words proposed for D9


# ---------- block 2: five best days beside five worst (1224) ----------


def test_days_block_prints_both_pages_sums(client):
    hero = block(client.get(HERO).text, "days")
    said = text(hero)
    # By hand (the docstring): the worst five -24,000 across 29; the best five -3,000 across 21.
    assert "Your worst trading days: −₹24,000 · 29 trades (too few days)" in said
    assert "Your best trading days: −₹3,000 · 21 trades (too few days)" in said
    worst = text(client.get("/mirror/fact/worst-days").text)
    best = text(client.get("/mirror/fact/best-days").text)
    assert "−₹24,000" in worst and "−₹3,000" in best
    assert 'href="/mirror/fact/worst-days/trades"' in hero
    assert 'href="/mirror/fact/best-days/trades"' in hero


def test_days_block_says_the_picture_needs_ten_days(client):
    said = text(block(client.get(HERO).text, "days"))
    assert "The picture of your ten days needs ten trading days. You have 8." in said


# ---------- block 3: each book, as the wins-and-losses page prints it ----------


def _math_paragraph(page: str, starts: str) -> str:
    m = re.search(rf'<p class="body">{starts}.*?</p>', page, re.DOTALL)
    assert m, starts
    return text(m.group(0))


def test_each_book_prints_the_math_pages_break_even_and_holds(client):
    hero = text(block(client.get(HERO).text, "each-book"))
    page = client.get("/mirror/fact/math").text
    assert BOOK in hero
    for starts in ("Break even at", "Losers were open a median", "Winners were open a median"):
        assert _math_paragraph(page, starts) in hero
    # By hand: winners' median 30 min, losers' 10 min.
    assert "Winners were open a median 30 min" in hero
    assert "Losers were open a median 10 min" in hero


def test_each_book_holds_are_ink_bars(client):
    hero = block(client.get(HERO).text, "each-book")
    bars = section(hero, 'class="hero-ink"')
    assert bars.count('class="hero-ink__fill"') == 2  # winners, losers
    assert "gain" not in bars and "loss" not in bars


def test_each_book_by_year_is_the_math_pages_table(client):
    hero = block(client.get(HERO).text, "each-book")
    page = client.get("/mirror/fact/math").text
    table = re.compile(r'<table class="table math__table" data-table="years">.*?</table>', re.S)
    assert table.search(page).group(0) == table.search(hero).group(0)


def test_each_book_has_its_rate_against_break_even(client):
    said = text(block(client.get(HERO).text, "each-book"))
    # By hand: 6 of 38 decided trades won, 15.8, so 16 of 100.
    assert "16 of 100" in said
    assert f"40 trades in your {BOOK} book" in said  # the words proposed for D9


def test_a_book_with_too_few_trades_says_so(client, engine):
    _second_book(engine)
    hero = block(client.get(HERO).text, "each-book")
    gas = section(hero, 'data-hero-book="WIDGETGAS options"')
    assert "not enough trades to say" in text(gas)
    assert '<p class="body">Break even at' not in gas  # the sentence; the table heads a column so


# ---------- the aha, numbers to remember, the rule place ----------


def test_with_no_block_having_enough_the_aha_is_the_first(client):
    part = section(client.get(HERO).text, 'data-hero-part="aha"')
    assert 'href="#hero-books"' in part


def test_numbers_to_remember_are_each_one_card(client):
    part = section(client.get(HERO).text, 'data-hero-part="remember"')
    items = re.findall(r"<li\b.*?</li>", part, re.DOTALL)
    said = [text(i) for i in items]
    # By hand: the five worst days -24,000 across 29, the five best -3,000 across 21; one book,
    # so no book card. Each card is its number, what it is of and its trades: no second side.
    assert said == [
        "Your worst trading days −₹24,000 29 trades (too few days).",
        "Your best trading days −₹3,000 21 trades (too few days).",
    ]
    for item in items:
        assert re.search(r'href="/mirror/fact/[a-z-]+/trades', item), item


def test_the_aha_sentence_is_said_once(client, engine):
    """With a year earlier the record has 16 days, so the ten are apart and the days block is
    the aha (the books block has one book). By hand: the worst five are 07, 02 Sep of each year
    and 04 Sep 2026 (by date, the earlier first on a tie: 04 Sep 2025 is earlier, so it is 04 Sep
    2025): -12,000 x2, -8,000 x2, -2,000 = -42,000."""
    _a_year_earlier(engine)
    html = client.get(HERO).text
    aha = section(html, 'data-hero-part="aha"')
    assert 'href="#hero-days"' in aha
    sentence = text(re.search(r'<p class="mirror hero-pair">.*?</p>', aha, re.DOTALL).group(0))
    assert sentence.startswith("Your worst trading days: −₹42,000 across")
    said = text(html)
    assert said.count(sentence) == 1
    assert "₹" not in text(section(html, 'data-hero-part="rule"'))
    days = block(html, "days")
    assert "hero-pair" not in days  # block 2: a plain heading, then the bars


def test_the_ten_days_show_their_figures_as_a_table(client, engine):
    _a_year_earlier(engine)
    days = block(client.get(HERO).text, "days")
    assert '<div class="hero-days__picture">' in days
    assert "The ten days, as numbers" in days
    assert "Tap a day to see its trades" in text(days)


# ---------- by year: a chart only with two years ----------


def test_one_year_is_the_table_and_a_line(client):
    hero = block(client.get(HERO).text, "each-book")
    assert 'class="wg-years"' not in hero
    assert "More years show here once your file spans them." in text(hero)
    assert 'data-table="years"' in hero


def test_two_years_keep_the_chart(client, engine):
    _a_year_earlier(engine)
    hero = block(client.get(HERO).text, "each-book")
    assert 'class="wg-years"' in hero
    assert "More years show here" not in text(hero)
    years = section(hero, 'data-table="years"')
    rows = re.findall(r'<tr[^>]*><td class="table__text">(\d{4})', years)
    assert rows == ["2025", "2026"]


def test_two_books_remember_the_book_home_prints_lowest(client, engine):
    """Two books: WIDGETGAS (t01-t10) and WIDGETOIL (t11-t40). By hand: t01-t09 are 01 and 02
    Sep (-300 - 8,000 = -8,300) and t10 is -100: WIDGETGAS -8,400 across 10 trades;
    WIDGETOIL -25,000 + 8,400 = -16,600 across 30. Ten trades are under the 20 a book needs
    for a row of its own (metrics.NAMED_BOOK_MINIMUM), so home prints WIDGETGAS as "Other
    options"."""
    _second_book(engine)
    html = client.get(HERO).text
    part = section(html, 'data-hero-part="remember"')
    said = [text(i) for i in re.findall(r"<li\b.*?</li>", part, re.DOTALL)]
    assert said[2].startswith("WIDGETOIL options −₹16,600")
    assert said[2].endswith("30 trades (too few trades).")
    home = text(client.get("/mirror").text)
    assert "−₹16,600" in home and "−₹8,400" in home


def test_the_rule_place_follows_the_numbers(client):
    html = client.get(HERO).text
    rule = section(html, 'data-hero-part="rule"')
    assert "Set this as my rule" in rule


# ---------- the do-not list ----------


@pytest.mark.parametrize(
    "words",
    ["would have", "would've", "keep ", "drop ", "best book", "worst book", "skipping"],
)
def test_no_keep_drop_or_would_have(client, engine, words):
    _second_book(engine)
    said = text(client.get(HERO).text).lower()
    assert words not in said
