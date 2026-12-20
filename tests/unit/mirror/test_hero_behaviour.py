"""TICKET-1247: "Scope into your behaviour", a hero screen in the frame 1246 built.

Rulings relied on (on 1246, 17 Dec 2026): 18355 (frame, entry, order and aha) and 18359 (the
visual rulings). Entry is one tap from chapter 3 under "Scope into your behaviour" (18355.2).
The blocks come in the ticket's order (18355.3): his days by how many trades he took, his
busiest day, the day after a big day, his longest losing run. The aha is the block with the
largest rupee gap between the two sides its own page prints, among blocks with enough; else the
first. Forms (18359): diverging bars for the day groups; a count pair and the story lines for the
busiest day; the day after a big day beside his other days; a staircase for the run, with the
costliest run beside it where it differs.

Gate 4: every figure equals the figure its own page prints (Your numbers, the busiest-day,
next-day and run pages) for the same period and book. No new calculation.

The record is the contract fixture (tests/fixtures/mirror_contract/main.json, made up): 40
same-day WIDGETOIL option trades. Counted by hand from the JSON, by the day each closed:
    01 Sep  3 trades     -300      08 Sep  4 trades    -500
    02 Sep  6 trades   -8,000      09 Sep  6 trades  -1,000
    03 Sep  4 trades     -200      10 Sep  4 trades  -1,000
    04 Sep  5 trades   -2,000
    07 Sep  8 trades  -12,000
Day counts sorted: 3 4 4 4 5 6 6 8. Your numbers cuts at the third and two-thirds days: the 3rd
(4) and the 6th (6). So:
    3-4 trades:  01, 03, 08, 10 Sep   4 days  15 trades  -300-200-500-1,000   = -2,000
    5-6 trades:  02, 04, 09 Sep       3 days  17 trades  -8,000-2,000-1,000  = -11,000
    7 or more:   07 Sep               1 day    8 trades                       = -12,000
Each group has under 30 days (Your numbers' "Too few"), so each bar is hatched, and the day
block is not in the aha's running. The busiest day is 07 Sep: 8 trades, -12,000; the usual day
is the median of 3 4 4 4 5 6 6 8 = 4.5. The longest losing run: t17, t18 (04 Sep, -1,000 each),
then t19-t26 (07 Sep: -1,000 -1,000 -2,000 -2,000 -2,000 -2,000 -1,000 -1,000), 10 losses,
-14,000; stepping down -1,000 -2,000 -3,000 -4,000 -6,000 -8,000 -10,000 -12,000 -13,000
-14,000. It is also the costliest. No block prints two rupee sides with enough, so the aha is
the first block.
"""

from __future__ import annotations

import re
from decimal import Decimal
from html import unescape

import pytest

from services.production.api import charts
from services.production.api import report_filter as RF
from services.production.api import scope_map as SM

try:
    from services.production.api import heroes as H
except ImportError:  # the frame is on the base branch; kept defensive as 1246's test is
    H = None

D = Decimal
HERO = "/scope/hero/behaviour"
BOOK = "WIDGETOIL options"
BLOCK_ORDER = ["day-trades", "busiest", "next-day", "run"]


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


def _read_again(engine, mark: str, changed: dict) -> None:
    """A second reading of the same made-up record, as a new import (trips are insert-only):
    each trip in `changed` is left out (None) or carries the new net and gross given."""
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
            if t.trip_id in changed and changed[t.trip_id] is None:
                continue
            row = {**cols(t), "import_id": again.id}
            if t.trip_id in changed:
                row.update(net=changed[t.trip_id], gross=changed[t.trip_id])
            sess.add(m.Trip(**row))
        sess.commit()


# ---------- declared, and one tap from chapter 3 ----------


def test_behaviour_is_declared_for_chapter_three():
    hero = SM.HERO.get("behaviour")
    assert hero is not None, "scope_map.HEROES has no behaviour screen"
    assert hero.title == "Scope into your behaviour"  # ruling 18355.2's link words
    assert hero.chapter == 3
    assert "behaviour" in H.BUILDERS


def test_chapter_three_links_to_the_behaviour_screen(client):
    html = client.get("/mirror/chapter/3").text
    link = re.search(r'<a [^>]*href="/scope/hero/behaviour"[^>]*>(.*?)</a>', html, re.DOTALL)
    assert link and text(link.group(1)) == "Scope into your behaviour"


@pytest.mark.parametrize("n", [1, 2, 4])
def test_no_other_chapter_carries_the_behaviour_link(client, n):
    assert 'href="/scope/hero/behaviour"' not in client.get(f"/mirror/chapter/{n}").text


def test_the_frame_fills_its_parts_in_the_tickets_order(client):
    r = client.get(HERO)
    assert r.status_code == 200
    html = r.text
    marks = [
        'data-hero-part="aha"',
        *[f'data-hero-block="{k}"' for k in BLOCK_ORDER],
        'data-hero-part="remember"',
        'data-hero-part="rule"',
    ]
    assert [m for m in marks if m not in html] == []
    at = [html.index(m) for m in marks]
    assert at == sorted(at)


# ---------- block 1: days by how many trades (Your numbers' groups) ----------


def _numbers_day_table(html: str) -> str:
    return re.search(r'<table class="table numbers__table">.*?</table>', html, re.DOTALL).group(0)


def test_day_groups_are_your_numbers_own_table(client):
    hero = block(client.get(HERO).text, "day-trades")
    numbers = section(client.get("/numbers").text, 'id="day-trades"')
    assert _numbers_day_table(hero) == _numbers_day_table(numbers)


def test_day_groups_lead_with_the_most_and_the_quietest(client):
    said = text(block(client.get(HERO).text, "day-trades"))
    assert "Your days with the most trades (7 or more trades): 1 day, −₹12,000." in said
    assert "Your quietest (3–4 trades): 4 days, −₹2,000." in said


def test_day_groups_are_diverging_bars_hatched_when_too_few(client):
    hero = block(client.get(HERO).text, "day-trades")
    bars = re.search(r'<svg class="ch-diverging".*?</svg>', hero, re.DOTALL).group(0)
    # By hand: every group has under 30 days, so all three bars are hatched, none coloured.
    assert bars.count('class="chart__hatch"') == 3
    assert "ch-bar--loss" not in bars and "ch-bar--gain" not in bars
    assert "Hatched: too few days, under 30 in the group." in text(hero)
    assert "40 trades on your days in these groups" in text(hero)  # TICKET-1238 gate 4, by hand


# ---------- block 2: the busiest day (the busiest page's own words) ----------


def test_busiest_day_is_a_count_pair_in_ink_with_its_page_figures(client):
    html = client.get(HERO).text
    hero = block(html, "busiest")
    said = text(hero)
    # By hand: 8 trades on 07 Sep, against the usual (median) 4.5.
    assert "8 trades, against your usual 4.5" in said
    pair = section(hero, 'class="hero-ink"')
    assert "num--gain" not in pair and "num--loss" not in pair  # counts are ink
    assert "−₹12,000" in said  # the day's result, as the busiest page says it
    assert "8 trades you opened and closed on your busiest day" in said
    assert 'href="/mirror/fact/busiest/trades"' in hero


def test_busiest_day_tells_the_busiest_pages_story(client):
    hero = block(client.get(HERO).text, "busiest")
    page = client.get("/mirror/fact/busiest").text
    story = [p for p in re.findall(r'<p class="mirror">.*?</p>', page, re.DOTALL) if p in hero]
    said = [text(p) for p in story]
    assert len(said) == 3, said
    assert said[0].startswith("07 Sep 2026: 8 trades.")
    assert said[-1] == "All 8 trades that day: −₹12,000."


# ---------- block 3: the day after a big day (the next-day page's own figures) ----------


def _next_day_table(html: str) -> str:
    return re.search(
        r'<table class="table"><thead><tr><th></th><th class="table__num">Days</th>.*?</table>',
        html,
        re.DOTALL,
    ).group(0)


def test_next_day_is_the_next_day_pages_line_and_table(client):
    hero = block(client.get(HERO).text, "next-day")
    page = client.get("/mirror/fact/next-day").text
    line = text(re.search(r'<p class="mirror">On the days after.*?</p>', page, re.DOTALL).group(0))
    assert line in text(hero)
    assert _next_day_table(hero) == _next_day_table(page)
    assert (
        "37 trades on the days after your best days, your worst days and your other days"
        in text(hero)
    )


def test_next_day_bars_are_ink(client):
    hero = block(client.get(HERO).text, "next-day")
    bars = section(hero, 'class="hero-ink"')
    assert bars.count('class="hero-ink__fill"') == 3  # after best, after worst, other days
    assert "gain" not in bars and "loss" not in bars


# ---------- block 4: the longest losing run, a staircase ----------


def test_the_run_leads_with_its_pages_title(client):
    hero = block(client.get(HERO).text, "run")
    page = client.get("/mirror/fact/run").text
    title = text(re.search(r'<h1 class="title fact__title">(.*?)</h1>', page, re.DOTALL).group(1))
    assert title == (
        "10 losses in a row, across 2 days: 04 Sep 2026 to 07 Sep 2026, WIDGETOIL options, −₹14,000."
    )
    assert title in text(hero)
    assert "10 trades in your longest losing run" in text(hero)
    assert 'href="/mirror/fact/run/trades"' in hero


def test_the_run_steps_down_trade_by_trade(client):
    hero = block(client.get(HERO).text, "run")
    stairs = re.search(r'<svg class="ch-staircase".*?</svg>', hero, re.DOTALL).group(0)
    assert stairs.count('class="ch-step ch-step--loss"') == 10
    table = re.search(r'<table class="table hero-stairs__table">.*?</table>', hero, re.DOTALL)
    rows = re.findall(r"<tr>(.*?)</tr>", table.group(0), re.DOTALL)[1:]
    running = [text(re.findall(r"<td[^>]*>(.*?)</td>", r, re.DOTALL)[-1]) for r in rows]
    # By hand, from the JSON: the run's running result, trade by trade.
    assert running == [
        "−₹1,000",
        "−₹2,000",
        "−₹3,000",
        "−₹4,000",
        "−₹6,000",
        "−₹8,000",
        "−₹10,000",
        "−₹12,000",
        "−₹13,000",
        "−₹14,000",
    ]


def test_the_run_says_when_it_is_also_the_costliest(client):
    said = text(block(client.get(HERO).text, "run"))
    assert (
        "Your longest run is also your costliest: 10 losses, 04 Sep 2026 to 07 Sep 2026, "
        "WIDGETOIL options, −₹14,000." in said
    )
    assert 'id="hero-run-costliest"' not in block(client.get(HERO).text, "run")


def test_a_costlier_shorter_run_is_drawn_beside_the_longest(client, engine):
    """t06 (02 Sep) made -20,000 instead of -2,000: the run t02-t06 (5 losses: -400 -400 -1,000
    -1,500 -20,000 = -23,300) is now the costliest; the longest is still the 10 above."""
    _read_again(engine, "1", {"t06": D("-20000")})
    hero = block(client.get(HERO).text, "run")
    page = client.get("/mirror/fact/run").text
    line = re.search(r"Your costliest run: .*?</p>", page, re.DOTALL).group(0)
    assert "−₹23,300" in text(line)
    costliest = section(hero, 'id="hero-run-costliest"')
    assert text(line).rstrip(".") in text(costliest)
    stairs = re.search(r'<svg class="ch-staircase".*?</svg>', costliest, re.DOTALL).group(0)
    assert stairs.count("ch-step--loss") == 5


def test_the_staircase_places_the_steps_it_is_given():
    svg = str(charts.staircase([(D("-1000"), D("-1000")), (D("500"), D("-500"))], label="x"))
    assert svg.count('class="ch-step ch-step--loss"') == 1
    assert svg.count('class="ch-step ch-step--gain"') == 1
    assert 'aria-label="x"' in svg


# ---------- the aha, numbers to remember, the rule place ----------


def test_with_no_block_having_enough_the_aha_is_the_first(client):
    part = section(client.get(HERO).text, 'data-hero-part="aha"')
    assert 'href="#hero-day-trades"' in part
    said = text(part)
    assert "7 or more trades: −₹12,000 across 8 trades (too few days)." in said
    assert "3–4 trades: −₹2,000 across 15 trades (too few days)." in said


def test_numbers_to_remember_read_the_pages_figures(client):
    part = section(client.get(HERO).text, 'data-hero-part="remember"')
    items = re.findall(r"<li\b.*?</li>", part, re.DOTALL)
    assert len(items) == 3
    said = [text(i) for i in items]
    assert said[0].startswith("Your days with the most trades −₹12,000")
    assert said[1].startswith("Your longest losing run −₹14,000")
    assert said[2].startswith("Your busiest day −₹12,000")
    for item in items:
        assert re.search(r'href="/mirror/fact/[a-z-]+/trades', item), item
    assert "was" not in text(part).split()


def test_a_later_reading_says_what_each_number_was(client, engine):
    """A second reading without t26 (07 Sep, -1,000): 07 Sep has 7 trades; the cut points stay
    4 and 6, so "7 or more" is -11,000 (was -12,000); the run is 9 losses, -13,000 (was
    -14,000); the busiest day is 07 Sep, -11,000 (was -12,000)."""
    _read_again(engine, "e", {"t26": None})
    said = text(section(client.get(HERO).text, 'data-hero-part="remember"'))
    assert re.search(r"11,000\s*was\s*−₹12,000", said), said
    assert re.search(r"13,000\s*was\s*−₹14,000", said), said


def test_the_rule_place_names_the_ahas_part(client):
    part = section(client.get(HERO).text, 'data-hero-part="rule"')
    assert "7 or more trades" in text(part)
    assert "Set this as my rule" in part and "<form" not in part


# ---------- gate 4 under a book filter; links; what it never says ----------


def test_under_a_book_filter_every_figure_is_still_its_pages(client):
    r = client.get(
        "/mirror/filter",
        params={"period": "all", "book": BOOK, "next": HERO},
        follow_redirects=False,
    )
    assert r.headers["location"] == HERO
    assert RF.COOKIE in client.cookies
    html = client.get(HERO).text
    numbers = section(client.get("/numbers").text, 'id="day-trades"')
    assert _numbers_day_table(block(html, "day-trades")) == _numbers_day_table(numbers)
    assert _next_day_table(block(html, "next-day")) == _next_day_table(
        client.get("/mirror/fact/next-day").text
    )


def test_every_link_on_the_screen_opens(client):
    html = client.get(HERO).text
    body = html[html.index('data-hero-part="aha"') :]
    hrefs = {
        unescape(h)
        for h in re.findall(r'href="([^"#]+)"', body)
        if h.startswith(("/mirror", "/scope"))
    }
    assert hrefs
    for href in sorted(hrefs):
        assert client.get(href).status_code == 200, href


def test_it_never_names_a_cause_or_says_how_many_to_take(client):
    said = text(client.get(HERO).text).lower()
    for words in (
        r"overtrad",
        r"\btilt",
        r"disciplin",
        r"revenge",
        r"\bshould\b",
        r"\btoo many\b",
        r"\bwould have\b",
        r"\bcost you\b",
        r"\bsaved?\b",
        r"\bhabit\b",
    ):
        assert re.search(words, said) is None, words
    main = client.get(HERO).text
    assert "%" not in text(main[main.index('data-hero-part="aha"') :])


def test_busiest_days_count_bars_carry_their_figures_as_a_folded_table(client):
    # Staging check of 18 Dec 2026: the ink bars had no "As numbers" table under them.
    hero = block(client.get(HERO).text, "busiest")
    folded = re.search(r'<details class="hero-numbers"[^>]*>(.*?)</details>', hero, re.DOTALL)
    assert folded and "As numbers" in folded.group(1), "no folded table"
    said = text(folded.group(1))
    assert "Your busiest day 8" in said and "Your usual day 4.5" in said
