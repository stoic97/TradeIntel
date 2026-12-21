"""TICKET-1369: the after-loss and clock heroes say each side per trade beside its total.

Two groups of very different size compared by total can say the opposite of the truth: a trader
with ten times as many trades after a loss as after a win loses more in total after a loss
while, trade for trade, he loses more after a win. So wherever these two screens set two groups
side by side, each side says "₹X a trade" beside its total and its "N trades", and the side the
screen calls worse (first in the aha's line, the rule place's subject, Home's wedge) is the worse
one per trade. Which block is the aha is still ruling 3's largest rupee gap (TICKET-1246).

The signed words are rikk's D9 of 22 Dec 2026 on 1362 (comment 18926): "₹X a trade", "N trades"
on the after-loss and clock heroes.

Per trade is a side's total over its trade count, to the nearest rupee, half up
(``formatting.nearest_rupee``), the same figure Home's Your process prints: both read it from
``heroes.per_trade_sides``.

Made-up record for gate 1 (hand-worked, typed before the run):
    After a loss  100 trades, total -10,000  ->  -10,000 / 100 = -100 a trade
    After a win    10 trades, total  -2,000  ->   -2,000 /  10 = -200 a trade
By total "after a loss" is lower (-10,000 < -2,000); per trade "after a win" is worse
(-200 < -100). The screen must lead with "after a win".

The contract fixture (tests/fixtures/mirror_contract/main.json, made up; test_hero_clock.py's own
hand count): the clock aha is 10:00, 21 trades, -13,250, against 09:00, 14 trades, -6,850.
    -13,250 / 21 = -630.95...  ->  -631 a trade
     -6,850 / 14 = -489.28...  ->  -489 a trade
The first 30 minutes: 2 trades, -2,000 -> -1,000 a trade; the rest: 38 trades, -23,000 ->
-605.26... -> -605 a trade.
"""

from __future__ import annotations

import re
from decimal import Decimal
from html import unescape

import pytest

from services.production.api import heroes as H
from services.production.api import home_groups as HG

D = Decimal

# Signed on 1362, comment 18926 (rikk, 22 Dec 2026): "₹X a trade", "N trades".
SIGNED_EACH = "a trade"


def text(html: str) -> str:
    said = re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", " ", html))).strip()
    return re.sub(r" ([,.:])", r"\1", said)


def section(html: str, marker: str) -> str:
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


def _loss():
    return H.Side("After a loss", D("-10000"), 100, None, True, each=True)


def _win():
    return H.Side("After a win", D("-2000"), 10, None, True, each=True)


def _opposed(key: str = "back-in") -> H.Block:
    """Totals and per trade pointing opposite ways, after a loss first as its page orders it."""
    return H.Block(
        key,
        "How fast you went back in",
        "scope/hero/after-loss/_no_bars.html",
        {"state": "unworked"},
        (_loss(), _win()),
        110,
    )


# ---------- gate 1: the per-trade reading leads ----------


def test_per_trade_is_the_total_over_the_trades_to_the_nearest_rupee():
    assert _loss().per_trade == D("-100")
    assert _win().per_trade == D("-200")
    assert H.Side("x", D("-13250"), 21, None, True, each=True).per_trade == D("-631")
    assert H.Side("x", D("-6850"), 14, None, True, each=True).per_trade == D("-489")
    assert H.Side("x", D("0"), 0, None, False, each=True).per_trade is None


def test_the_worse_side_is_the_worse_one_per_trade_not_by_total():
    b = _opposed()
    assert b.worse.label == "After a win"
    assert [s.label for s in b.shown] == ["After a win", "After a loss"]


def test_the_aha_never_calls_a_side_worse_by_total_when_per_trade_says_otherwise():
    aha = H.pick_aha([_opposed()])
    assert aha.worse.label == "After a win"
    # Totals alone would have called "after a loss" worse: -10,000 < -2,000.
    assert min(aha.sides, key=lambda s: s.net).label == "After a loss"


def test_a_block_that_does_not_compare_per_trade_keeps_its_total_reading():
    a = H.Side("A", D("-10000"), 100, None, True)
    b = H.Side("B", D("-2000"), 10, None, True)
    blk = H.Block("x", "x", "", {}, (a, b))
    assert blk.worse is a and blk.shown == (a, b)


def test_the_helper_gives_each_side_per_trade_count_and_total_worse_first():
    got = H.per_trade_sides((_loss(), _win()))
    assert [(s.label, s.per_trade, s.trades, s.total) for s in got] == [
        ("After a win", D("-200"), 10, D("-2000")),
        ("After a loss", D("-100"), 100, D("-10000")),
    ]


def test_homes_wedge_marks_the_worse_side_per_trade():
    blk = _opposed()
    screen = H.Screen(H.SM.HERO["after-loss"], [blk], [], H.pick_aha([blk]))
    got = HG.hero_item(HG.GROUPS[1], screen)
    assert got["low"].label == "After a win"
    assert got["figure"] == "−₹2,000"


@pytest.fixture()
def opposed(client, monkeypatch):
    """The after-loss screen built from the made-up record above, nothing else on it."""
    monkeypatch.setitem(
        H.BUILDERS,
        "after-loss",
        H.Builder(lambda r: [_opposed()], lambda r: []),
    )
    return client.get("/scope/hero/after-loss").text


def test_on_the_page_the_aha_leads_with_the_per_trade_reading_and_shows_both(opposed):
    said = text(section(opposed, 'data-hero-part="aha"'))
    assert said.index("After a win") < said.index("After a loss"), said
    assert "After a win: −₹2,000 across 10 trades, −₹200 a trade." in said
    assert "After a loss: −₹10,000 across 100 trades, −₹100 a trade." in said


def test_the_rule_place_names_the_worse_side_per_trade(opposed):
    said = text(section(opposed, 'data-hero-part="rule"'))
    assert "After a win: −₹2,000 across 10 trades, −₹200 a trade." in said
    assert "After a loss" not in said


def test_the_aha_split_bar_is_drawn_per_trade(opposed):
    part = section(opposed, 'data-hero-part="aha"')
    widths = re.findall(r"width:([\d.]+)%", part)
    # -200 fills its half; -100 half of that.
    assert widths == ["50.0", "25.0"], widths


# ---------- gate 2: the same per-trade figures as Home's Your process ----------


def test_the_clock_aha_prints_the_helpers_per_trade_figures(client):
    from services.production.api import routes_hero  # noqa: F401  (the route's own build)

    said = text(section(client.get("/scope/hero/clock").text, 'data-hero-part="aha"'))
    assert "−₹13,250 across 21 trades, −₹631 a trade." in said
    assert "−₹6,850 across 14 trades, −₹489 a trade." in said


def test_the_helper_says_what_the_clock_aha_prints():
    sides = (
        H.Side("10:00", D("-13250"), 21, None, True, each=True),
        H.Side("09:00", D("-6850"), 14, None, True, each=True),
    )
    got = H.per_trade_sides(sides)
    assert [(s.per_trade, s.trades, s.total) for s in got] == [
        (D("-631"), 21, D("-13250")),
        (D("-489"), 14, D("-6850")),
    ]


def test_every_two_group_block_on_the_clock_screen_says_per_trade(client):
    html = client.get("/scope/hero/clock").text
    for key in ("by-hour", "grid", "first-30"):
        said = text(section(html, f'data-hero-block="{key}"'))
        assert f" {SIGNED_EACH}." in said or f" {SIGNED_EACH} (" in said, key
    first = text(section(html, 'data-hero-block="first-30"'))
    assert "−₹2,000 across 2 trades, −₹1,000 a trade" in first
    assert "−₹23,000 across 38 trades, −₹605 a trade" in first


def test_numbers_to_remember_say_the_first_30_minutes_per_trade(client):
    said = text(section(client.get("/scope/hero/clock").text, 'data-hero-part="remember"'))
    assert "−₹1,000 a trade" in said and "−₹605 a trade" in said


# ---------- the negative space ----------


def test_the_other_heroes_do_not_say_per_trade(client):
    """Only the after-loss and clock screens compare unequal groups this way: the money screen's
    five worst days against five best count days, not trades."""
    said = text(client.get("/scope/hero/money").text)
    assert f" {SIGNED_EACH}." not in said and f" {SIGNED_EACH} (" not in said
