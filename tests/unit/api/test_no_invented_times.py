"""TICKET-1455: a record with no trade times shows no time it doesn't have.

Dhan's Global Transactions file gives each row its day, written at midnight, and no time. On
such a record Home said "Scalper · 0 min median hold · 00:00–01:00 busiest hour", Scope's Start
here said "Monday 00:00", and the hold-time page put every trade under "Under 5 minutes". The
figures that need a time read only the trades whose times the file gave (``mx.has_times``);
with none, each says the field is not in the file (1304's words, as 1464 names the field).

The records are made up (tests/helpers/timeless_record.py), every figure below worked by hand
from its rows before the code was run.
"""

from __future__ import annotations

import re
from html import unescape

import pytest

from tests.helpers import timeless_record as TR
from tests.helpers.form_token import token_for
from tests.helpers.upload import upload_client

NO_TIMES = "Not in your file: trade times"  # the state's own tag on every fact page (1464)
CHIP_SAID = "No trade times"  # a Home chip's value in its place (1464)

HREF = re.compile(r'href="(/[^"#]*)"')
MIDNIGHT = re.compile(r"\b00:00\b")
HOUR = re.compile(r"\b\d{2}:00\b")
MINUTES = re.compile(r"\b\d+ min\b")


def _text(html: str) -> str:
    html = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", html, flags=re.S)
    return re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", " ", html)))


def _upload(client, files: list[tuple[str, str]]):
    response = client.post(
        "/upload",
        data={"csrf_token": token_for(client), "broker": "dhan"},
        files=[("file", (name, body.encode(), "text/csv")) for name, body in files],
        follow_redirects=False,
    )
    assert response.status_code == 303, response.text[:400]
    return client


@pytest.fixture()
def timeless(engine):
    """A Global Transactions record: 36 contract-days, every one at midnight."""
    return _upload(upload_client(engine), [("global.csv", TR.GLOBAL_TEXT)])


@pytest.fixture()
def mixed(engine):
    """Both Dhan files: 6 to 9 Apr from the trade-level file (8 trades with times), the other
    8 days from Global (24 contract-days with no times)."""
    return _upload(
        upload_client(engine),
        [
            ("TRADE_HISTORY_CSV_made_up.csv", TR.MIXED_TRADE_TEXT),
            ("global.csv", TR.GLOBAL_TEXT),
        ],
    )


def _id_strip(html: str) -> str:
    """Home's trader ID strip: the style word and its chips, up to the KPIs."""
    found = re.search(r'<div class="hs-id">(.*?)<div class="hs-kpis">', html, flags=re.S)
    assert found is not None, "Home drew no ID strip"
    return _text(found.group(1))


# ---------- gate 1: Home's top row ----------


def test_home_says_no_median_hold_no_busiest_hour_and_no_style_from_hold(timeless):
    strip = _id_strip(timeless.get("/").text)
    assert not MINUTES.search(strip), strip
    assert not HOUR.search(strip), strip
    for style in ("Scalper", "Intraday"):
        assert style not in strip, strip
    # The hold, the hour and the style each say the signed words in place of a figure.
    assert strip.count(CHIP_SAID) == 3, strip
    assert "median hold" in strip and "busiest hour" in strip


# ---------- gate 2: Scope's Start here, the edge, the clock and the hold-time page ----------


def test_scopes_start_here_and_the_clock_name_no_hour(timeless):
    for path in ("/mirror", "/scope/hero/clock", "/"):
        page = _text(timeless.get(path).text)
        assert not MIDNIGHT.search(page), (path, MIDNIGHT.search(page))


def test_the_hold_time_page_puts_no_trade_under_five_minutes(timeless):
    page = timeless.get("/mirror/fact/held").text
    text = _text(page)
    assert NO_TIMES in text
    assert "held__row" not in page, "the rows by hold were drawn"
    assert not MINUTES.search(text), MINUTES.search(text)


def test_the_trade_list_offers_no_hour_a_file_gave_no_time_for(timeless):
    page = _text(timeless.get("/mirror/fact/risk/trades?opened=monday&hour=0").text)
    assert not MIDNIGHT.search(page)
    page = _text(timeless.get("/mirror/fact/held/trades?held=under-5-min").text)
    assert "Under 5 minutes" not in page


# ---------- gate 3: the sweep ----------

SURFACES = (
    "/",
    "/mirror",
    "/numbers",
    "/scope/hero/clock",
    "/scope/hero/money",
    "/mirror/chapter/1",
    "/mirror/chapter/2",
    "/mirror/chapter/3",
    "/mirror/fact/held",
    "/mirror/fact/clock",
    "/mirror/fact/math",
    "/mirror/fact/busiest",
    "/mirror/fact/worst-days",
    "/mirror/fact/risk/trades",
)
"""The report's pages the walk starts from and must reach; it follows every link on them."""

NOT_THE_REPORT = ("/static", "/logout", "/sample", "/admin", "/api", "/rules", "/budget")
"""Not the report: the rule-setting pages offer hours to set a rule at, which are choices, not
figures from his file; the rest are no page of his record."""


def _walk(client, limit: int = 400) -> dict[str, str]:
    seen: set[str] = set()
    todo = list(SURFACES)
    pages: dict[str, str] = {}
    while todo and len(seen) < limit:
        url = unescape(todo.pop(0))
        if url in seen or url.startswith(NOT_THE_REPORT) or "export" in url:
            continue
        seen.add(url)
        response = client.get(url, follow_redirects=False)
        if response.status_code != 200 or "text/html" not in response.headers["content-type"]:
            continue
        pages[url] = response.text
        todo += [h for h in HREF.findall(response.text) if h not in seen]
    return pages


def test_no_page_of_the_report_shows_midnight_or_a_hold_in_minutes(timeless):
    pages = _walk(timeless)
    walked = {url.split("?")[0] for url in pages}
    assert set(SURFACES) <= walked, sorted(set(SURFACES) - walked)
    assert len(pages) > 60, "the walk reached too little of the report"
    found = {
        url: (m.group(0), text[max(0, m.start() - 60) : m.end() + 20])
        for url, html in pages.items()
        if (m := MIDNIGHT.search(text := _text(html)) or MINUTES.search(text))
    }
    assert not found, found


# ---------- gate 4: a record that mixes timed and timeless days ----------


def test_home_counts_the_timed_trades_only_and_says_what_it_leaves_out(mixed):
    strip = _id_strip(mixed.get("/").text)
    # 8 timed trades: 4 held 10:05-10:35 (30 min) and 4 held 13:10-14:40 (90 min). The median
    # of 8 is the 4th of them sorted, 30 min; the hours opened are 10 four times and 13 four
    # times, a tie, which goes to the earlier: 10:00-11:00. 30 min is 15 minutes or more.
    assert "30 min" in strip, strip
    assert "10:00–11:00" in strip, strip
    assert "Intraday" in strip, strip
    # The other 8 days are 3 Global rows each: 24 contract-days with no times.
    assert f"{TR.UNTIMED_DAYS} contract-days with no times are left out." in strip, strip


def test_the_hold_time_page_counts_the_timed_trades_only(mixed):
    page = mixed.get("/mirror/fact/held").text
    rows = dict(
        re.findall(r"<tr><td>([^<]+)</td><td class=\"table__num\">(?:<a [^>]*>)?([\d,]+)", page)
    )
    # 1800 s is not under 30 minutes (HALF_HOUR), so both holds sit in "30 minutes to 2 hours".
    assert rows.get("30 minutes to 2 hours") == str(TR.TIMED_TRADES), rows
    assert rows.get("Under 5 minutes") == "0", rows
    assert f"{TR.UNTIMED_DAYS} contract-days with no times are left out." in _text(page)


# ---------- the clock screen's blocks, the opening filter and the words ----------


def test_the_clock_screen_says_no_times_in_place_of_the_grid_and_the_first_30_minutes(timeless):
    page = _text(timeless.get("/scope/hero/clock").text)
    # The grid and the first 30 minutes each need a time: each says so, with no count. (The
    # hour block is the clock fact's own state: a record of contract-days has no single trades.)
    assert page.count(NO_TIMES) >= 2, page
    assert "in the grid, by the weekday and hour" not in page
    assert "First 30 minutes: ₹0 across 0" not in page


def test_the_first_30_minutes_count_only_the_trades_with_times(mixed):
    page = _text(mixed.get("/scope/hero/clock").text)
    # NSE opens 09:15, so the first 30 minutes end 09:45. The 8 timed trades opened at 10:05
    # and 13:10: none in the first 30 minutes, all 8 in the rest. The 24 contract-days with no
    # times are in neither (midnight is not before the open).
    assert re.search(r"First 30 minutes: ₹0 across 0 ", page), page
    # A record with Global-only days counts trades, those days named in its one line (1456).
    assert re.search(r"The rest: [^.]* across 8 trades", page), page


def test_a_trade_with_no_times_is_in_neither_side_of_the_opening_filter(timeless, engine):
    from sqlalchemy import select

    from services.production.api import trade_list as TL
    from services.production.ctr.adapters import units
    from services.production.db import models as m
    from services.production.db.session import make_session
    from services.production.mirror import loader

    # load_for makes the record's unit current: kept to this test, as a request keeps it.
    with units.counting(units.current()), make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader).where(m.Trader.login_id == "rikk")).one()
        trips, _imp = loader.load_for(sess, trader)
    assert len(trips) == 36
    assert [TL.opening(t, {}) for t in trips] == [None] * 36


def test_one_contract_day_left_out_is_said_in_the_singular():
    from services.production.mirror import metrics as mx

    assert mx.untimed_words(1) == "contract-day with no time is left out."
    assert mx.untimed_words(2) == "contract-days with no times are left out."


def test_on_a_phone_the_left_out_line_sits_under_the_id_strip():
    """The phone reorders Account progress by `order`; a line with none would rise above the
    title (seen at 390 px on the page read)."""
    from pathlib import Path

    css = Path("services/production/api/static/css/pages/home.css").read_text()
    strip = re.search(r"\.hs-id \{ order: (\d+);", css)
    note = re.search(r"\.hs-id-note \{ order: (\d+);", css)
    assert strip is not None
    assert note is not None and note.group(1) == strip.group(1)  # same order, after it in the page


# ---------- the hero screens and fact pages a longer record reaches ----------
# The record above is too small for the pages that wait for a minimum (30 trades a book, ten
# days), so the walk saw them empty. On a real Global Transactions file they showed "Thursday
# 00:00", the ten days on a 00:00 clock, "median 0 min" and "100 of 100 losers closed within 5
# minutes". The longer record (TR.LONG_GLOBAL_TEXT) reaches them.

ZERO_MINUTES = re.compile(r"\b0 minutes\b|\b\d+ min\b")
QUICK_COUNT = re.compile(r"\d+ of 100 (?:losers|winners) closed within 5 minutes")
QUICK_TITLE = "closed within 5 minutes"
DAY_NOT_TIME = "Your file gives each trade its day and not its time, so this isn't counted."
"""The no-times state's sentence (scope/_state.html), signed with its tag."""


@pytest.fixture()
def timeless_long(engine):
    """A Global Transactions record of 40 contract-days on 20 days, every one at midnight."""
    return _upload(upload_client(engine), [("global.csv", TR.LONG_GLOBAL_TEXT)])


@pytest.fixture()
def mixed_long(engine):
    """The longer Global file with the trade-level file for 6 to 9 Apr: those days' trades
    with their times, the other 16 days' Global rows with none."""
    return _upload(
        upload_client(engine),
        [
            ("TRADE_HISTORY_CSV_made_up.csv", TR.MIXED_TRADE_TEXT),
            ("global.csv", TR.LONG_GLOBAL_TEXT),
        ],
    )


HERO_AND_FACT = (
    "/scope/hero/clock",
    "/scope/hero/money",
    "/scope/hero/wins-and-losses",
    "/mirror/fact/math",
    "/mirror/fact/money",
    "/mirror/fact/best-days",
    "/mirror/chapter/2",
)


def _leaks(text: str) -> list[str]:
    return [
        text[max(0, m.start() - 60) : m.end() + 20]
        for pattern in (MIDNIGHT, ZERO_MINUTES, QUICK_COUNT)
        for m in pattern.finditer(text)
    ]


@pytest.mark.parametrize("path", HERO_AND_FACT)
def test_a_hero_screen_or_fact_page_shows_no_midnight_no_hold_and_no_quick_count(
    timeless_long, path
):
    response = timeless_long.get(path)
    assert response.status_code == 200
    leaks = _leaks(_text(response.text))
    assert not leaks, (path, leaks)


def test_the_old_hold_address_shows_no_hold_and_no_quick_count(timeless_long):
    response = timeless_long.get("/mirror/fact/hold", follow_redirects=True)
    assert str(response.url).endswith("/mirror/fact/math")
    text = _text(response.text)
    assert not _leaks(text), _leaks(text)
    assert NO_TIMES in text


def test_the_walk_on_the_longer_record_reaches_the_heroes_and_finds_no_invented_time(
    timeless_long,
):
    pages = _walk(timeless_long)
    walked = {url.split("?")[0] for url in pages}
    assert set(HERO_AND_FACT) <= walked, sorted(set(HERO_AND_FACT) - walked)
    found = {url: leaks for url, html in pages.items() if (leaks := _leaks(_text(html)))}
    assert not found, found


def test_the_clock_screen_names_no_costliest_slot_without_times(timeless_long):
    text = _text(timeless_long.get("/scope/hero/clock").text)
    assert "Your costliest slot" not in text, text
    assert NO_TIMES in text


def test_the_money_screen_says_no_times_in_place_of_the_ten_days_and_the_holds(timeless_long):
    page = timeless_long.get("/scope/hero/money").text
    text = _text(page)
    # The five best and worst days are days: their sums stay. The picture puts each trade on
    # the clock it closed at, and the holds are minutes: each says the state instead.
    assert "Your worst trading days" in text and "Your best trading days" in text
    assert "on one clock" not in text, "the ten days were drawn on a clock"
    assert "hero-days__picture" not in page
    assert "Winners were open" not in text and "Losers were open" not in text
    assert text.count(NO_TIMES) >= 2, text


def test_the_best_days_page_draws_no_clock_without_times(timeless_long):
    text = _text(timeless_long.get("/mirror/fact/best-days").text)
    assert "on one clock" not in text
    assert NO_TIMES in text


def test_the_money_page_says_no_median_hold_of_the_five_without_times(timeless_long):
    text = _text(timeless_long.get("/mirror/fact/money").text)
    assert "ran a median of" not in text and "in a median of" not in text


def test_wins_and_losses_says_no_times_in_place_of_the_quick_closes_and_the_holds(
    timeless_long,
):
    text = _text(timeless_long.get("/scope/hero/wins-and-losses").text)
    assert "They were open a median" not in text, text
    assert not QUICK_COUNT.search(text), text
    assert "No winner or loser in this book was closed within 5 minutes" not in text
    assert NO_TIMES in text and DAY_NOT_TIME in text


def test_the_math_page_says_no_times_in_place_of_each_books_holds(timeless_long):
    text = _text(timeless_long.get("/mirror/fact/math").text)
    for said in ("Losers were open", "Winners were open", "They were open a median"):
        assert said not in text, said
    assert not QUICK_COUNT.search(text)


def test_chapter_two_says_how_long_a_trade_was_open_is_not_counted(timeless_long):
    text = _text(timeless_long.get("/mirror/chapter/2").text)
    assert "open a median of" not in text, text
    assert "how long a trade was open isn't counted" in text


def test_scope_lists_leave_off_the_views_that_need_times(timeless_long):
    for path in ("/mirror", "/"):
        text = _text(timeless_long.get(path).text)
        assert QUICK_TITLE not in text, (path, text[text.find(QUICK_TITLE) - 200 :][:300])


def test_home_by_hour_does_not_open_the_clock_without_times(timeless_long):
    page = timeless_long.get("/").text
    assert not re.search(r'href="/scope/hero/clock"[^>]*>By hour', page)


def test_home_by_hour_opens_the_clock_on_a_record_with_times(mixed_long):
    page = mixed_long.get("/").text
    assert re.search(r'href="/scope/hero/clock"[^>]*>By hour', page)


# ---------- gate 4 on the longer mixed record: the holds read the timed trades only ----------


def test_each_books_holds_and_quick_closes_count_the_timed_trades_only(mixed_long, engine):
    from sqlalchemy import select

    from services.production.ctr.adapters import units
    from services.production.db import models as m
    from services.production.db.session import make_session
    from services.production.mirror import loader
    from services.production.mirror import metrics as mx

    with units.counting(units.current()), make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader).where(m.Trader.login_id == "rikk")).one()
        trips, _imp = loader.load_for(sess, trader)
    nifty = next(b for b in mx.math_by_book(mx.same_day_trips(trips)) if b.years)
    # The book's timed trades are the trade-level file's 4 NIFTY winners, each held 10:05 to
    # 10:35: 1800 s. It has no timed loser, so the losers' hold is no figure, not 0. None of
    # the timed trades closed within 5 minutes; the 32 Global rows are in neither share.
    assert nifty.whole.winners_median_seconds == 1800
    assert nifty.whole.losers_median_seconds is None
    assert nifty.quick_closes is not None
    assert (nifty.quick_closes.winners_percent, nifty.quick_closes.closed) == (0, 0)
    assert nifty.biggest_losers is not None
    assert nifty.biggest_losers.median_seconds is None
