"""TICKET-1251: the decisions read against the market, on "What you did after a loss".

The founder signed the second tier on this ticket (comment 18358) and in ruling 5 of 1246
(comment 18355): the minute before he bought (``before``), after he clicked (``after``) and after
he closed (``after-close``), each as its fact page defines it today. Strike distance is not in it.
The visual rulings (1246, comment 18359): for each, a "k of n" meter in ink plus the page's own
line; with no minute bars, one line saying so and no empty block.

The record is the contract fixture (tests/fixtures/mirror_contract/main.json, made up): 40 trades,
t01 to t40; 32 of them lose, 6 make money and 2 finish level. The stored bar figures below are
made up too, written here as the bar-figure job writes them, and every expected figure is worked
by hand from this layout before the code was written:

    minute before (prior_minute, direction +1 on every trade):
        t01-t26 the market moved his way (26), t27-t36 against (10), t37-t40 flat (4)
        -> 26 of 40 measured -> 26 * 100 / 40 = 65 of 100
    the 30 minutes from the end of the entry minute:
        t01-t20 his way (20), t21-t40 against (20) -> 20 of 40 -> 50 of 100
    after he clicked (path, 31 minutes, WIDGETOIL only):
        t01-t21 end at +4, t22-t40 end at -2; the median of 40 sits between the 20th and the 21st
        lowest, both +4 -> "a median 4 points your way". No random band stored: 0.
        40 trades measured, 0 not.
    after he closed (after_exit and what he took):
        the first 12 losers, in trade order, stand 11 points his way at minute 5 having taken -10:
        past the entry (11 - 10 > 0). The other 20 losers stay flat at 0 -> 12 of 32 losing trades.

No bar is read anywhere here: the market layer, the bar-figure worker and the market sync all
refuse to run while a page is served.
"""

from __future__ import annotations

import json
import re
from html import unescape
from pathlib import Path

import pytest
from sqlalchemy import select

from services.production.db import models as m
from services.production.db.session import make_session

HERO = "/scope/hero/after-loss"
KEYS = ("before", "after", "after-close")
TITLES = {
    "before": "The minute before you bought",
    "after": "After you clicked",
    "after-close": "After you closed",
}
NO_SERIES_JOB = "no market data for this underlying"  # bar_figures.NO_SERIES, as stored
NO_SERIES_PRIOR = "no series for the underlying"  # prior_minute.Reason.NO_SERIES, as stored


def text(html: str) -> str:
    said = re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", " ", html))).strip()
    return re.sub(r" ([,.:;])", r"\1", said)


def section(html: str, marker: str) -> str:
    """The element that opens at `marker` (an attribute), up to its matching close tag."""
    at = html.index(marker)
    start = html.rindex("<", 0, at)
    tag = re.match(r"<(\w+)", html[start:]).group(1)
    depth, i = 0, start
    for mt in re.finditer(rf"<(/?){tag}\b[^>]*>", html[start:]):
        depth += -1 if mt.group(1) else 1
        if depth == 0:
            i = start + mt.end()
            break
    return html[start:i]


def block(html: str, key: str) -> str:
    assert f'data-hero-block="{key}"' in html, f"no {key} block on the screen"
    return section(html, f'data-hero-block="{key}"')


def meter(part: str) -> tuple[int, int]:
    m_ = re.search(r'<div class="hero-meter">.*?</div>', part, re.DOTALL)
    assert m_, "no meter"
    k, n = re.search(r"(\d[\d,]*) of (\d[\d,]*)", text(m_.group(0))).groups()
    return int(k.replace(",", "")), int(n.replace(",", ""))


# ---------- the made-up stored figures ----------


def _contract_trips() -> list[dict]:
    return json.loads(Path("tests/fixtures/mirror_contract/main.json").read_text(encoding="utf-8"))


def _series(values) -> str:
    return json.dumps([str(v) for v in values])


def _store(engine, rows: dict[str, dict]) -> None:
    with make_session(engine) as sess:
        imp = sess.scalars(select(m.Import)).first()
        for trip_id, r in rows.items():
            sess.add(m.BarTradeFigure(import_id=imp.id, trip_id=trip_id, short=False, **r))
        sess.commit()


def _measured_rows() -> dict[str, dict]:
    trips = _contract_trips()
    losers = [t["trip_id"] for t in trips if float(t["net"]) < 0]
    back = set(losers[:12])
    rows = {}
    for i, t in enumerate(trips):
        tid = t["trip_id"]
        before = 1 if i < 26 else (-1 if i < 36 else 0)
        after = 1 if i < 20 else -1
        end = 4 if i < 21 else -2
        loser = tid in losers
        rows[tid] = {
            "underlying": "WIDGETOIL",
            "reason": None,
            "way": "3",
            "against": "1",
            "took": "-10" if loser else "5",
            "path": _series([0] * 30 + [end]),
            "after_exit": _series([0] * 5 + [11] * 26 if tid in back else [0] * 31),
            "prior_minute": json.dumps({"d": 1, "x": None, "b": before, "a": {"30": after}}),
        }
    return rows


def _no_series_rows() -> dict[str, dict]:
    """Every trade stored with the job's 'no market data' reason: no minute bars for it."""
    return {
        t["trip_id"]: {
            "underlying": "WIDGETOIL",
            "reason": NO_SERIES_JOB,
            "prior_minute": json.dumps({"d": 1, "x": NO_SERIES_PRIOR}),
        }
        for t in _contract_trips()
    }


@pytest.fixture()
def no_bar_read(monkeypatch):
    """Serving a page may read stored figures only: the market layer, the worker that works the
    figures out and the market sync all raise."""
    from services.production.market import bar_figures, fyers, sync
    from services.production.prices import layer

    def refuse(*a, **kw):
        raise AssertionError("a page read a bar, worked out a bar figure or fetched the market")

    monkeypatch.setattr(layer.Prices, "__init__", refuse)
    monkeypatch.setattr(bar_figures, "measure", refuse)
    monkeypatch.setattr(bar_figures, "run", refuse)
    monkeypatch.setattr(sync, "run", refuse)
    monkeypatch.setattr(fyers, "history_client", refuse)


# ---------- with stored figures: one block each, the page's own figure ----------


HAND = {
    "before": (26, 40),
    "after": (40, 40),
    "after-close": (12, 32),
}
LINES = {
    "before": "In the last full minute before you bought, the market had already moved your way "
    "on 65 of 100 trades.",
    "after": "30 minutes after you clicked, the market had moved a median 4 points your way; "
    "from random moments, 0.",
    "after-close": "On 12 of 32 losing trades, the market came back past your entry within 30 "
    "minutes of you closing.",
}


def test_the_three_follow_the_after_a_loss_decisions_in_the_tiers_order(client, engine):
    _store(engine, _measured_rows())
    html = client.get(HERO).text
    marks = [
        'data-hero-block="down"',
        *[f'data-hero-block="{k}"' for k in KEYS],
        'data-hero-part="remember"',
    ]
    assert [mk for mk in marks if mk not in html] == []
    at = [html.index(mk) for mk in marks]
    assert at == sorted(at)
    for key in KEYS:
        assert TITLES[key] in text(block(html, key)), key


@pytest.mark.parametrize("key", KEYS)
def test_each_block_counts_k_of_n_as_counted_by_hand(client, engine, key):
    _store(engine, _measured_rows())
    assert meter(block(client.get(HERO).text, key)) == HAND[key]


@pytest.mark.parametrize("key", KEYS)
def test_each_line_is_its_fact_pages_own_line(client, engine, key):
    _store(engine, _measured_rows())
    hero = text(block(client.get(HERO).text, key))
    page = text(client.get(f"/mirror/fact/{key}").text)
    assert LINES[key] in page, key  # the hand-worked line is the page's ...
    assert LINES[key] in hero, key  # ... and the block's


def test_the_minute_before_says_its_counts_and_band_as_its_page_does(client, engine):
    _store(engine, _measured_rows())
    hero = text(block(client.get(HERO).text, "before"))
    page = text(client.get("/mirror/fact/before").text)
    assert "26 of 40 trades measured." in page and "26 of 40 trades measured." in hero
    band = re.search(r"Shuffling which way each trade pointed gives [^.]*\.( Can't[^.]*\.)?", page)
    assert band, "the page's band line"
    assert band.group(0) in hero


def test_after_you_clicked_says_how_many_were_measured_as_its_page_does(client, engine):
    _store(engine, _measured_rows())
    hero = text(block(client.get(HERO).text, "after"))
    page = text(client.get("/mirror/fact/after").text)
    assert "40 trades measured, 0 not." in page
    # On the hero the meter says it, and (1261) a line says why the rest weren't, when any weren't.
    assert "40 of 40 trades measured." in hero and "The other" not in hero


@pytest.mark.parametrize("key", KEYS)
def test_trades_behind_this_opens_the_trades_its_page_opens(client, engine, key):
    _store(engine, _measured_rows())
    part = block(client.get(HERO).text, key)
    behind = re.search(r'<p class="body-small hero-behind">.*?</p>', part, re.DOTALL)
    assert behind, key
    n = int(text(behind.group(0)).split()[0].replace(",", ""))
    assert n == {"before": 40, "after": 40, "after-close": 12}[key]
    href = re.search(r'href="([^"]+)"', behind.group(0)).group(1)
    assert unescape(href).startswith(f"/mirror/fact/{key}/trades")
    assert client.get(unescape(href)).status_code == 200


@pytest.mark.parametrize("key", KEYS)
def test_counts_are_ink_and_rates_are_of_100(client, engine, key):
    _store(engine, _measured_rows())
    part = block(client.get(HERO).text, key)
    assert "num--loss" not in part and "num--gain" not in part
    assert "%" not in text(part)


@pytest.mark.parametrize("key", KEYS)
def test_the_blocks_never_lead_the_screen(client, engine, key):
    """They tell; they set no two sides side by side, so the aha never falls on them."""
    _store(engine, _measured_rows())
    aha = section(client.get(HERO).text, 'data-hero-part="aha"')
    assert f'href="#hero-{key}"' not in aha


def test_under_a_book_filter_the_figures_are_still_the_pages(client, engine):
    from services.production.api import report_filter as RF

    _store(engine, _measured_rows())
    r = client.get(
        "/mirror/filter",
        params={"period": "all", "book": "WIDGETOIL options", "next": HERO},
        follow_redirects=False,
    )
    assert RF.COOKIE in client.cookies
    html = client.get(HERO).text
    for key in KEYS:
        assert LINES[key] in text(client.get(f"/mirror/fact/{key}").text), key
        assert LINES[key] in text(block(html, key)), key
    assert r.status_code in (302, 303)


def test_the_screen_never_says_what_the_market_would_have_given_or_why(client, engine):
    _store(engine, _measured_rows())
    html = client.get(HERO).text
    said = " ".join(text(block(html, k)) for k in KEYS).lower()
    for words in (
        r"\bwould have\b",
        r"\bcould have\b",
        r"\bshould\b",
        r"\bmissed\b",
        r"\bleft on the table\b",
        r"\bbecause\b",
        r"\btoo early\b",
    ):
        assert re.search(words, said) is None, words


# ---------- no minute bars: one line, nothing else ----------


NO_BARS = (
    "The minute before you bought, after you clicked and after you closed: we don't have minute "
    "prices for these trades' days yet, so they aren't counted."
)
UNWORKED = (
    "The minute before you bought, after you clicked and after you closed: their figures "
    "aren't worked out yet."
)


def _bars_part(html: str) -> str:
    return block(html, "bars")


@pytest.mark.parametrize(
    ("stored", "line"),
    [(True, NO_BARS), (False, UNWORKED)],
    ids=["no-market-data", "not-worked-out"],
)
def test_with_no_minute_bars_the_three_are_one_line_and_nothing_else(client, engine, stored, line):
    if stored:
        _store(engine, _no_series_rows())
    html = client.get(HERO).text
    for key in KEYS:
        assert f'data-hero-block="{key}"' not in html, key
    part = _bars_part(html)
    paragraphs = re.findall(r"<p\b[^>]*>.*?</p>", part, re.DOTALL)
    assert len(paragraphs) == 1
    assert text(paragraphs[0]) == line
    assert text(part) == line  # nothing else: no heading, no meter, no box
    assert html.count('data-hero-block="bars"') == 1


def test_the_one_line_comes_after_the_after_a_loss_decisions(client):
    html = client.get(HERO).text
    assert 'data-hero-block="bars"' in html
    assert html.index('data-hero-block="down"') < html.index('data-hero-block="bars"')
    assert html.index('data-hero-block="bars"') < html.index('data-hero-part="remember"')


def test_with_bars_there_is_no_no_bars_line(client, engine):
    _store(engine, _measured_rows())
    html = client.get(HERO).text
    assert 'data-hero-block="bars"' not in html
    assert "so they aren't counted" not in text(html)


# ---------- no bar is read while the page is served ----------


@pytest.mark.parametrize("rows", ["measured", "no-series", "none"])
def test_serving_the_screen_reads_no_bar(client, engine, no_bar_read, rows):
    if rows == "measured":
        _store(engine, _measured_rows())
    elif rows == "no-series":
        _store(engine, _no_series_rows())
    r = client.get(HERO)
    assert r.status_code == 200
    assert 'data-hero-block="down"' in r.text
