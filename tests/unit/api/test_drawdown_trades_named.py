"""TICKET-1422: the trades in his max drawdown are named for what they are, and lead back to it.

"See the trades in this drawdown" and the shaded stretch on "Where the money came from" open
``/mirror/fact/risk/trades?fall=deepest``. That page was named for chapter 4's stop-column fact
("Trades with a risk figure: see all trades") and its way back led there. The gate:

1. with ``fall=deepest`` the heading, tab title and breadcrumb say what the page is: the trades
   closed in his deepest fall, with its dates;
2. the breadcrumb and back lead to "Where the money came from" (``/mirror/fact/money``);
3. the risk page without ``fall`` is unchanged;
4. the list itself (which trades) is unchanged.

Every trade is made up, one a day, each closed the day it opened, worked by hand:

    a 02 Mar +1,000 (running 1,000, the peak) · b 03 Mar -400 (600) · c 04 Mar -300 (300, the
    bottom: a fall of 700) · d 05 Mar +200 (500) · e 06 Mar +600 (1,100, back above the peak).
    The fall: ₹700, from 02 Mar 2026 to 04 Mar 2026; the trades closed in it: b and c.

The dates line is the money page's own line for the fall, word for word ("₹700, from ... to ...").
"""

from __future__ import annotations

import re
from html import unescape

from tests.helpers.drawn_record import drawn_from, trip

RECORD = [
    trip("a", "2026-03-02T10:00", "2026-03-02T11:00", "1000"),
    trip("b", "2026-03-03T10:00", "2026-03-03T11:00", "-400"),
    trip("c", "2026-03-04T10:00", "2026-03-04T11:00", "-300"),
    trip("d", "2026-03-05T10:00", "2026-03-05T11:00", "200"),
    trip("e", "2026-03-06T10:00", "2026-03-06T11:00", "600"),
]
FALL = "/mirror/fact/risk/trades?fall=deepest"
RISK = "/mirror/fact/risk/trades"

HEADING = "The trades closed in your max drawdown"
DATES = "₹700, from 02 Mar 2026 to 04 Mar 2026"  # the money page's line for the same fall
TAB = "The trades closed in your max drawdown, from 02 Mar 2026 to 04 Mar 2026 · PlusEV Scope"
CRUMB = "Your max drawdown"
MONEY = "Where the money came from"
RISK_NAME = "Trades with a risk figure"


def plain(markup: str) -> str:
    return re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", "", markup))).strip()


def tab(html: str) -> str:
    return unescape(re.search(r"<title>(.*?)</title>", html, re.S).group(1)).strip()


def h1(html: str) -> str:
    return plain(re.search(r"<h1[^>]*>(.*?)</h1>", html, re.S).group(1))


def path_bar(html: str) -> str:
    return re.search(r'<nav class="path".*?</nav>', html, re.S).group(0)


def trade_days(html: str) -> list[str]:
    return re.findall(r'<div class="trade__row"><span>([^<]+)</span>', html)


def get(client, monkeypatch, url: str) -> str:
    page = drawn_from(client, monkeypatch, RECORD).get(url)
    assert page.status_code == 200
    return page.text


# ---------- gate 1: the page says what it is, with the fall's dates ----------


def test_the_heading_names_the_drawdown_and_its_dates(client, monkeypatch):
    html = get(client, monkeypatch, FALL)
    assert h1(html) == HEADING
    assert DATES in plain(html.split("</h1>")[1])


def test_the_tab_title_names_the_drawdown_and_its_dates(client, monkeypatch):
    assert tab(get(client, monkeypatch, FALL)) == TAB


def test_the_breadcrumb_names_the_drawdown(client, monkeypatch):
    bar = path_bar(get(client, monkeypatch, FALL))
    assert re.search(r'aria-current="page">' + CRUMB + "</span>", bar)
    assert RISK_NAME not in bar and "See all trades" not in bar


def test_no_word_of_the_risk_fact_is_left_on_it(client, monkeypatch):
    html = get(client, monkeypatch, FALL)
    assert RISK_NAME not in html
    assert "/mirror/fact/risk?" not in html and 'href="/mirror/fact/risk"' not in html


# ---------- gate 2: the way back is the money page ----------


def test_the_breadcrumb_and_the_lens_lead_back_to_the_money_page(client, monkeypatch):
    bar = path_bar(get(client, monkeypatch, FALL))
    hrefs = re.findall(r'href="([^"]*)"', bar)
    assert hrefs == ["/mirror/fact/money", "/mirror", "/mirror/fact/money"]  # lens, Scope, fact
    assert f'aria-label="{MONEY}"' in bar and f'aria-label="Scope out to {MONEY}"' in bar


# ---------- gate 3: the risk page without fall is unchanged ----------


def test_the_risk_list_without_fall_keeps_its_own_name_and_way_back(client, monkeypatch):
    html = get(client, monkeypatch, RISK)
    assert tab(html) == f"{RISK_NAME}: see all trades · PlusEV Scope"
    assert h1(html) == "The trades behind this"
    bar = path_bar(html)
    assert re.findall(r'href="([^"]*)"', bar) == [
        "/mirror/fact/risk",
        "/mirror",
        "/mirror/fact/risk",
    ]
    assert 'aria-current="page">See all trades</span>' in bar
    assert HEADING not in html and DATES not in html and MONEY not in bar


def test_another_link_into_the_risk_list_keeps_the_risk_name(client, monkeypatch):
    # Your numbers' links (a day closed) land on the same list: they are not the drawdown.
    html = get(client, monkeypatch, RISK + "?closed_day=2026-03-03")
    assert tab(html) == f"{RISK_NAME}: see all trades · PlusEV Scope"
    assert HEADING not in html


# ---------- gate 4: the list itself is unchanged ----------


def test_the_list_holds_exactly_the_trades_closed_in_the_fall(client, monkeypatch):
    html = get(client, monkeypatch, FALL)
    assert re.search(r'class="evidence__caption"><span class="num">2</span> of ', html)
    assert trade_days(html) == ["04 Mar 2026", "03 Mar 2026"]  # c and b, newest first
    assert "In your max drawdown" in html  # the list's own filter, as before


def test_the_whole_list_still_holds_every_trade(client, monkeypatch):
    html = get(client, monkeypatch, RISK)
    assert len(trade_days(html)) == len(RECORD)
