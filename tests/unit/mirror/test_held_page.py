"""TICKET-1294: "How long you held", a fact page in chapter 2.

One row per holding time (under 5 minutes, 5 to 30 minutes, 30 minutes to 2 hours, 2 hours to
the close, held overnight, held a week or more), each with its trades, its net after charges and
how many of 100 made money; his winners' median hold beside his losers'. Each row opens its
trades; a row under the minimum a rate needs shows its count and no rate.

Every trade below is made up. The expected figures are worked by hand in the comments, from the
gate's buckets and the existing definitions: a trade's hold is holding_seconds; held overnight is
a trade that did not close on the day it opened (Trip.closed_same_day); made money is the strike
rate, wins over wins plus losses (a level trade in neither), shown once wins plus losses reach
mx.BOOK_ROW_MINIMUM (mx.rate_has_enough); the winners' and losers' hold is the median the wins
page already prints (mx.holding_time on same-day trades).
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from services.production.api import scope_facts as SF
from services.production.api import scope_map as S
from services.production.api import trade_list as TL
from services.production.mirror import metrics as mx
from services.shared.schemas import scope_v1 as s
from tests.helpers.scope_facts import fact_page

IST = ZoneInfo("Asia/Kolkata")
KEYS = ["under-5", "5-30", "30-120", "2h-close", "overnight", "week"]
LABELS = [
    "Under 5 minutes",
    "5 to 30 minutes",
    "30 minutes to 2 hours",
    "2 hours to the close",
    "Held overnight",
    "Held a week or more",
]


def need(module, name: str):
    """A name the ticket adds, as an assertion rather than an AttributeError."""
    assert hasattr(module, name), f"{module.__name__} has no {name}"
    return getattr(module, name)


def trip(tid: str, opened: str, closed: str, net: int) -> mx.Trip:
    entry = datetime.fromisoformat(opened).replace(tzinfo=IST)
    leave = datetime.fromisoformat(closed).replace(tzinfo=IST)
    return mx.Trip(
        trip_id=tid,
        symbol="WIDGET",
        trading_day=entry.date().isoformat(),
        entry_ts=entry,
        exit_ts=leave,
        holding_seconds=int((leave - entry).total_seconds()),
        net=Decimal(net),
        lots=1,
        risk_unit_source=s.RiskUnitSourceV1.PREMIUM_PAID,
        is_option=True,
        lines=(mx.TradeLine("WIDGET", "OPT", "Buy", 1, None, None, Decimal(net)),),
    )


# The small record: every boundary, worked by hand.
#   id  opened               closed               held        net     bucket
#   a1  01-05 09:15:00       01-05 09:16:00       60 s        +100    under 5 minutes
#   a2  01-05 09:20:00       01-05 09:24:59       299 s       -40     under 5 minutes
#   a3  01-05 09:30:00       01-05 09:35:00       300 s       -60     5 to 30 (5:00 is not under 5)
#   a4  01-05 10:00:00       01-05 10:29:00       1,740 s     +250    5 to 30
#   a9  01-06 12:00:00       01-06 12:10:00       600 s       -20     5 to 30
#   a5  01-06 10:30:00       01-06 11:00:00       1,800 s     -500    30 min to 2 h (30:00 is not under 30)
#   a6  01-06 11:00:00       01-06 12:59:59       7,199 s     0       30 min to 2 h (level)
#   a7  01-05 11:00:00       01-05 13:00:00       7,200 s     +1000   2 hours to the close (2:00 itself)
#   a8  01-06 09:15:00       01-06 15:29:00       22,440 s    -300    2 hours to the close
#   o1  01-07 15:00 -> 01-08 09:30                66,600 s    +700    held overnight
#   o2  01-07 14:00 -> 01-13 14:00                6 days      -200    held overnight (under a week)
#   o3  01-08 23:00 -> 01-09 00:10                4,200 s     +50     held overnight (70 minutes, but
#                                                                     closed on a later day)
#   w1  01-12 10:00 -> 01-19 10:00                7 days      +5000   held a week or more (7 days itself)
SMALL = [
    trip("a1", "2026-01-05T09:15:00", "2026-01-05T09:16:00", 100),
    trip("a2", "2026-01-05T09:20:00", "2026-01-05T09:24:59", -40),
    trip("a3", "2026-01-05T09:30:00", "2026-01-05T09:35:00", -60),
    trip("a4", "2026-01-05T10:00:00", "2026-01-05T10:29:00", 250),
    trip("a7", "2026-01-05T11:00:00", "2026-01-05T13:00:00", 1000),
    trip("a8", "2026-01-06T09:15:00", "2026-01-06T15:29:00", -300),
    trip("a5", "2026-01-06T10:30:00", "2026-01-06T11:00:00", -500),
    trip("a6", "2026-01-06T11:00:00", "2026-01-06T12:59:59", 0),
    trip("a9", "2026-01-06T12:00:00", "2026-01-06T12:10:00", -20),
    trip("o2", "2026-01-07T14:00:00", "2026-01-13T14:00:00", -200),
    trip("o1", "2026-01-07T15:00:00", "2026-01-08T09:30:00", 700),
    trip("o3", "2026-01-08T23:00:00", "2026-01-09T00:10:00", 50),
    trip("w1", "2026-01-12T10:00:00", "2026-01-19T10:00:00", 5000),
]
SMALL_BUCKET = {
    "a1": "under-5",
    "a2": "under-5",
    "a3": "5-30",
    "a4": "5-30",
    "a9": "5-30",
    "a5": "30-120",
    "a6": "30-120",
    "a7": "2h-close",
    "a8": "2h-close",
    "o1": "overnight",
    "o2": "overnight",
    "o3": "overnight",
    "w1": "week",
}
# Rows, by hand (trades, net as printed, rate): no row reaches 30 won or lost, so no rate.
#   under 5:   a1 + a2          = 2 trades, +100 - 40         = +₹60
#   5 to 30:   a3 + a4 + a9     = 3 trades, -60 + 250 - 20    = +₹170
#   30 to 2h:  a5 + a6          = 2 trades, -500 + 0          = −₹500
#   2h-close:  a7 + a8          = 2 trades, +1000 - 300       = +₹700
#   overnight: o1 + o2 + o3     = 3 trades, +700 - 200 + 50   = +₹550
#   week:      w1               = 1 trade,  +₹5,000
SMALL_ROWS = {
    "under-5": ("2", "+₹60", None),
    "5-30": ("3", "+₹170", None),
    "30-120": ("2", "−₹500", None),
    "2h-close": ("2", "+₹700", None),
    "overnight": ("3", "+₹550", None),
    "week": ("1", "+₹5,000", None),
}
# Winners and losers, the wins page's median on same-day trades (the overnight ones are not in it):
#   winners a1 60, a4 1,740, a7 7,200          -> median 1,740 s = 29 minutes
#   losers  a2 299, a3 300, a9 600, a5 1,800, a8 22,440 -> median 600 s = 10 minutes
# Counted over every trade instead, the winners would be 60, 1,740, 4,200, 7,200, 66,600, 604,800:
# median 5,700 s, 95 minutes - so the line below tells the two apart.
HOLD_LINE = "Your winners were open a median of 29 minutes, your losers 10 minutes."


def big() -> list[mx.Trip]:
    """Under 5 minutes: 12 winners of +100 (60 s), 18 losers of -50 (120 s), 1 level (30 s):
    31 trades, 30 won or lost, so a rate: 12 / 30 = 40 of 100; net 1,200 - 900 = +₹300.
    5 to 30 minutes: 10 winners of +10, 19 losers of -10 (600 s each): 29 won or lost, one under
    the minimum, so no rate; net 100 - 190 = −₹90. One trade a day, so no two overlap."""
    start = datetime(2026, 2, 2, 9, 15, tzinfo=IST)
    spec = (
        [("u", 60, 100)] * 12
        + [("u", 120, -50)] * 18
        + [("u", 30, 0)]
        + [("f", 600, 10)] * 10
        + [("f", 600, -10)] * 19
    )
    out = []
    for i, (kind, held, net) in enumerate(spec):
        opened = start + timedelta(days=i)
        closed = opened + timedelta(seconds=held)
        out.append(trip(f"{kind}{i}", opened.isoformat(), closed.isoformat(), net))
    return out


BIG_ROWS = {
    "under-5": ("31", "+₹300", "40 of 100"),
    "5-30": ("29", "−₹90", None),
    "30-120": ("0", "₹0", None),
    "2h-close": ("0", "₹0", None),
    "overnight": ("0", "₹0", None),
    "week": ("0", "₹0", None),
}


def held_page(trips: list[mx.Trip]) -> str:
    """The page as the route renders it, once the page is in the map."""
    assert "held" in S.FACTS, "scope_map has a fact keyed held"
    return fact_page("held", trips)


def main(html: str) -> str:
    return re.search(r'<div class="fact__head".*', html, re.DOTALL).group(0)


def plain(html: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)).strip()


def table(html: str) -> str:
    found = re.search(r'<table class="table hold-table".*?</table>', html, re.DOTALL)
    assert found, "the page has the holding times as a text table"
    return found.group(0)


def row(html: str, key: str) -> str:
    rows = re.findall(rf'<tr data-hold="{key}">.*?</tr>', table(html), re.DOTALL)
    assert len(rows) == 1, f"one table row for {key}"
    return rows[0]


def cells(tr: str) -> list[str]:
    return re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", tr, re.DOTALL)


def whole_cells(tr: str) -> list[str]:
    """Each cell with its own tag, so its classes are read too."""
    return re.findall(r"<t[dh][^>]*>.*?</t[dh]>", tr, re.DOTALL)


def figures(tr: str) -> tuple[str, str, str | None]:
    _label, trades, net, rate = (plain(c) for c in cells(tr))
    return trades, net, (rate if rate and rate != "-" else None)


# ---------- gate 5: the page is in the map ----------


def test_the_page_is_the_last_in_chapter_two():
    assert "held" in S.FACTS, "scope_map has a fact keyed held"
    fact = S.FACTS["held"]
    assert fact.title == "How long you held"
    chapter, _ = S.chapter_of("held")
    keys = [f.key for f in chapter.facts]
    assert chapter.number == 2
    assert keys[-1] == "held", "last, so the phone dial's next page to read stays on the dial"
    assert not fact.on_phone_dial, "added after the kit sized the phone dial: in its list"


# ---------- gate 4: the buckets, from the gate and the existing definitions ----------


def test_each_trade_lands_in_the_bucket_worked_by_hand():
    bucket_of = need(mx, "hold_bucket")
    assert [k for k, _ in need(mx, "HOLD_BUCKETS")] == KEYS
    assert [label for _, label in mx.HOLD_BUCKETS] == LABELS
    assert {t.trip_id: bucket_of(t) for t in SMALL} == SMALL_BUCKET


# ---------- gate 1: one row per holding time, as bars with the figures and a text table ----------


def test_six_rows_in_order_with_the_hand_worked_figures():
    html = held_page(SMALL)
    for key, label in zip(KEYS, LABELS, strict=True):
        tr = row(html, key)
        assert plain(cells(tr)[0]) == label
        assert figures(tr) == SMALL_ROWS[key], key
    order = re.findall(r'<tr data-hold="([^"]+)">', table(html))
    assert order == KEYS


def test_the_rows_are_drawn_as_bars_with_their_figures_printed():
    html = held_page(SMALL)
    drawn = re.search(r'<ol class="books-chart__rows hold-chart".*?</ol>', html, re.DOTALL)
    assert drawn, "the rows are drawn"
    rows = re.findall(
        r'<li class="books-chart__row" data-hold="([^"]+)".*?</li>', drawn.group(0), re.DOTALL
    )
    assert rows == KEYS
    text = plain(drawn.group(0))
    for key, label in zip(KEYS, LABELS, strict=True):
        trades, net, _ = SMALL_ROWS[key]
        assert label in text and net in text, key
    assert drawn.group(0).count('class="books-chart__bar"') == len(KEYS)


# ---------- gate 3: the minimum, and each row opens its trades ----------


def test_a_row_at_the_minimum_shows_its_rate_and_one_under_shows_its_count_and_none():
    html = held_page(big())
    for key in KEYS:
        assert figures(row(html, key)) == BIG_ROWS[key], key
    drawn = plain(
        re.search(r'<ol class="books-chart__rows hold-chart".*?</ol>', html, re.DOTALL).group(0)
    )
    assert "40 of 100 trades made money" in drawn
    assert drawn.count("of 100") == 1, "only the row at the minimum has a rate"


def test_each_row_opens_exactly_its_trades():
    html = held_page(SMALL)
    ctx = SF.record_context(SMALL)
    for key in KEYS:
        href = S.see_all_href("held", held=key)
        assert href == f"/mirror/fact/held/trades?held={key}"
        tr = row(html, key)
        assert f'href="{href}"' in tr, f"the {key} row opens its trades"
        listed = TL.listing("held", ctx, {"held": key}, {})
        ids = {t.trip_id for t in SMALL if SMALL_BUCKET[t.trip_id] == key}
        numbers = {i: t.trip_id for i, t in enumerate(ctx["trips"], start=1)}
        got = {numbers[r["number"]] for g in listed["groups"] for r in g["trades"]}
        assert listed["shown"] == len(ids) and got == ids, key


def test_every_figure_in_a_row_opens_its_trades_and_an_empty_row_opens_nothing():
    html = held_page(big())
    for key in ("under-5", "5-30"):
        tr = row(html, key)
        for c in cells(tr)[1:3]:
            assert 'class="figure-link"' in c, (key, c)
    rate = cells(row(html, "under-5"))[3]
    assert 'class="figure-link"' in rate
    assert "href=" not in row(html, "week"), "no trades, nothing to open"


def test_colour_is_on_rupees_only():
    html = held_page(SMALL)
    for key in KEYS:
        trades, net, rate = whole_cells(row(html, key))[1:]
        assert "num--gain" not in trades + rate and "num--loss" not in trades + rate
    assert "num--loss" in whole_cells(row(html, "30-120"))[2]
    assert "num--gain" in whole_cells(row(html, "week"))[2]
    drawn = re.search(r'<ol class="books-chart__rows hold-chart".*?</ol>', html, re.DOTALL)
    rates = re.findall(r'<div class="books-chart__rate-line">.*?</div>', drawn.group(0), re.DOTALL)
    meta = re.findall(r'<p class="books-chart__meta">.*?</p>', drawn.group(0), re.DOTALL)
    assert not re.search(r"num--(gain|loss)|fill--(gain|loss)", "".join(rates + meta)), (
        "counts and rates are ink"
    )


def test_the_routes_rows_open_their_trades(client):
    page = client.get("/mirror/fact/held")
    assert page.status_code == 200, "the page is served"
    for key in KEYS:
        tr = row(page.text, key)
        count = int(plain(cells(tr)[1]).replace(",", ""))
        if not count:
            continue
        listed = client.get(S.see_all_href("held", held=key))
        assert listed.status_code == 200
        assert len(re.findall(r'<article class="trade">', listed.text)) == count, key


# ---------- gate 2: winners' hold beside losers', no word on which should be longer ----------


def test_winners_and_losers_hold_side_by_side_from_the_wins_pages_figure():
    html = held_page(SMALL)
    head = plain(
        re.search(
            r'<div class="fact__head".*?</h1>(.*?)<div class="fact__notes">', html, re.DOTALL
        ).group(1)
    )
    assert HOLD_LINE in head
    assert html.index("Your winners were open") < html.index('<table class="table hold-table"')
    wins = S.see_all_href("math", result="winners")
    losses = S.see_all_href("math", result="losers")
    line = re.search(r"Your winners were open.*?</p>", html, re.DOTALL).group(0)
    assert f'href="{wins}"' in line.replace("&amp;", "&")
    assert f'href="{losses}"' in line.replace("&amp;", "&")


NEVER = re.compile(
    r"\b(better|worse|should|longer|shorter|too long|too short|hope|fear|greed|"
    r"would have|saved|cut your|let your|discipline|mistake)\b",
    re.IGNORECASE,
)


def test_the_page_names_no_cause_and_calls_no_bucket_better_or_worse():
    for record in (SMALL, big()):
        text = plain(main(held_page(record)))
        text = text.split("The trades behind this")[0]
        assert not NEVER.search(text), NEVER.search(text)
        assert "45 minutes" not in text, "the bar-measurement limit is not the hold"


# ---------- the D9-signed words (rikk, on this ticket) ----------

SIGNED_HOW = (
    "A trade's hold runs from when you opened it to when you closed it. Held overnight is a trade "
    "you closed on a later day than you opened it; held a week or more is seven days or more. Made "
    "money counts winners against winners and losers, a level trade in neither, and shows once 30 "
    "of that row's trades won or lost."
)


def test_the_info_panel_says_the_signed_words():
    text = plain(held_page(SMALL)).replace("&#39;", "'").replace("&#x27;", "'")
    assert SIGNED_HOW in text
    assert "trades in a row won or lost" not in text
