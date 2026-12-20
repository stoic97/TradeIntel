"""TICKET-1292: the worst-days page shows all his trading days by result.

Under the five worst days: one bar per rupee band, loss bands on the left and gain bands on the
right, each bar's count printed on it, and one line above it, "Green days X · Red days Y · Flat
days Z". A bar opens the days in its band; each day opens its trades. With JavaScript off, the
text table under the chart has a link per band. Under the page's own minimum of days the chart is
not drawn and one line says so.

The words are pinned to the D9 request on the ticket (comment 18590, one line amended in 18597)
and rikk's signatures on them (comments 18591 and 18598). The figures below are worked by hand from the gate, before the code was written.
"""

from __future__ import annotations

import re
from decimal import Decimal
from html import unescape

from services.production.api import days_by_result as dbr
from services.production.api.app import TEMPLATES
from services.production.mirror.metrics import DayNet

# ---------- the words, typed from comments 18590 and 18597 (D9-signed, 18591 and 18598) ----

HEADING = "All your days, by result"
LINE = "Green days {g} · Red days {r} · Flat days {f}"
CAPTION = "Each bar counts the days whose result fell in that band."
OPENS = "Tap a bar to see those days"  # the shared caption macro's days form (chart_caption)
FLAT_NOTE = "A flat day came to less than one rupee either way."
TOO_FEW = "There aren't enough trading days yet for a chart of your days by result."
LISTS = "The days in each band"
TABLE = "Your days by result"


def _day(iso: str, net: str, trips: int = 1) -> DayNet:
    return DayNet(trading_day=iso, net=Decimal(net), trips=trips)


# Hand-worked (the gate's rules, by hand, before the code):
#   non-flat nets: -4500, -1200, -800, 300, 2600, 9100; flat: -0.40 and 0 (under one rupee).
#   round steps over -4500..9100: (9100 + 4500) / 5 = 2720 a step -> the next round step is 5000.
#   loss bands: -5000 to 0 holds -4500, -1200, -800 -> 3 days.
#   gain bands: 0 to 5000 holds 300, 2600 -> 2 days; 5000 to 10000 holds 9100 -> 1 day.
#   green 3 (300, 2600, 9100), red 3, flat 2.
DAYS = [
    _day("2026-11-02", "-4500"),
    _day("2026-11-03", "-1200"),
    _day("2026-11-04", "-800"),
    _day("2026-11-05", "-0.40"),
    _day("2026-11-06", "0"),
    _day("2026-11-09", "300"),
    _day("2026-11-10", "2600"),
    _day("2026-11-11", "9100"),
]


def test_days_are_counted_green_red_and_flat_by_the_rupee_they_print():
    v = dbr.view(DAYS)
    assert (v.green, v.red, v.flat) == (3, 3, 2)


def test_bands_are_round_steps_set_from_his_own_range_losses_left_gains_right():
    v = dbr.view(DAYS)
    assert v.step == Decimal(5000)
    assert [(b.low, b.high, b.side) for b in v.bands] == [
        (Decimal(-5000), Decimal(0), "loss"),
        (Decimal(0), Decimal(5000), "gain"),
        (Decimal(5000), Decimal(10000), "gain"),
    ]
    assert [len(b.days) for b in v.bands] == [3, 2, 1]
    assert [d.trading_day for d in v.bands[0].days] == ["2026-11-02", "2026-11-03", "2026-11-04"]


def test_a_band_between_two_others_is_kept_even_when_no_day_fell_in_it():
    days = [_day("2026-11-02", "-14000"), _day("2026-11-03", "-100"), *DAYS[5:]]
    v = dbr.view(days)
    # -14000..9100: 23100 / 5 = 4620 a step -> 5000. Loss bands -15000..-10000 (-14000),
    # -10000..-5000 (none) and -5000..0 (-100); gain bands as above.
    assert [len(b.days) for b in v.bands] == [1, 0, 1, 2, 1]


def test_a_day_on_an_edge_falls_in_the_band_nearer_zero():
    nets = ["-5000", "-4000", "-1", "1", "4000", "5000"]
    days = [_day(f"2026-11-0{i}", n) for i, n in enumerate(nets, 2)]
    v = dbr.view(days)
    # -5000..5000: 10000 / 5 = 2000 a step. A loss band runs from its low edge up to, not
    # including, its high edge; a gain band from above its low edge up to and including its
    # high edge. So -4000 sits in -4000 to -2000 and 4000 in 2000 to 4000.
    assert v.step == Decimal(2000)
    assert [(b.low, b.high, len(b.days)) for b in v.bands] == [
        (Decimal(-6000), Decimal(-4000), 1),
        (Decimal(-4000), Decimal(-2000), 1),
        (Decimal(-2000), Decimal(0), 1),
        (Decimal(0), Decimal(2000), 1),
        (Decimal(2000), Decimal(4000), 1),
        (Decimal(4000), Decimal(6000), 1),
    ]


def test_under_five_days_there_is_no_chart():
    v = dbr.view(DAYS[:4])
    assert not v.enough
    assert v.bands == ()


# ---------- the page ----------


def _render(v) -> str:
    return TEMPLATES.env.get_template("scope/_days_by_result.html").render(dbr=v)


def _text(html: str) -> str:
    return re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", " ", html))).strip()


def _hrefs(html: str) -> list[str]:
    return re.findall(r'<a\b[^>]*href="([^"]*)"', html)


def _part(html: str, start: str, end: str) -> str:
    i = html.index(start)
    return html[i : html.index(end, i) + len(end)]


def test_the_section_says_the_signed_words_and_each_bar_opens_its_band():
    html = _render(dbr.view(DAYS))
    words = _text(html)
    for said in (HEADING, LINE.format(g=3, r=3, f=2), CAPTION, OPENS, FLAT_NOTE, LISTS):
        assert said in words, said
    svg = _part(html, "<svg", "</svg>")
    assert _hrefs(svg) == ["#days-band-1", "#days-band-2", "#days-band-3"]
    assert re.findall(r'class="dbr-count"[^>]*>([^<]*)<', svg) == ["3", "2", "1"]
    for i in (1, 2, 3):
        assert f'id="days-band-{i}"' in html


def test_each_day_in_a_band_opens_its_day_page():
    html = _render(dbr.view(DAYS))
    band = _part(html, 'id="days-band-1"', "</ul>")
    assert _hrefs(band) == [
        "/mirror/day/2026-11-02",
        "/mirror/day/2026-11-03",
        "/mirror/day/2026-11-04",
    ]


def test_the_text_table_has_a_link_per_band_without_javascript():
    html = _render(dbr.view(DAYS))
    table = _part(html, "<table", "</table>")
    assert TABLE in _text(table)
    assert _hrefs(table) == ["#days-band-1", "#days-band-2", "#days-band-3"]
    assert "<script" not in html


def test_bars_are_rupee_coloured_by_side_and_loss_bands_come_first():
    svg = _part(_render(dbr.view(DAYS)), "<svg", "</svg>")
    assert re.findall(r'<rect[^>]*class="([^"]*)"', svg) == [
        "dbr-bar dbr-bar--loss",
        "dbr-bar dbr-bar--gain",
        "dbr-bar dbr-bar--gain",
    ]


def test_under_the_minimum_one_line_says_so_and_nothing_is_drawn():
    html = _render(dbr.view(DAYS[:4]))
    assert TOO_FEW in _text(html)
    assert "<svg" not in html and "<table" not in html


def test_no_band_day_or_count_is_called_good_bad_or_a_pattern():
    words = _text(_render(dbr.view(DAYS))).lower()
    for never in ("good", "bad", "pattern", "should", "too many", "too much"):
        assert never not in words, never


def test_the_worst_days_page_carries_the_section(client):
    html = client.get("/mirror/fact/worst-days").text
    assert 'aria-labelledby="days-result-title"' in html
    section = _part(html, 'aria-labelledby="days-result-title"', "</section>")
    assert HEADING in _text(section)
    assert "<table" in section
