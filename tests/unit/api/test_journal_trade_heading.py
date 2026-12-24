"""A Journal trade card is headed by the trade he remembers, not "Trade 1" [TICKET-1149].

One made-up day through a real upload, worked by hand (a unit of 100 to the lot):

  A  17 Nov 2026 09:30-09:40  bought 3 lots (300) of WIDGETOIL 5000 CE at 10, sold at 12: +600.
     Held 10 minutes. One option leg.
  B  17 Nov 2026 10:00-11:30  10 of Widget ETF bought at 100, sold at 98: -20. Held 90 minutes.
     A share: no lots, so the list's own words for its size, "Qty 10".
  C  17 Nov 2026 12:00:00-13:00:05  a position of two legs on WIDGETOIL: bought 5100 CE at 10,
     sold at 4 (-600) and sold 5000 CE at 30, bought at 11 (+1,900). Held 3,605 seconds, which
     the lists cut to 60 minutes.

The day's questions: the first trade is A, the biggest loss is B (-20, the only loss), so A is
asked "your first trade" and B "the biggest loss of the day"; C waits behind the toggle.
The day after has two trades, so the file's last day is not this one and the day has a Journal.

The lists write a trade "<instrument> · <side> · Qty <n>" with its in time, out time and
Held. The card must say the same instrument, side, in time and hold, from the same trade view.
"""

from __future__ import annotations

import re

import pytest
from sqlalchemy import select

from services.production.api import scope_map as S
from services.production.db import models as m
from services.production.db.session import make_session
from services.production.mirror import loader
from tests.helpers.trade_rows import articles, text
from tests.helpers.upload import DUPES, upload

DAY = "2026-11-17"

OPTION_A = "WIDGETOIL 19 NOV 5000 CALL"
SPREAD_LOW = "WIDGETOIL 19 NOV 5100 CALL"


def _option(day, time, name, side, qty, price):
    return (
        f"{day},{time},{name},{side},INTRADAY,MCX,Commodity,{qty},{price},"
        f"{float(price) * qty:.2f},Traded"
    )


def _share(time, side, price):
    return f"{DAY},{time},Widget ETF,{side},DELIVERY,NSE,Equity,10,{price},{float(price) * 10:.2f},Traded"


ROWS = [
    _option(DAY, "09:30:00", OPTION_A, "BUY", 300, "10.00"),
    _option(DAY, "09:40:00", OPTION_A, "SELL", 300, "12.00"),
    _share("10:00:00", "BUY", "100.00"),
    _share("11:30:00", "SELL", "98.00"),
    _option(DAY, "12:00:00", SPREAD_LOW, "BUY", 100, "10.00"),
    _option(DAY, "12:00:05", OPTION_A, "SELL", 100, "30.00"),
    _option(DAY, "13:00:00", SPREAD_LOW, "SELL", 100, "4.00"),
    _option(DAY, "13:00:05", OPTION_A, "BUY", 100, "11.00"),
    # the day after: two trades, so a median of two or more a day and this day is not the last
    _option("2026-11-18", "09:30:00", OPTION_A, "BUY", 100, "10.00"),
    _option("2026-11-18", "09:40:00", OPTION_A, "SELL", 100, "11.00"),
    _option("2026-11-18", "10:00:00", OPTION_A, "BUY", 100, "10.00"),
    _option("2026-11-18", "10:10:00", OPTION_A, "SELL", 100, "11.00"),
]

HEADS = [
    "09:30 · WIDGETOIL 5000 CE · Buy · 3 lots · held 10 min",
    "10:00 · Widget ETF · Buy · Qty 10 · held 90 min",
    "12:00 · WIDGETOIL · 2 legs · held 60 min",
]
"""TICKET-1390: each trade is a row of the day's timeline - its time, its name, then side,
size and hold under it (the gate's words: "held" in lower case), then its net."""

ROW = re.compile(r'<li class="jx-tl__trade"[^>]*>(.*?)</li>', re.DOTALL)


@pytest.fixture()
def day_page(client, engine):
    header = (DUPES / "clean.csv").read_text().splitlines()[0]
    sent = upload(client, content=("\n".join([header, *ROWS]) + "\n").encode())
    assert sent.status_code == 303
    with make_session(engine) as sess:
        journal = sess.scalars(
            select(m.Journal)
            .where(m.Journal.period_start == DAY)
            .order_by(m.Journal.version_no.desc())
        ).first()
        assert journal is not None, "the made-up day has a Journal"
        journal_id = journal.id
    return client.get(f"/journals/{journal_id}?then=day").text  # the day open (1390)


def _card_heads(page: str) -> list[str]:
    """Each timeline row as the card head read: "time · name · side · size · held — net"."""
    heads = []
    for row in ROW.findall(page):
        time_in = re.search(r'jx-tl__time num">([^<]*)<', row).group(1)
        name = text(re.search(r'jx-tl__name">(.*?)</span>', row, re.DOTALL).group(1))
        net = text(re.search(r'</span><span class="num num--[a-z]+">(.*?)</span>', row).group(1))
        meta = text(re.search(r'jx-tl__meta">(.*?)</p>', row, re.DOTALL).group(1))
        heads.append(" · ".join(p for p in (time_in, name, meta) if p) + " — " + net)
    return heads


def _words_before_money(head: str) -> str:
    return head.split(" — ")[0]


def test_each_card_is_headed_by_time_instrument_side_size_and_hold(day_page):
    heads = [_words_before_money(h) for h in _card_heads(day_page)]
    assert heads == HEADS


def test_no_card_is_called_trade_n(day_page):
    assert not re.search(r"Trade \d", text(day_page))


def test_the_two_leg_position_is_named_as_the_lists_name_it(day_page):
    assert "WIDGETOIL · 2 legs" in _card_heads(day_page)[2]


def test_the_asked_trades_words_still_follow_the_heading(day_page):
    """TICKET-1390: each row ends with its net; why a trade was asked is no longer written."""
    for head, want in zip(_card_heads(day_page), HEADS, strict=True):
        assert head.startswith(want + " — ")
        assert " · " not in head.split(" — ", 1)[1], head
    assert "your first trade" not in text(day_page)


def test_the_card_says_what_the_shared_trade_view_says_about_which_trade_it_is(engine, day_page):
    """The identity fields - time in, instrument (a position's legs included) and side - are
    read from scope_map.trade, the view every list draws from. The size is not compared as
    text: a list prints Qty, the card prints lots, and neither disagrees about the trade."""
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader)).one()
        record = loader.load_for(sess, trader)[0]
    views = [S.trade(t, n) for n, t in enumerate(record, start=1) if t.trading_day == DAY]
    assert len(views) == 3
    heads = [_words_before_money(h) for h in _card_heads(day_page)]
    for view, head in zip(sorted(views, key=lambda v: v["time_in"]), heads, strict=True):
        parts = head.split(" · ")
        assert parts[0] == view["time_in"]
        named = " · ".join(parts[1:3]) if view["legs"] else parts[1]
        assert named == view["instrument"]
        assert (parts[2] if view["side"] else None) == view["side"]
        assert head.count(" legs") == (1 if view["legs"] else 0)


def test_a_card_and_that_trades_list_row_describe_it_the_same_way(client, day_page):
    """Compared field by field from the two rendered pages: in time, instrument, side, hold."""
    listed = articles(client.get("/mirror/fact/risk/trades").text)
    row_pattern = re.compile(
        r"^(?P<instrument>.+?)(?: · (?P<side>Buy|Sell))?(?: · Qty [\d,]+)? "
        r"(?P<day>\d{2} \w{3} \d{4}) (?P<time_in>\d{2}:\d{2}) \d{2}:\d{2} "
        r"(?P<held>\d[\d,]* (?:min|days?))"
    )
    on_the_list = {}
    for row in listed:
        found = row_pattern.match(row)
        assert found, row
        if found["day"] == "17 Nov 2026":  # the day after repeats the option, so the day picks
            on_the_list[found["instrument"]] = found.groupdict()
    for head in (_words_before_money(h) for h in _card_heads(day_page)):
        parts = head.split(" · ")
        assert len(parts) >= 3 and re.fullmatch(r"\d{2}:\d{2}", parts[0]), head
        time_in, instrument, *middle = parts
        if instrument == "WIDGETOIL":  # a position: its name is "WIDGETOIL · 2 legs" on both
            instrument = "WIDGETOIL · 2 legs"
            middle = middle[1:]
        side = middle[0] if middle and middle[0] in ("Buy", "Sell") else None
        row = on_the_list[instrument]
        assert row["time_in"] == time_in, instrument
        assert row["side"] == side, instrument
        assert row["held"] == middle[-1].removeprefix("held "), instrument
