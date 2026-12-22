"""TICKET-1246: the hero screen frame, and "Scope into your clock" in it.

The frame stands in for the unbuilt frame ticket (1238) under the founder's ruling of 17 Dec
2026 on this ticket (comment 18355): one route, /scope/hero/<key>; one template,
scope/hero/frame.html; every screen fills the aha at the top, its blocks, "Numbers to
remember" (two or three) and the place for "Set this as my rule", in that order; the screens
are declared in one HEROES tuple in scope_map.py. Entry is one tap from chapter 2 under
"Scope into your clock" (ruling 2). The aha is the block with the largest rupee gap between
the two sides its own page prints, among blocks with enough trades; else the first (ruling 3).

The clock screen's blocks, in the ticket's order: his result by hour of entry for each book,
the weekday-by-hour grid, his first 30 minutes, positions held past the day. Every figure is the
clock page's or Your numbers' for the same period and book: no new calculation (gate 4).

The record is the contract fixture (tests/fixtures/mirror_contract/main.json, made up): 40
same-day WIDGETOIL option trades, 1 to 10 Sep 2026. Counted by hand from the JSON, by the
hour each was opened (IST):
    09:00  14 trades  -6,850
    10:00  21 trades  -13,250
    11:00   4 trades  -3,900    under five: hatched, "few trades"
    12:00   1 trade   -1,000    under five: hatched, "few trades"
  Weekday x hour cells of five or more trades (the grid hatches under five):
    Wednesday 10:00  5 trades  -3,000
    Thursday 10:00   5 trades    -850
  Held past the day: none. First 30 minutes: under the "made money" minimum of 30, so too few.
So the blocks with enough trades on both sides are the clock (10:00 against 09:00, a gap of
13,250 - 6,850 = 6,400) and the grid (Wednesday 10:00 against Thursday 10:00, a gap of
3,000 - 850 = 2,150). The clock's gap is larger: the aha is the clock block, its costlier side
(10:00) first.

The visual rulings of 17 Dec 2026 (rikk) shape the blocks: a headline with the sting first, the
form, "N trades behind this", the figures as a folded table. The folded tables are the clock
page's and Your numbers' own, so the equality tests read them.
"""

from __future__ import annotations

import re
from dataclasses import replace
from decimal import Decimal
from html import unescape

import pytest

from services.production.api import charts
from services.production.api import report_filter as RF
from services.production.api import scope_map as SM

try:
    from services.production.api import heroes as H
except ImportError:  # RED: the frame is not built yet
    H = None

D = Decimal
HERO = "/scope/hero/clock"
BOOK = "WIDGETOIL options"
BLOCK_ORDER = ["by-hour", "grid", "first-30", "overnight"]


def frame():
    assert H is not None, "services.production.api.heroes does not exist"
    return H


def text(html: str) -> str:
    said = re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", " ", html))).strip()
    return re.sub(r" ([,.:])", r"\1", said)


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


def clock_tables(html: str) -> list[str]:
    return re.findall(r'<table class="table clock-book__table">.*?</table>', html, re.DOTALL)


# ---------- the frame: declared in scope_map, built by one builder each ----------


def test_heroes_are_declared_in_one_tuple_in_scope_map():
    assert hasattr(SM, "HEROES"), "scope_map has no HEROES"
    keys = [h.key for h in SM.HEROES]
    assert "clock" in keys and len(keys) == len(set(keys))
    clock = next(h for h in SM.HEROES if h.key == "clock")
    assert clock.title == "Scope into your clock"  # ruling 2's link words
    assert clock.chapter == 2
    assert SM.hero_href("clock") == HERO


def test_every_declared_hero_has_a_builder():
    assert set(frame().BUILDERS) == {h.key for h in SM.HEROES}


def test_an_unknown_hero_is_not_found(client):
    assert client.get("/scope/hero/no-such-screen").status_code == 404


def test_the_frame_fills_its_parts_in_order(client):
    r = client.get(HERO)
    assert r.status_code == 200
    html = r.text
    assert "Scope into your clock" in html
    marks = [
        'data-hero-part="aha"',
        *[f'data-hero-block="{k}"' for k in BLOCK_ORDER],
        'data-hero-part="remember"',
        'data-hero-part="rule"',
    ]
    assert [m for m in marks if m not in html] == []
    at = [html.index(m) for m in marks]
    assert at == sorted(at), "aha, the blocks in the ticket's order, numbers, the rule place"


def test_numbers_to_remember_are_two_or_three_and_each_opens_its_trades(client):
    part = section(client.get(HERO).text, 'data-hero-part="remember"')
    assert "Numbers to remember" in part
    items = re.findall(r"<li\b.*?</li>", part, re.DOTALL)
    assert 2 <= len(items) <= 3
    for item in items:
        assert re.search(r'href="/mirror/fact/[a-z-]+/trades', item), item


def test_the_rule_place_is_shown_and_opens_set_a_rule(client):
    # Since TICKET-1250 the control works: a link to Set a rule, no form of its own here
    # (tests/unit/mirror/test_hero_set_this_as_my_rule.py walks it).
    part = section(client.get(HERO).text, 'data-hero-part="rule"')
    assert "Set this as my rule" in part
    assert "<form" not in part and "<button" not in part
    link = re.search(r'<a class="btn[^"]*" href="/rules/set[^"]*">[^<]*</a>', part).group(0)
    assert "Set this as my rule" in link and "disabled" not in link


# ---------- entry: one tap from chapter 2 ----------


def test_chapter_two_links_to_the_clock_screen(client):
    html = client.get("/mirror/chapter/2").text
    link = re.search(r'<a [^>]*href="/scope/hero/clock"[^>]*>(.*?)</a>', html, re.DOTALL)
    assert link and text(link.group(1)) == "Scope into your clock"


@pytest.mark.parametrize("n", [1, 3, 4])
def test_no_other_chapter_carries_the_clock_link(client, n):
    assert 'href="/scope/hero/clock"' not in client.get(f"/mirror/chapter/{n}").text


def test_signed_out_it_sends_him_to_sign_in(client):
    client.cookies.clear()
    r = client.get(HERO, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/login"


# ---------- gate 4: every figure is the clock page's or Your numbers' ----------


def _numbers_part(html: str) -> list[str]:
    """What a Your numbers section counts: the line saying what it reads, and its rows."""
    return re.findall(
        r'<p class="body-small numbers__thin">.*?</p>|<table class="table numbers__table">.*?</table>',
        html,
        re.DOTALL,
    )


def _grid_table(html: str) -> str:
    return re.search(r'<table class="table ch-table">.*?</table>', html, re.DOTALL).group(0)


def _same_figures(client, query: str = ""):
    hero = client.get(HERO + query).text
    clock = client.get("/mirror/fact/clock").text
    numbers = client.get("/numbers" + query).text
    # The result by hour of entry, each book: the clock page's own table, row for row.
    assert clock_tables(hero) and clock_tables(hero) == clock_tables(clock)
    # The weekday-by-hour grid's figures, its table: Your numbers' own.
    grid = section(hero, 'data-hero-block="grid"')
    assert _grid_table(grid) == _grid_table(section(numbers, 'id="when"'))
    # The first 30 minutes and held past the day: Your numbers' own lines and rows.
    for block, marker in (("first-30", 'id="opening"'), ("overnight", 'id="overnight"')):
        mine = _numbers_part(section(hero, f'data-hero-block="{block}"'))
        assert mine and mine == _numbers_part(section(numbers, marker)), block


def test_every_figure_is_the_clock_pages_or_your_numbers(client):
    _same_figures(client)


def test_under_a_book_filter_every_figure_is_still_theirs(client):
    r = client.get(
        "/mirror/filter",
        params={"period": "all", "book": BOOK, "next": HERO},
        follow_redirects=False,
    )
    assert r.headers["location"] == HERO  # the filter comes back to the screen it was chosen on
    assert RF.COOKIE in client.cookies
    hero = client.get(HERO).text
    assert "report-filter" in hero  # the filter bar is on the screen, as on the clock page
    _same_figures(client)


def test_the_grid_day_chips_answer_on_the_screen_as_on_your_numbers(client):
    _same_figures(client, "?days=other")


def test_an_hour_with_too_few_trades_is_hatched_and_says_so(client):
    block = section(client.get(HERO).text, 'data-hero-block="by-hour"')
    rows = [
        text(m.group(1)) for m in re.finditer(r"<tr><td><a [^>]*>(.*?)</a></td>", block, re.DOTALL)
    ]
    # By hand: 11:00 has 4 trades and 12:00 has 1, under five; 09:00 and 10:00 are not.
    assert rows == ["09:00", "10:00", "11:00 — few trades", "12:00 — few trades"]
    bars = re.search(r'<svg class="ch-diverging".*?</svg>', block, re.DOTALL).group(0)
    assert bars.count('class="chart__hatch"') == 2  # 11:00 and 12:00, never coloured
    assert "Hatched: too few trades, under" in text(block)


def test_the_costliest_hour_leads_and_is_marked(client):
    block = section(client.get(HERO).text, 'data-hero-block="by-hour"')
    said = text(block)
    # By hand: 10:00 is the lowest hour, -13,250.
    assert "Your costliest hour: 10:00, −₹13,250." in said and "13,250" in said
    assert 'class="ch-mark"' in block
    assert "MCX day" in block  # WIDGETOIL is on MCX: its day session is shaded behind 09-12


def test_the_grid_names_and_outlines_its_costliest_slot(client):
    block = section(client.get(HERO).text, 'data-hero-block="grid"')
    # By hand: Monday 09:00 and Monday 10:00 are the lowest cells, -6,000 each over 4 trades
    # (cells under five still count, as the clock's costliest hour does); the earlier hour.
    assert "Your costliest slot: Monday 09:00, −₹6,000." in text(block)
    assert block.count('class="when__mark"') == 1


def test_each_block_says_how_many_trades_it_opens_and_which(client):
    """TICKET-1238 gate 4 changed "N trades behind this" by hand: the line says which trades
    (the founder's note 46, "Behind what?? unclear."). The words are D9's, on that ticket."""
    html = client.get(HERO).text
    for key, line in (
        ("by-hour", "40 trades you opened and closed the same day"),
        ("grid", "40 trades in the grid, by the weekday and hour you opened them"),
        ("first-30", "40 trades in your first 30 minutes and the rest"),
        ("overnight", "40 trades held past the day or closed the same day"),
    ):
        said = text(section(html, f'data-hero-block="{key}"'))
        assert line in said, key
        assert "behind this" not in said, key


def test_every_hour_opens_its_trades(client):
    block = section(client.get(HERO).text, 'data-hero-block="by-hour"')
    hrefs = re.findall(r'<tr><td><a href="([^"]+)"', block)
    assert len(hrefs) == 4
    for href in hrefs:
        assert client.get(unescape(href)).status_code == 200, href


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


# ---------- ruling 3: the aha ----------


def test_the_aha_is_the_block_with_the_largest_gap_among_those_with_enough(client):
    part = section(client.get(HERO).text, 'data-hero-part="aha"')
    assert 'href="#hero-by-hour"' in part
    said = text(part)
    # Its two sides, as the clock page prints them: 10:00 -13,250 over 21, 09:00 -6,850 over 14.
    assert said.index(f"{BOOK} · 10:00") < said.index(f"{BOOK} · 09:00")
    assert "13,250 across 21 trades" in said and "6,850 across 14 trades" in said
    assert 'class="hero-split"' in part


def test_the_rule_place_names_the_ahas_part(client):
    part = section(client.get(HERO).text, 'data-hero-part="rule"')
    assert f"{BOOK} · 10:00" in text(part)


def test_numbers_to_remember_read_the_pages_figures(client):
    said = text(section(client.get(HERO).text, 'data-hero-part="remember"'))
    # By hand: the costliest hour, 10:00, -13,250 over 21; the first 30 minutes, -2,000 over 2,
    # against the rest, -23,000 over 38. Nothing was held past the day, so it is not a number here.
    assert "Your costliest hour" in said and "13,250" in said
    assert "Your first 30 minutes" in said and "2,000" in said and "23,000" in said
    assert "Held past the day" not in said and "overnight" not in said.lower()
    assert "was" not in said.split()  # one reading only: nothing to say it was


def test_a_later_reading_says_what_each_number_was(client, engine):
    """A second reading without t06 (Wednesday 10:00, -2,000): the costliest hour is now
    -13,250 + 2,000 = -11,250 and says it was -13,250; the first 30 minutes didn't move."""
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
        new_raw = m.RawFile(**{**cols(raw), "sha256": "e" * 64})
        sess.add(new_raw)
        sess.flush()
        again = m.Import(
            **{**cols(first), "raw_file_id": new_raw.id, "created_at": datetime.now(UTC)}
        )
        sess.add(again)
        sess.flush()
        for t in sess.scalars(select(m.Trip).where(m.Trip.import_id == first.id)).all():
            if t.trip_id != "t06":
                sess.add(m.Trip(**{**cols(t), "import_id": again.id}))
        sess.commit()
    said = text(section(client.get(HERO).text, 'data-hero-part="remember"'))
    assert re.search(r"11,250\s*was\s*−₹13,250", said), said
    assert re.search(r"2,000\s*was\s*−₹2,000", said), said


def test_was_is_the_same_numbers_earlier_value():
    side = frame().Side(label="x", net=D("-5"), trades=1, href=None, enough=True)
    now = [frame().Remember("a", "A", side), frame().Remember("b", "B", side)]
    before = [frame().Remember("a", "A", replace(side, net=D("-9")))]
    got = frame().with_was(now, before)
    assert [r.was for r in got] == [D("-9"), None]
    assert frame().with_was(now, None) == now


def test_the_split_bar_and_count_meter_place_figures_they_are_given():
    # -100 and +50 from one zero line: the larger fills its half, the other half that.
    assert charts.split_bar([D("-100"), D("50")]) == [
        {"tone": "loss", "width": D("50.0"), "from": "right"},
        {"tone": "gain", "width": D("25.0"), "from": "left"},
    ]
    assert charts.count_meter(3, 12) == {"k": 3, "n": 12, "width": D("25.0")}


def _side(net: str, trades: int = 50, enough: bool = True):
    return frame().Side(label="x", net=D(net), trades=trades, href=None, enough=enough)


def _block(key: str, sides):
    return frame().Block(key=key, title=key, partial="", data={}, sides=sides)


def test_the_aha_rule_picks_the_largest_gap():
    blocks = [
        _block("a", (_side("100"), _side("-100"))),  # gap 200
        _block("b", (_side("-50"), _side("-400"))),  # gap 350
        _block("c", (_side("10"), _side("0"))),  # gap 10
    ]
    assert frame().pick_aha(blocks).key == "b"


def test_a_block_without_enough_trades_on_both_sides_is_not_in_the_running():
    blocks = [
        _block("a", (_side("100"), _side("-100"))),  # gap 200
        _block("b", (_side("5000"), _side("-5000", trades=2, enough=False))),
        _block("c", None),
    ]
    assert frame().pick_aha(blocks).key == "a"


def test_with_no_block_qualifying_the_aha_is_the_first_block():
    blocks = [
        _block("a", None),
        _block("b", (_side("5000"), _side("-5000", trades=2, enough=False))),
    ]
    assert frame().pick_aha(blocks).key == "a"


def test_a_tie_goes_to_the_earlier_block():
    blocks = [
        _block("a", (_side("100"), _side("-100"))),
        _block("b", (_side("-100"), _side("100"))),
    ]
    assert frame().pick_aha(blocks).key == "a"


# ---------- what the screen never says ----------


def test_it_never_says_when_to_trade_or_what_he_missed(client):
    said = text(client.get(HERO).text).lower()
    for words in (
        r"\bshould\b",
        r"\bstop trading\b",
        r"\bmissed\b",
        r"\bwould have\b",
        r"\bcost you\b",
        r"\bsaved?\b",
        r"\bbest hour\b",
        r"\bworst hour\b",
    ):
        assert re.search(words, said) is None, words


# ---------- staging check of 18 Dec 2026: a block that sets trades apart still opens them ----------


def test_a_block_with_trades_set_apart_opens_exactly_the_ones_it_counted():
    rows = [
        {"name": "Held past the day", "net": D(-500), "trades": 2, "href": "/x", "rate": None},
        {"name": "Closed the same day", "net": D(300), "trades": 5, "href": "/y", "rate": None},
    ]
    for key, value in (("overnight", "overnight"), ("first-30", "opening")):
        b = frame()._two_rows(key, "t", "p", {"rows": rows}, 3)
        assert b.href == SM.see_all_href("risk", counted=value), key
        assert b.trades == 7
    # Nothing set apart: every trade, as before.
    assert frame()._two_rows("overnight", "t", "p", {"rows": rows}, 0).href == SM.see_all_href(
        "risk"
    )


@pytest.mark.parametrize("value", ["overnight", "opening"])
def test_the_counted_list_opens_and_holds_the_blocks_trades(client, value):
    # The fixture's 40 trades are all options with a session open, so both blocks count all 40.
    page = text(client.get(SM.see_all_href("risk", counted=value)).text)
    full = text(client.get(SM.see_all_href("risk")).text)
    assert re.search(r"\b40 trades\b", full)
    assert re.search(r"\b40 trades\b", page), value
    assert "Counted in" in page and "Counted in" not in full
