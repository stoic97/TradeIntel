"""TICKET-1464: a record that lacks a field says so in place, with one short banner.

rikk's gate as revised on the ticket (comments 19332 and 19336). Nothing is removed or
regrouped: every view and chip (Home, Scope, Your process, the dial) is tagged in one place,
``scope_map.VIEW_FIELDS``, with the fields of the file it reads. Where the record lacks one,
the view stays where it is and says "Not in your file: <field>", the field in universal words
(``scope_map.FIELD_WORDS``), never a broker's name; a Home chip says "No trade times". Each
page carries one line per missing field, from one table by broker (``scope_map.FIX_LINES``),
with a universal fallback. A record read from a file that is not one line per trade (Dhan's
Global Transactions) has one short banner, once on every page that counts the record, which
says what the file shows and the one way to see more; it is never on a record that has every
trade and its time. Items with data come first in lists; the dial keeps its wedges in place.

The records are made up (tests/helpers/timeless_record.py).
"""

from __future__ import annotations

import re
from html import unescape
from pathlib import Path

import pytest

from services.production.api import scope_map as SM
from tests.helpers import timeless_record as TR
from tests.helpers.form_token import token_for
from tests.helpers.upload import upload_client

REPO = Path(__file__).resolve().parents[3]
TEMPLATES = REPO / "services/production/api/templates"

# The signed words (rikk, D9 on the ticket).
BANNER_DHAN = "Your Dhan file shows each day's trades, not each trade or its time."
BANNER_DHAN_LINK = "Connect Dhan to see every trade ›"
BANNER_ANY = "Your file shows each day's trades, not each trade or its time."
BANNER_ANY_LINK = "Upload a file with every trade ›"
TIMES_SAID = "Not in your file: trade times"
CHIP_SAID = "No trade times"
OLD_WORDS = "No times in your file"  # 1304's words, which the field's own words replace

BANNER = re.compile(r'<p class="demo-line unit-line"[^>]*>.*?</p>', re.S)
BROKERS = ("Dhan", "Zerodha", "Fyers", "Upstox", "Angel", "Groww", "Kotak", "ICICI", "Kite")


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
    """A Global Transactions record alone: 36 contract-days, not one trade time."""
    return _upload(upload_client(engine), [("global.csv", TR.GLOBAL_TEXT)])


@pytest.fixture()
def timed(engine):
    """A Trade History record: every trade with its times, as after a Dhan sync (1454)."""
    return _upload(upload_client(engine), [("TRADE_HISTORY_CSV_made_up.csv", TR.FULL_TRADE_TEXT)])


def _record_pages() -> list[str]:
    """Every page that counts his record: Home, Scope's home, chapters, hero screens and fact
    pages, Your process, Your week, his year, the numbers, Journals, Rules, the budget and the
    challenge."""
    paths = ["/", "/mirror", "/process", "/week", "/year/2026", "/numbers", "/journals"]
    paths += ["/rules", "/budget", "/challenge"]
    paths += [SM.chapter_href(c.number) for c in SM.CHAPTERS]
    paths += [SM.hero_href(h.key) for h in SM.HEROES]
    paths += [SM.fact_href(key, lens=False) for key in SM.FACTS]
    return paths


SETTINGS_PAGES = ("/account", "/upload", "/connect/dhan", "/rules/set")
"""Pages about files and settings, not counts: no banner."""


def _get(client, path: str) -> str:
    page = client.get(path)
    assert page.status_code == 200, (path, page.status_code)
    return page.text


# ---------- gate 1: every view is tagged in one place ----------


def test_every_fact_hero_and_process_row_is_tagged_with_the_fields_it_reads():
    for key in SM.FIGURES:
        assert SM.fields_of(key) <= set(SM.FIELD_WORDS), key
    for hero in SM.HEROES:
        assert SM.fields_of(f"hero:{hero.key}") <= set(SM.FIELD_WORDS), hero.key
    for row in ("risk", "sizing", "drawdown", "day-control", "consistency", "execution", "market"):
        assert SM.fields_of(f"process:{row}") <= set(SM.FIELD_WORDS), row
    for chip in ("home:style", "home:hold", "home:hour"):
        assert SM.fields_of(chip) == {SM.TIMES}, chip


def test_an_untagged_view_fails():
    with pytest.raises(KeyError):
        SM.fields_of("block:never-tagged")
    with pytest.raises(KeyError):
        SM.fields_of("never-tagged")
    assert SM.fields_of("block:quick-0") == SM.fields_of("block:quick")  # one per book


@pytest.mark.parametrize("record", ["timeless", "timed", "client"])
def test_every_hero_screen_renders_with_each_block_tagged(record, request):
    """A hero screen checks each block's tag as it builds (heroes.build): an untagged block
    would fail here, on the seeded record and both made-up ones. (One record a test: the
    fixtures share one trader, so the last upload is the record.)"""
    c = request.getfixturevalue(record)
    for hero in SM.HEROES:
        _get(c, SM.hero_href(hero.key))


# ---------- the words: universal fields, one fix table by broker, a fallback ----------


def test_the_field_words_are_universal():
    assert SM.FIELD_WORDS == {SM.TIMES: "trade times", SM.CHARGES: "charges", SM.STOP: "stop"}
    assert SM.missing_words([SM.TIMES]) == TIMES_SAID
    assert SM.short_words([SM.TIMES]) == CHIP_SAID
    assert SM.dial_words([SM.TIMES]) == ["no trade", "times"]


def test_the_fix_lines_come_from_one_table_by_broker_with_a_fallback():
    times = frozenset({SM.TIMES})
    assert SM.fix_lines(times, "dhan") == [
        {
            "field": "times",
            "words": "Connect Dhan to add your trade times ›",
            "href": "/connect/dhan",
        }
    ]
    assert SM.fix_lines(times, "somebroker") == [
        {
            "field": "times",
            "words": "Upload a file with trade times to add them ›",
            "href": "/upload",
        }
    ]
    assert SM.fix_lines(frozenset({SM.CHARGES}), "dhan") == [
        {"field": "charges", "words": "Upload a file with charges to add them ›", "href": "/upload"}
    ]
    assert SM.fix_lines(frozenset({SM.STOP}), None) == [
        {
            "field": "stop",
            "words": "Set your budget so Scope can read your risk ›",
            "href": "/budget",
        }
    ]


def test_the_banner_comes_from_one_table_by_broker_and_file_with_a_fallback():
    assert SM.file_line("dhan_global_v1") == {
        "sentence": BANNER_DHAN,
        "fix": BANNER_DHAN_LINK,
        "href": "/connect/dhan",
    }
    assert SM.file_line("somebroker_daily_v1") == {
        "sentence": BANNER_ANY,
        "fix": BANNER_ANY_LINK,
        "href": "/upload",
    }
    assert SM.file_line(None)["sentence"] == BANNER_ANY


def test_no_template_names_a_broker_in_a_missing_field_state_fix_line_or_banner():
    said = [
        (TEMPLATES / "_missing.html").read_text(encoding="utf-8"),
        (TEMPLATES / "scope/_state.html").read_text(encoding="utf-8"),
        (TEMPLATES / "scope/cards/_state.html").read_text(encoding="utf-8"),
    ]
    layout = (TEMPLATES / "layout.html").read_text(encoding="utf-8")
    said += BANNER.findall(layout) or [layout[layout.find("unit-line") - 40 :][:600]]
    for body in said:
        for broker in BROKERS:
            assert broker not in body, broker


# ---------- gate 2: in place, "Not in your file: trade times", never "not enough" ----------


def test_home_chips_say_no_trade_times_under_their_own_labels_and_are_not_links(timeless):
    html = _get(timeless, "/")
    strip = re.search(r'<div class="hs-id">(.*?)<div class="hs-kpis">', html, flags=re.S)
    assert strip is not None
    said = _text(strip.group(1))
    assert said.count(CHIP_SAID) == 3, said  # the style, the hold, the hour
    for label in ("your style", "median hold", "busiest hour"):
        assert f"{CHIP_SAID} {label}" in said, said
    assert OLD_WORDS not in said
    assert not re.search(r'<a class="hs-id__chip hs-id__chip--missing"', strip.group(1))


def test_scopes_groups_say_the_field_in_place_after_the_groups_with_data(timeless):
    html = _get(timeless, "/mirror")
    rows = re.findall(r'<li class="home-groups__row[^"]*" data-group="([^"]+)">(.*?)</li>', html)
    assert rows, "Scope drew no group list"
    keys = [k for k, _ in rows]
    lacking = [k for k, body in rows if TIMES_SAID in _text(body)]
    assert {"clock", "after-loss"} <= set(lacking), rows
    assert keys[-len(lacking) :] == lacking, keys  # items with data first
    for key, body in rows:
        if key in lacking:
            assert "<a " not in body, key  # a missing-state item is never a link
            assert "Not enough trades yet" not in body, key


def test_the_dial_keeps_its_wedges_and_says_no_trade_times_in_them(timeless):
    html = _get(timeless, "/mirror")
    assert html.count('class="scope__slice') == 8  # four wedges in place, on each of two dials
    # Clock and Decisions read times: their wedge says so on each dial, in two short lines
    assert html.count('dy="0">no trade</tspan>') == 4, html.count("no trade")


def test_every_fact_that_needs_times_names_the_field_and_no_count(timeless):
    for key in SM.FACTS:
        if SM.TIMES not in SM.fields_of(key):
            continue
        html = _get(timeless, SM.fact_href(key, lens=False))
        state = re.search(r'<div class="result-state[^"]*".*?</div>', html, flags=re.S)
        assert state is not None, key
        said = _text(state.group(0))
        assert TIMES_SAID in said, (key, said)
        assert "Not enough trades yet" not in said and OLD_WORDS not in said, key


def test_scopes_chapter_cards_say_the_field(timeless):
    seen = 0
    for c in SM.CHAPTERS:
        html = _get(timeless, SM.chapter_href(c.number))
        for key, card in re.findall(
            r'<a class="story-card[^"]*" href="/mirror/fact/([a-z-]+)[^"]*"[^>]*>(.*?)</a>',
            html,
            flags=re.S,
        ):
            if SM.TIMES in SM.fields_of(key):
                seen += 1
                said = _text(card)
                assert TIMES_SAID in said, (key, said)
                assert "Not enough trades yet" not in said and OLD_WORDS not in said, key
    assert seen >= 5, seen


def test_your_process_says_the_field_in_place_and_puts_those_rows_last(timeless):
    html = _get(timeless, "/process")
    text = _text(html)
    assert TIMES_SAID in text
    rows = re.findall(r'<section class="process__row" id="([^"]+)">(.*?)</section>', html, re.S)
    lacking = [k for k, body in rows if "data-missing" in body and not _has_figure(body)]
    assert "execution" in lacking, [k for k, _ in rows]
    assert [k for k, _ in rows][-len(lacking) :] == lacking
    sizing = dict(rows)["sizing"]
    line = re.search(
        r'<p class="body process__line">(?:(?!</p>).)*?data-missing.*?</p>', sizing, re.S
    )
    assert line is not None, sizing  # the line keeps its label, its state a tag of its own
    label = re.search(r'<span class="process__label">(.*?)</span>', line.group(0), re.S)
    assert label is not None and _text(label.group(1)).strip() == "Your size after a loss"
    assert TIMES_SAID in _text(line.group(0))
    assert ": Not in your file:" not in text  # no sentence joins a label and its state
    assert 'href="/mirror/fact/size' not in sizing  # never a link into a page with nothing


def _has_figure(body: str) -> bool:
    return 'class="num' in body


def test_homes_scope_found_cards_put_the_ones_missing_a_field_last(timeless):
    html = _get(timeless, "/")
    cards = re.findall(r'<a class="hm-q"[^>]*>(.*?)</a>', html, flags=re.S)
    flags = ["data-missing" in c for c in cards]
    assert flags == sorted(flags), flags  # data first, then missing
    for c in cards:
        if "data-missing" in c:
            assert TIMES_SAID in _text(c)


# ---------- gate 3: one line per missing field per page, and the banner ----------


def test_the_banner_is_said_once_on_every_page_that_counts_the_record(timeless):
    for path in _record_pages():
        page = timeless.get(path)
        if path.startswith("/year/") and page.status_code == 404:
            continue
        assert page.status_code == 200, path
        banners = BANNER.findall(page.text)
        assert len(banners) == 1, (path, len(banners))
        said = _text(banners[0])
        assert BANNER_DHAN in said and BANNER_DHAN_LINK in said, (path, said)
        assert 'href="/connect/dhan"' in banners[0], path
        # the banner's link fills trade times: no second line for them on the page
        assert 'data-fix="times"' not in page.text, path


def test_the_banner_is_not_on_pages_about_files_and_settings(timeless):
    for path in SETTINGS_PAGES:
        page = timeless.get(path)
        assert page.status_code == 200, path
        assert BANNER_DHAN not in _text(page.text), path


def test_a_record_with_every_trade_and_its_time_has_no_banner_and_no_missing_state(timed):
    for path in _record_pages():
        page = timed.get(path)
        if path.startswith("/year/") and page.status_code == 404:
            continue
        assert page.status_code == 200, path
        text = _text(page.text)
        assert BANNER_DHAN not in text and BANNER_ANY not in text, path
        assert TIMES_SAID not in text and CHIP_SAID not in text, path
        assert 'data-fix="times"' not in page.text, path


@pytest.mark.parametrize("record", ["timeless", "timed"])
def test_a_record_without_a_stop_says_so_on_the_risk_page_with_one_budget_line(record, request):
    """Neither made-up file has a stop column, and no budget is set."""
    html = _get(request.getfixturevalue(record), SM.fact_href("risk", lens=False))
    state = re.search(r'<div class="result-state[^"]*".*?</div>', html, flags=re.S)
    assert state is not None
    assert "Not in your file: stop" in _text(state.group(0))
    assert html.count('data-fix="stop"') == 1
    assert "Set your budget so Scope can read your risk ›" in _text(html)
