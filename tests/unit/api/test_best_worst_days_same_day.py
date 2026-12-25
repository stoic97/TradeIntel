"""TICKET-1418: the best days and the worst days read same-day trades only.

Rikk's ruling as founder, 23 Dec 2026: "Best days and worst days both read same-day trades only.
One line says how many held positions were left out, and it opens them. The worst-days page and
1292's chart move with it, so the two stay mirror images and agree with Your process, Home and
Your numbers (1026, 1262, 1353)."

The record, made up and worked by hand. One same-day trade a day in April 2026:

    01 +1000   02 -100   03 -200   06 -300   07 +200   08 +100
    09  +900   10  +50   13  -20   14 -700   15 +400   16 -800

Held past the day: W, opened 02 Apr and closed in September, +9000; L, opened 10 Apr and closed
20 Apr, -5000.

Same-day, five best: +1000 (01), +900 (09), +400 (15), +200 (07), +100 (08): +2,600. Five worst:
-800 (16), -700 (14), -300 (06), -200 (03), -100 (02): -2,100. The other two days, 10 and 13 Apr,
are +50 and -20: +30. The twelve come to 2600 - 2100 + 30 = +530; the whole record, with W and L,
to +4,530. Counted on the day they opened, 02 Apr would be the best day (+8,900) and 10 Apr the
worst (-4,950).
"""

from __future__ import annotations

import re
from decimal import Decimal
from html import unescape
from urllib.parse import parse_qs, urlparse

import pytest

from services.production.api import heroes as H
from services.production.api import process as P
from services.production.api import scope_facts as SF
from services.production.api import scope_map as S
from services.production.api import trade_list as TL
from services.production.mirror import metrics as mx
from tests.helpers.drawn_record import drawn_from, trip
from tests.helpers.scope_chapters import IMP, chapter_page, readable
from tests.helpers.scope_facts import fact_page

D = Decimal


def _same_day(day: int, net: int):
    at = f"2026-04-{day:02d}"
    return trip(f"d{day:02d}", f"{at}T10:00", f"{at}T11:00", str(net))


NETS = {
    1: 1000,
    2: -100,
    3: -200,
    6: -300,
    7: 200,
    8: 100,
    9: 900,
    10: 50,
    13: -20,
    14: -700,
    15: 400,
    16: -800,
}
SAME = [_same_day(day, net) for day, net in NETS.items()]
WINNER = trip("W", "2026-04-02T12:00", "2026-09-10T12:00", "9000", option=False)
LOSER = trip("L", "2026-04-10T12:00", "2026-04-20T12:00", "-5000")
HELD = [WINNER, LOSER]
RECORD = sorted([*SAME, *HELD], key=lambda t: t.entry_ts)

BEST = [(1, 1000), (9, 900), (15, 400), (7, 200), (8, 100)]
WORST = [(16, -800), (14, -700), (6, -300), (3, -200), (2, -100)]
FIVES = {"best-days": BEST, "worst-days": WORST}
HELD_LINE = "2 positions held past the day are not counted here."
OPENED = "on the day you opened it"
BOTH = pytest.mark.parametrize("key", ["best-days", "worst-days"])


def iso(day: int) -> str:
    return f"2026-04-{day:02d}"


def ids(five) -> set[str]:
    return {f"d{day:02d}" for day, _ in five}


def held_lines(html: str) -> list[str]:
    return re.findall(r"<p[^>]*data-held-left-out[^>]*>.*?</p>", html, re.S)


def listed(href: str, ctx: dict) -> set[str]:
    """The trades the list at ``href`` shows, by the list's own filters."""
    url = urlparse(unescape(href))
    key = url.path.split("/")[3]
    assert url.path == f"/mirror/fact/{key}/trades", href
    got = TL.listing(key, ctx, {k: v[0] for k, v in parse_qs(url.query).items()}, {})
    numbers = {t["number"] for g in got["groups"] for t in g["trades"]}
    return {t.trip_id for n, t in enumerate(ctx["trips"], start=1) if n in numbers}


# ---------- 1. the days are picked from same-day trades ----------


def test_the_five_best_and_five_worst_are_the_hand_count():
    best, worst = mx.five_best_days(RECORD), mx.five_worst_days(RECORD)
    assert [(d.trading_day, d.net) for d in best.days] == [(iso(d), D(n)) for d, n in BEST]
    assert [(d.trading_day, d.net) for d in worst.days] == [(iso(d), D(n)) for d, n in WORST]
    assert (best.sum, worst.sum) == (D(2600), D(-2100))


def test_they_are_the_days_of_your_process():
    """Your process counts its best days from its Reading: its three are the first three here, and
    the five at each end of that same reading are the five best and the five worst."""
    reading = P.Reading(RECORD)
    line = next(ln for row in P.build(reading) for ln in row.lines if ln.key == "best-days")
    assert line.sets["best-days"] == ids(BEST[:3])
    nets = {t.trading_day: t.net for t in reading.trips}  # one trade a day
    ranked = sorted(nets, key=nets.__getitem__)
    assert [d.trading_day for d in mx.five_worst_days(RECORD).days] == ranked[:5]
    assert [d.trading_day for d in mx.five_best_days(RECORD).days] == ranked[::-1][:5]


def test_the_held_positions_change_nothing_but_the_whole_result():
    with_them, without = mx.share_of_losses(RECORD), mx.share_of_losses(SAME)
    # Losing days: 800 + 700 + 300 + 200 + 100 + 20 = 2,120; the five are 2,100 of it, 99%.
    assert with_them.share_percent == without.share_percent == D(99)
    assert (with_them.other_days_count, with_them.other_days_net) == (7, D(2630))
    assert (with_them.total, without.total) == (D(4530), D(530))


# ---------- 2. one line says how many were left out, and opens them ----------


@BOTH
def test_one_line_says_how_many_were_left_out_and_opens_exactly_them(key):
    ctx = SF.record_context(RECORD)
    lines = held_lines(fact_page(key, RECORD))
    assert len(lines) == 1
    assert readable(lines[0]).strip() == HELD_LINE
    href = re.search(r'href="([^"]+)"', lines[0])
    assert href, "the count opens nothing"
    assert listed(href.group(1), ctx) == {"W", "L"}


@BOTH
def test_no_line_when_none_was_held(key):
    page = fact_page(key, SAME)
    assert held_lines(page) == []
    assert "held past the day" not in readable(page)


@BOTH
def test_the_card_says_it_too_without_a_link_inside_its_link(key):
    card = re.search(
        rf'<a class="story-card[^"]*" href="/mirror/fact/{key}[^"]*">.*?</a>',
        chapter_page(1, RECORD),
        re.S,
    )
    assert card
    assert HELD_LINE in readable(card.group(0))
    assert card.group(0).count("<a ") == 1


# ---------- 3. every figure, picture and list on the same days ----------


@BOTH
def test_the_headline_the_sum_and_the_trades_are_the_five_days(key):
    ctx = SF.record_context(RECORD)
    fig = SF.facts(ctx, IMP)[key]
    five = FIVES[key]
    assert fig["figure"] == SF.formatting.rupees(sum(n for _, n in five))
    assert {t.trip_id for t in S.trades_behind(key, ctx)} == ids(five)
    assert fig["trade_count"] == 5
    assert [b["iso"] for b in fig["blocks"]] == [iso(d) for d, _ in five]
    assert [b["trades"] for b in fig["blocks"]] == [1] * 5
    assert listed(fig["all_trades_href"], ctx) == ids(five)


def test_the_ten_day_picture_and_the_counts_read_the_same_days():
    with_held, without = SF.record_context(RECORD), SF.record_context(SAME)
    page = SF.best_days_page(with_held, "")
    drawn = re.findall(r'data-day="([^"]+)"', str(page["picture"]))
    assert drawn == [iso(d) for d, _ in (*BEST, *WORST)]
    assert str(page["picture"]).count("<circle") == 10
    assert page["counts"] == SF.best_days_page(without, "")["counts"]


def test_the_days_by_result_chart_counts_the_same_days_and_opens_their_trades():
    ctx = SF.record_context(RECORD)
    v = SF.facts(ctx, IMP)["worst-days"]["days_by_result"]
    assert (v.green, v.red, v.flat) == (6, 6, 0)
    assert {d.trading_day: d.net for b in v.bands for d in b.days} == {
        iso(d): D(n) for d, n in NETS.items()
    }
    # 02 and 10 Apr also opened a held position: they open their same-day trade alone.
    assert listed(v.opens(iso(2)), ctx) == {"d02"}
    assert listed(v.opens(iso(10)), ctx) == {"d10"}
    assert v.opens(iso(1)) == "/mirror/day/2026-04-01"
    links = re.findall(r'href="([^"]+)"', fact_page("worst-days", RECORD))
    assert v.opens(iso(2)) in [unescape(h) for h in links]
    assert "/mirror/day/2026-04-02" not in links


def test_the_sorted_days_end_at_what_the_same_day_trades_came_to():
    days = SF.days_worst_to_best(RECORD)
    assert [d["iso"] for d in days[:5]] == [iso(d) for d, _ in WORST]
    assert days[-1]["cumulative"] == D(530)
    assert "where the line ends is what your same-day trades came to." in readable(
        fact_page("worst-days", RECORD)
    )
    assert "where the line ends is your whole result." in readable(fact_page("worst-days", SAME))


def test_the_other_days_are_same_day_too():
    # Seven other days: the five best and 10 and 13 Apr, 2600 + 30.
    assert SF.other_days(SF.record_context(RECORD)) == (7, D(2630))
    assert "Your other 7 days: +₹2,630." in readable(fact_page("worst-days", RECORD))


def test_the_money_screen_prints_the_same_sums():
    ctx = SF.record_context(RECORD)
    block = H._money_days(H.Record(RECORD, IMP, ctx, {}))
    assert [s.net for s in block.sides] == [D(-2100), D(2600)]
    assert [listed(s.href, ctx) for s in block.sides] == [ids(WORST), ids(BEST)]


# ---------- 4. the small print ----------


@BOTH
def test_the_small_print_no_longer_counts_a_trade_on_the_day_it_opened(key):
    assert OPENED not in readable(fact_page(key, RECORD))


def test_the_whole_result_says_it_has_the_held_positions():
    winners = [t for t in SAME if t.is_win]  # six winning days, so no share of losses
    page = readable(fact_page("worst-days", [*winners, LOSER]))
    # 1000 + 200 + 100 + 900 + 50 + 400 = 2,650, less 5,000.
    assert "Your result for the whole period was −₹2,350, held positions included." in page
    assert "Your result for the whole period was +₹2,650." in readable(
        fact_page("worst-days", winners)
    )


# ---------- 5. where the held line sits ----------


def paragraphs(html: str) -> list[tuple[str, str]]:
    """The head's paragraphs in page order, each as its tag and its words."""
    head = html[html.index('class="title fact__title') : html.index('class="fact__notes"')]
    return [
        (tag, readable(words)) for tag, words in re.findall(r"(<p\b[^>]*>)(.*?)</p>", head, re.S)
    ]


def test_the_held_line_comes_right_after_the_whole_period_sentence():
    """Six winning days, so no share of losses and the page says the whole period: the six come
    to 2,650, and with W and L to 6,650. The five smallest are 1,650; the other day is 1,000."""
    page = fact_page("worst-days", [*(t for t in SAME if t.is_win), *HELD])
    said = paragraphs(page)
    whole = "Your result for the whole period was +₹6,650, held positions included."
    assert whole in [words for _, words in said]
    at = [words for _, words in said].index(whole)
    tag, words = said[at + 1]
    assert "data-held-left-out" in tag and words == HELD_LINE
    assert said[at + 2][1] == "The other day was net +₹1,000."
    lines = held_lines(page)
    assert len(lines) == 1 and "href=" in lines[0]


def test_with_no_other_day_nothing_follows_the_held_line():
    five = [t for t in SAME if t.is_win][:5]
    said = paragraphs(fact_page("worst-days", [*five, *HELD]))
    assert [words for _, words in said][-1] == HELD_LINE
    assert said[-2][1].endswith("held positions included.")


@pytest.mark.parametrize(
    ("key", "before"),
    [
        ("worst-days", "Your five worst days: −₹2,100. Your other 7 days: +₹2,630."),
        ("best-days", "Those five days came to +₹2,600."),
    ],
)
def test_with_no_whole_period_sentence_it_comes_right_after_the_five_days(key, before):
    said = [words for _, words in paragraphs(fact_page(key, RECORD))]
    assert said[said.index(before) + 1] == HELD_LINE


# ---------- every position held ----------


@BOTH
def test_with_every_position_held_the_page_says_so_and_names_no_day(key):
    page = fact_page(key, HELD)
    text = readable(page)
    assert "Not enough trades yet" in text
    assert len(held_lines(page)) == 1 and HELD_LINE in text
    assert "The 0 days" not in text and "0 trading days" not in text


# ---------- on the routes ----------


@BOTH
def test_the_page_and_its_held_list_open(client, monkeypatch, key):
    drawn = drawn_from(client, monkeypatch, RECORD)
    lines = held_lines(drawn.get(f"/mirror/fact/{key}").text)
    assert len(lines) == 1
    opened = drawn.get(unescape(re.search(r'href="([^"]+)"', lines[0]).group(1)))
    assert opened.status_code == 200
    text = readable(opened.text)
    assert "2 trades" in text
    assert "+₹9,000" in text and "−₹5,000" in text


def test_the_money_screen_says_the_held_line_once(client, monkeypatch):
    page = drawn_from(client, monkeypatch, RECORD).get(S.hero_href("money")).text
    assert [readable(line).strip() for line in held_lines(page)] == [HELD_LINE]


def test_the_reveal_reads_the_same_days(client, monkeypatch):
    page = drawn_from(client, monkeypatch, RECORD).get("/mirror/reveal").text
    text = readable(page)
    assert "Those five days came to −₹2,100." in text
    assert "was +₹4,530, held positions included." in text
    assert len(held_lines(page)) == 1
    days = re.findall(r'<li class="reveal__day"><span class="num">([^<]+)<', page)
    assert days == [SF.formatting.day(iso(d)) for d, _ in WORST]
