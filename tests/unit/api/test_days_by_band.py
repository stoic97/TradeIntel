"""TICKET-1292: the worst-days page draws every trading day by its result, one bar per rupee band.

Gate, as the ticket numbers it:
1. Under the five worst days, a chart of all his trading days by net result: one bar per rupee
   band, edges in round rupees set from his own range; loss bands left, gain bands right,
   coloured by sign (rupee colour only); each bar's count printed on it; above it one line,
   "Green days X · Red days Y · Flat days Z".
2. Tapping a bar opens the list of those days, and each day opens its trades. With JavaScript
   off, the text table under the chart has a link per band.
3. Every count and band edge equals a hand-worked fixture: a day's net after charges, same-day
   trades, the IST date. Never taken from program output.
4. No band, day or count is called good, bad or a pattern. With fewer days than the page's
   minimum, the chart is not drawn and one line says so.

Every trade here is made up; every figure is worked by hand in the comments below, before any
run. A day is the worst-days page's own: the IST date a trade was opened, its net after charges,
every trade opened that day added together (metrics.daily_series).
"""

from __future__ import annotations

import re
from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from services.production.api import days_by_band as DB
from services.production.mirror import loader
from services.production.mirror import metrics as mx
from services.shared.schemas import scope_v1 as s
from tests.helpers import worlds
from tests.helpers.scope_facts import fact_page

IST = ZoneInfo("Asia/Kolkata")
D = Decimal


def trip(tid: str, opened: str, closed: str, net: int, gross: int) -> mx.Trip:
    """A made-up trade; ``net`` is after charges, ``gross`` before them."""
    entry = datetime.fromisoformat(opened).replace(tzinfo=IST)
    leave = datetime.fromisoformat(closed).replace(tzinfo=IST)
    return mx.Trip(
        trip_id=tid,
        symbol="WIDGETOIL",
        trading_day=entry.date().isoformat(),  # the IST date it was opened
        entry_ts=entry,
        exit_ts=leave,
        holding_seconds=int((leave - entry).total_seconds()),
        net=D(net),
        lots=1,
        risk_unit_source=s.RiskUnitSourceV1.PREMIUM_PAID,
        gross=D(gross),
    )


# Seven trading days, worked by hand. Each net is after charges; the gross beside it is what it
# would be before them, and is never what counts.
#   Mon 2 Mar   a1 -1,500 (gross -1,460)  a2 -800 (gross -780)          day net -2,300
#   Tue 3 Mar   b1 opened 14:00, closed Wed 4 Mar 09:30, -450          day net   -450
#               (it counts on 3 Mar, the day it was opened, not 4 Mar)
#   Wed 4 Mar   c1 -120                                                day net   -120
#   Thu 5 Mar   d1 +80                                                 day net    +80
#   Fri 6 Mar   e1 +400  e2 +500  e3 -300                              day net   +600
#   Mon 9 Mar   f1 +200  f2 -200                                       day net      0
#   Tue 10 Mar  g1 +1,250                                              day net +1,250
# Green (net above zero): 5, 6, 10 Mar = 3. Red (below zero): 2, 3, 4 Mar = 3. Flat: 9 Mar = 1.
#
# Band width: from his own range, -2,300 to +1,250, a span of 3,550. About 8 bands is
# 3,550 / 8 = 443.75; the first round step (1, 2 or 5 times a power of ten) at or over that
# is 500. Edges sit on multiples of 500 from zero, so zero is always an edge. A day on an edge
# counts in the band nearer zero.
#   loss bands, out from zero: -2,300 is in the 5th (-2,500 to -2,000); -450 and -120 in the 1st
#   gain bands: +80 in the 1st, +600 in the 2nd, +1,250 in the 3rd
# Left to right, with the flat day's ₹0 bar between the two sides:
WEEK = [
    trip("a1", "2026-03-02T09:20", "2026-03-02T09:40", -1500, -1460),
    trip("a2", "2026-03-02T10:00", "2026-03-02T10:20", -800, -780),
    trip("b1", "2026-03-03T14:00", "2026-03-04T09:30", -450, -430),
    trip("c1", "2026-03-04T10:00", "2026-03-04T10:15", -120, -100),
    trip("d1", "2026-03-05T09:20", "2026-03-05T09:30", 80, 100),
    trip("e1", "2026-03-06T09:20", "2026-03-06T09:30", 400, 420),
    trip("e2", "2026-03-06T10:20", "2026-03-06T10:30", 500, 520),
    trip("e3", "2026-03-06T11:20", "2026-03-06T11:30", -300, -280),
    trip("f1", "2026-03-09T09:20", "2026-03-09T09:30", 200, 220),
    trip("f2", "2026-03-09T10:20", "2026-03-09T10:30", -200, -180),
    trip("g1", "2026-03-10T09:20", "2026-03-10T09:30", 1250, 1270),
]
WEEK_BANDS = [  # (label, days in it, sign) left to right
    ("−₹2,500 to −₹2,000", ["2026-03-02"], "loss"),
    ("−₹2,000 to −₹1,500", [], "loss"),
    ("−₹1,500 to −₹1,000", [], "loss"),
    ("−₹1,000 to −₹500", [], "loss"),
    ("−₹500 to ₹0", ["2026-03-03", "2026-03-04"], "loss"),
    ("₹0", ["2026-03-09"], "plain"),
    ("₹0 to +₹500", ["2026-03-05"], "gain"),
    ("+₹500 to +₹1,000", ["2026-03-06"], "gain"),
    ("+₹1,000 to +₹1,500", ["2026-03-10"], "gain"),
]


def day(iso: str, net: int) -> mx.DayNet:
    return mx.DayNet(iso, D(net), 1)


# Days on the edges, worked by hand: -1,000, -500, -10, +10, +500, +1,000. The span is 2,000;
# 2,000 / 8 = 250; the round step at or over it is 500. Nearer zero on an edge:
#   -1,000 in -1,000 to -500; -500 and -10 in -500 to ₹0; +10 and +500 in ₹0 to +500;
#   +1,000 in +500 to +1,000. No flat day, so no ₹0 bar.
EDGES = [
    day("2026-04-01", -1000),
    day("2026-04-02", -500),
    day("2026-04-03", -10),
    day("2026-04-06", 10),
    day("2026-04-07", 500),
    day("2026-04-08", 1000),
]

# Four trading days: under the page's five, so no chart.
FOUR = WEEK[:5]  # 2, 3, 4 and 5 Mar


def plain(html: str) -> str:
    return " ".join(re.sub(r"<[^>]+>", " ", html).replace("&nbsp;", " ").split()).replace(" .", ".")


def opened_days(html: str) -> list[str]:
    """The days a piece of page opens, in order, once each: a day's date and its net both open it."""
    return list(dict.fromkeys(re.findall(r'href="/mirror/day/([\d-]+)"', html)))


def section(html: str) -> str:
    found = re.search(
        r'<section class="days-by-band".*?</section>\s*<!-- /days-by-band -->', html, re.S
    )
    assert found, "no days-by-band section on the page"
    return found.group(0)


def chart(html: str) -> str:
    found = re.search(r'<svg class="dbb-chart".*?</svg>', html, re.S)
    assert found, "no days-by-band chart"
    return found.group(0)


# ---------- 3. every count and band edge equals the hand-worked fixture ----------


def test_the_bands_counts_and_days_are_the_hand_worked_ones():
    got = DB.by_band(mx.daily_series(WEEK))
    assert got.step == D(500)
    assert [(DB.label(b), [d.trading_day for d in b.days], b.sign) for b in got.bands] == WEEK_BANDS
    assert (got.green, got.red, got.flat, got.days) == (3, 3, 1, 7)


def test_a_day_on_an_edge_counts_in_the_band_nearer_zero():
    got = DB.by_band(EDGES)
    assert got.step == D(500)
    assert [(DB.label(b), [d.trading_day for d in b.days]) for b in got.bands] == [
        ("−₹1,000 to −₹500", ["2026-04-01"]),
        ("−₹500 to ₹0", ["2026-04-02", "2026-04-03"]),
        ("₹0 to +₹500", ["2026-04-06", "2026-04-07"]),
        ("+₹500 to +₹1,000", ["2026-04-08"]),
    ]
    assert (got.green, got.red, got.flat) == (3, 3, 0)


# ---------- 1. the chart under the five worst days ----------


def test_the_section_sits_under_the_five_worst_days_and_above_the_sorted_days():
    html = fact_page("worst-days", WEEK)
    at = html.index('class="days-by-band"')
    assert html.index('class="day-blocks"') < at < html.index('class="worst-sorted"')


def test_the_line_above_the_chart_counts_green_red_and_flat_days():
    got = section(fact_page("worst-days", WEEK))
    assert "Green days 3 · Red days 3 · Flat days 1" in plain(got)
    assert got.index("days-by-band__tally") < got.index('class="dbb-chart"')


def test_one_bar_per_band_left_to_right_coloured_by_sign_with_its_count_on_it():
    svg = chart(fact_page("worst-days", WEEK))
    bars = re.findall(r'<rect class="dbb-bar dbb-bar--(\w+)"', svg)
    drawn = [(sign, len(days)) for _label, days, sign in WEEK_BANDS if days]
    assert bars == [sign for sign, _n in drawn]  # an empty band draws no bar
    counts = re.findall(r'<text class="dbb-count"[^>]*>([^<]*)</text>', svg)
    assert counts == [str(n) for _sign, n in drawn]


def test_counts_stay_ink_only_the_bars_take_the_rupee_colour():
    got = section(fact_page("worst-days", WEEK))
    tally = re.search(r'<p class="[^"]*days-by-band__tally[^"]*">.*?</p>', got, re.S).group(0)
    assert "num--loss" not in tally and "num--gain" not in tally
    assert not re.search(r'class="dbb-count[^"]*(loss|gain)', got)


def test_the_axis_names_the_band_edges_in_round_rupees():
    svg = chart(fact_page("worst-days", WEEK))
    axis = re.findall(r'<text class="dbb-axis"[^>]*>([^<]*)</text>', svg)
    assert "₹0" in axis and "−₹2.5k" in axis and "₹1.5k" in axis


def test_no_fitted_curve_or_normal_line_is_drawn():
    svg = chart(fact_page("worst-days", WEEK))
    assert "<path" not in svg and "<polyline" not in svg and "<circle" not in svg


# ---------- 2. a bar opens its days, each day its trades; the table links each band ----------


def test_each_bar_opens_the_list_of_its_days():
    html = fact_page("worst-days", WEEK)
    hrefs = re.findall(r'<a class="dbb-bar-link" href="#([^"]+)"', chart(html))
    assert len(hrefs) == 6  # the six bands with a day in them (WEEK_BANDS)
    for target, (_label, days, _sign) in zip(hrefs, [b for b in WEEK_BANDS if b[1]], strict=True):
        listed = re.search(rf'<section class="dbb-list" id="{target}".*?</section>', html, re.S)
        assert listed, target
        assert opened_days(listed.group(0)) == days


def test_the_text_table_under_the_chart_has_a_link_per_band():
    got = section(fact_page("worst-days", WEEK))
    table = re.search(r'<table class="table dbb-table">.*?</table>', got, re.S).group(0)
    assert got.index('class="dbb-chart"') < got.index('class="table dbb-table"')
    rows = [
        (plain(band), cell)
        for band, cell in re.findall(r"<tr><td>(.*?)</td>(.*?)</tr>", table, re.S)
    ]
    assert [label for label, _ in rows] == [label for label, _d, _s in WEEK_BANDS]
    for (label, cell), (_l, days, _s) in zip(rows, WEEK_BANDS, strict=True):
        assert plain(cell) == str(len(days)), label
        assert ('href="#days-band-' in cell) == bool(days), label


def test_the_green_red_and_flat_counts_open_those_days():
    got = section(fact_page("worst-days", WEEK))
    tally = re.search(r'<p class="[^"]*days-by-band__tally[^"]*">.*?</p>', got, re.S).group(0)
    assert re.findall(r'href="#([^"]+)"', tally) == ["days-green", "days-red", "days-flat"]
    for side, days in (
        ("days-red", ["2026-03-02", "2026-03-03", "2026-03-04"]),
        ("days-flat", ["2026-03-09"]),
        ("days-green", ["2026-03-05", "2026-03-06", "2026-03-10"]),
    ):
        block = re.search(
            rf'<div class="dbb-side" id="{side}">.*?</div><!-- /{side} -->', got, re.S
        )
        assert block, side
        assert opened_days(block.group(0)) == days


def test_each_listed_day_carries_its_own_net():
    got = plain(section(fact_page("worst-days", WEEK)))
    for words in (
        "02 Mar 2026 −₹2,300",
        "03 Mar 2026 −₹450",
        "09 Mar 2026 ₹0",
        "10 Mar 2026 +₹1,250",
    ):
        assert words in got, words


def test_through_the_route_a_bar_opens_its_days_and_a_day_its_trades(engine, monkeypatch):
    client = worlds.client_of(worlds.demo(follow=True), engine)
    real = loader.load_for
    monkeypatch.setattr(loader, "load_for", lambda sess, trader: (WEEK, real(sess, trader)[1]))
    r = client.get("/mirror/fact/worst-days")
    assert r.status_code == 200
    got = section(r.text)
    assert "Green days 3 · Red days 3 · Flat days 1" in plain(got)
    ids = set(re.findall(r'id="([^"]+)"', got))
    for target in re.findall(r'href="#([^"]+)"', got):
        assert target in ids, target
    page = client.get("/mirror/day/2026-03-03")  # b1, opened 3 Mar, closed 4 Mar
    assert page.status_code == 200 and "−₹450" in plain(page.text)


# ---------- 4. no verdict words; under the page's minimum, no chart and one line ----------


def test_no_band_day_or_count_is_called_good_bad_or_a_pattern():
    words = plain(section(fact_page("worst-days", WEEK))).lower()
    for banned in ("good", "bad", "pattern", "should", "normal", "usual", "typical", "best"):
        assert not re.search(rf"\b{banned}\b", words), banned


def test_under_the_pages_minimum_no_chart_and_one_line_says_so():
    got = section(fact_page("worst-days", FOUR))
    assert 'class="dbb-chart"' not in got and "dbb-table" not in got
    assert "This chart needs at least 5 trading days. You have 4." in plain(got)
    assert "Green days" not in plain(got)
    # his 4 days open their trades: the worst days' list, which under five is every day
    assert re.findall(r'<a class="figure-link" href="([^"]+)"', got) == [
        "/mirror/fact/worst-days/trades"
    ]


def test_the_minimum_is_the_pages_five():
    assert DB.MIN_DAYS == 5  # the worst-days page names "five" from five days (scope_map.title_of)
    assert DB.by_band(mx.daily_series(FOUR)).enough is False
    assert DB.by_band(mx.daily_series(WEEK)).enough is True


# ---------- the public sample: the section is there, and points nowhere private ----------


def test_the_sample_page_draws_it_with_every_link_on_the_sample():
    client = worlds.signed_out()
    r = client.get("/sample/fact/worst-days")
    assert r.status_code == 200
    got = section(r.text)
    assert "Green days" in plain(got)
    assert 'href="/mirror' not in got  # every day opens the sample's own day page
    assert 'href="/sample/day/' in got


def test_no_band_name_parts_a_sign_from_its_rupee_sign():
    """Each edge in a list heading and the table is one unbreakable figure (app.css keeps a
    .num--plain on one line), so a phone never breaks a line between "−" and "₹"."""
    got = section(fact_page("worst-days", WEEK))
    named = re.findall(r"<h3 [^>]*>(.*?)</h3>", got, re.S) + re.findall(
        r"<tr><td>(.*?)</td>", got, re.S
    )
    assert named
    for name in named:
        loose = re.sub(r'<span class="num num--plain">[^<]*</span>', "", name)
        assert "₹" not in loose, name
