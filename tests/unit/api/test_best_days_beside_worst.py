"""TICKET-1224: "Your best trading days" beside the worst, and the ten days drawn together.

Gate (approved 18 Dec 2026, ruled option c on the best-days rule): a fact page shows his five best
days the way the worst-days page shows his five worst: five days, each counted on the day a trade
opened, chosen by the worst-days rule with the sign turned; what at least four of the five share,
each day with its small running-result line, and their sum. It prints no share line. One picture
draws the ten days on one clock and one rupee scale with a dot where each trade closed, each day
opening its trades; under it what at least four of each five share, as counts side by side; a
trader with fewer than five such days is told so. No cause, no "what trading like his best days
would have made", no chance reading. The five best days and their sum are checked on a fixture
worked by hand from the gate, never from program output.

TICKET-1418 (rikk as founder, 23 Dec 2026): both fives read same-day trades only, so the one held
trade is left out of every day below.

The fixture, worked by hand before any code. Every instrument and figure is made up. A day's
result is the sum of the trades opened and closed that day, so the one held-overnight trade counts
on none of them. Each line: day, first trade, instrument, trades, result.

    day         first  instrument  trades                         result
    2026-09-01  10:00  WIDGETOIL   +300 -100                        +200
    2026-09-02  10:00  WIDGETOIL   +700 -200                        +500
    2026-09-03  14:00  WIDGETOIL   -400 -300                        -700
    2026-09-04  10:00  WIDGETOIL   +400 (and +500 opened 14:00,     +400
                                   closed 7 Sep 09:20, left out)
    2026-09-07  10:00  WIDGETOIL   -600 +100                        -500
    2026-09-08  10:00  WIDGETOIL   +400 +400                        +800
    2026-09-09  14:00  GADGETIDX   -900                             -900
    2026-09-10  10:00  WIDGETOIL   +100                             +100
    2026-09-11  14:00  WIDGETOIL   -300 -300 -100                   -700
    2026-09-14  14:00  GADGETIDX   -50                              -50
    2026-09-15  14:00  WIDGETOIL   +600                             +600
    2026-09-16  10:00  WIDGETOIL   +300 -100                        +200

Twelve days; they add to -50 (200+500-700+400-500+800-900+100-700-50+600+200).

Five best, best first: +800 (8 Sep), +600 (15 Sep), +500 (2 Sep), +400 (4 Sep), then two days are
level on +200 (1 Sep and 16 Sep): the earlier date takes the place, as the worst days' tie does,
so 1 Sep. Sum: 800+600+500+400+200 = 2,500. The five worst, worst first: -900 (9 Sep), -700
(3 Sep), -700 (11 Sep, the later of the tie), -500 (7 Sep), -50 (14 Sep). Sum -2,850. The two
days left out of both are +100 and +200: 2,500 - 2,850 + 300 = -50, the whole same-day record.

Left out: the +500 trade closed on 7 Sep, so 4 Sep is +400 and 7 Sep is -500 (counted on the day
it opened, 4 Sep would be +900 and the best day; on the day it closed, 7 Sep would be 0).

What at least four of each five share. Best five: all five are WIDGETOIL options (5 of 5); the
first trade of 8, 2, 4 and 1 Sep is before noon and 15 Sep's is at 14:00 (4 of 5 before noon). The
normal day is 2 trades (the days' same-day trades are 2,2,2,1,2,2,1,1,3,1,1,2: sorted, the 6th and
7th are both 2); no best day has more than 2 trades, and no best day has two losses in a row. Worst
five: 9 and 14 Sep are GADGETIDX, the other three WIDGETOIL, so no book is shared (3 of 5); the
first trade of 9, 3, 11 and 14 Sep is between noon and 5 pm and 7 Sep's is at 10:00 (4 of 5 between
noon and 5 pm); only 11 Sep has more than 2 trades, and the longest losing runs are 1, 2, 3, 1, 1,
so there is no run of 2 that four reached.

Picture: eight trades on the five best days (8 Sep 2, 15 Sep 1, 2 Sep 2, 4 Sep 1, 1 Sep 2 = 8) and
nine on the five worst (9 Sep 1, 3 Sep 2, 11 Sep 3, 7 Sep 2, 14 Sep 1 = 9): seventeen dots.
"""

from __future__ import annotations

import re
from dataclasses import replace
from datetime import datetime, timedelta
from decimal import Decimal
from html.parser import HTMLParser

from services.production.api import charts, formatting
from services.production.api import scope_facts as SF
from services.production.api import scope_map as S
from services.production.mirror import metrics as mx
from services.shared.schemas import scope_v1 as s
from tests.helpers.scope_chapters import readable, trips_from
from tests.helpers.scope_facts import fact_page

IST = "+05:30"


def _day(day: str, at: str, nets: list[int], symbol: str = "WIDGETOIL") -> list[mx.Trip]:
    start = datetime.fromisoformat(f"{day}T{at}:00{IST}")
    return [
        mx.Trip(
            f"{day}-{n}",
            symbol,
            day,
            start + timedelta(minutes=10 * n),
            start + timedelta(minutes=10 * n + 5),
            300,
            Decimal(net),
            1,
            s.RiskUnitSourceV1.PREMIUM_PAID,
            is_option=True,
        )
        for n, net in enumerate(nets)
    ]


def _held_overnight() -> mx.Trip:
    return mx.Trip(
        "2026-09-04-held",
        "WIDGETOIL",
        "2026-09-04",
        datetime.fromisoformat(f"2026-09-04T14:00:00{IST}"),
        datetime.fromisoformat(f"2026-09-07T09:20:00{IST}"),
        300,
        Decimal(500),
        1,
        s.RiskUnitSourceV1.PREMIUM_PAID,
        is_option=True,
    )


TRIPS = [
    *_day("2026-09-01", "10:00", [300, -100]),
    *_day("2026-09-02", "10:00", [700, -200]),
    *_day("2026-09-03", "14:00", [-400, -300]),
    *_day("2026-09-04", "10:00", [400]),
    _held_overnight(),
    *_day("2026-09-07", "10:00", [-600, 100]),
    *_day("2026-09-08", "10:00", [400, 400]),
    *_day("2026-09-09", "14:00", [-900], "GADGETIDX"),
    *_day("2026-09-10", "10:00", [100]),
    *_day("2026-09-11", "14:00", [-300, -300, -100]),
    *_day("2026-09-14", "14:00", [-50], "GADGETIDX"),
    *_day("2026-09-15", "14:00", [600]),
    *_day("2026-09-16", "10:00", [300, -100]),
]

BEST = [
    ("2026-09-08", 800),
    ("2026-09-15", 600),
    ("2026-09-02", 500),
    ("2026-09-04", 400),
    ("2026-09-01", 200),
]
WORST = [
    ("2026-09-09", -900),
    ("2026-09-03", -700),
    ("2026-09-11", -700),
    ("2026-09-07", -500),
    ("2026-09-14", -50),
]


def _built() -> None:
    assert "best-days" in S.FACTS, "the best-days fact is not in scope_map yet"
    assert hasattr(mx, "five_best_days"), "metrics.five_best_days is not built yet"


# ---------- gate 4: the five best days and their sum, from the hand count ----------


def test_the_five_best_days_and_their_sum_are_the_hand_count():
    _built()
    best = mx.five_best_days(TRIPS)
    assert [(d.trading_day, d.net) for d in best.days] == [(d, Decimal(n)) for d, n in BEST]
    assert best.sum == Decimal(2500)


def test_a_tie_for_the_last_place_goes_to_the_earlier_day():
    _built()
    days = [d.trading_day for d in mx.five_best_days(TRIPS).days]
    assert "2026-09-01" in days and "2026-09-16" not in days


def test_a_trade_counts_on_the_day_it_opened():
    _built()
    nets = {d.trading_day: d.net for d in mx.daily_series(TRIPS)}
    assert nets["2026-09-04"] == Decimal(900) and nets["2026-09-07"] == Decimal(-500)


def test_the_worst_five_are_the_hand_count_too():
    worst = mx.five_worst_days(TRIPS)
    assert [(d.trading_day, d.net) for d in worst.days] == [(d, Decimal(n)) for d, n in WORST]
    assert worst.sum == Decimal(-2850)


def test_best_days_are_the_worst_days_rule_with_the_sign_turned():
    """One definition: the worst five of the record with every result's sign turned are the best
    five, in the same order, and a tie breaks the same way."""
    _built()
    turned = [replace(t, net=-t.net) for t in TRIPS]
    worst_of_turned = mx.five_worst_days(turned)
    best = mx.five_best_days(TRIPS)
    assert [d.trading_day for d in worst_of_turned.days] == [d.trading_day for d in best.days]
    assert [-d.net for d in worst_of_turned.days] == [d.net for d in best.days]


def test_the_best_day_blocks_are_the_five_days_with_their_trades():
    _built()
    blocks = mx.best_day_blocks(TRIPS)
    assert [b.trading_day for b in blocks] == [d for d, _ in BEST]
    assert [b.trades for b in blocks] == [2, 1, 2, 1, 2]


# ---------- the page: what four of five share, each day, their sum, no share line ----------


def test_what_at_least_four_of_the_best_five_share_as_counts():
    _built()
    lines = SF.best_days_in_common(SF.record_context(TRIPS))
    assert lines == [
        "All 5 of your best days were WIDGETOIL options.",
        "4 of your 5 best days began before noon.",
    ]


def test_the_worst_days_say_what_they_said_before():
    assert SF.worst_days_in_common(SF.record_context(TRIPS)) == [
        "4 of your 5 worst days began between noon and 5 pm."
    ]


def test_the_page_names_the_five_days_and_their_sum():
    _built()
    text = readable(fact_page("best-days", TRIPS))
    assert "Your best trading days" in text
    assert "Those five days came to +₹2,500." in text
    for iso, _ in BEST:
        assert formatting.day(iso) in text
    for iso, _ in WORST[:1]:  # a worst day is not one of the five this page lists
        assert f"day-{iso}-when" not in fact_page("best-days", TRIPS)


def test_each_best_day_has_its_small_line_and_opens_its_trades():
    _built()
    html = fact_page("best-days", TRIPS)
    for iso, _ in BEST:
        assert f'<details class="day-block" id="day-{iso}">' in html
    assert html.count('class="day-block__line"') == 5


def test_the_page_prints_no_share_line():
    _built()
    text = readable(fact_page("best-days", TRIPS))
    for words in ("of 100", "Your other", "other days", "of every rupee", "share of", "% of"):
        assert words not in text, words


def test_the_page_leaves_the_held_trade_out_and_says_so():
    _built()
    text = readable(fact_page("best-days", TRIPS))
    assert "1 position held past the day is not counted here." in text
    assert "A trade counts here on the day you opened it." not in text


def test_the_page_names_no_cause_and_no_chance():
    _built()
    text = readable(fact_page("best-days", TRIPS)).lower()
    for words in (
        "because",
        "caused",
        "what made",
        "trading like",
        "would have made",
        "by chance",
        "luck",
        "random",
        "significant",
    ):
        assert words not in text, words


# ---------- the picture: ten days, one clock, one rupee scale ----------


class _Picture(HTMLParser):
    """The picture's days as drawn: for each, its link, its line's points and its dots."""

    def __init__(self) -> None:
        super().__init__()
        self.days: list[dict] = []
        self.hidden_tags: list[str] = []
        self._day: dict | None = None
        self._hidden = 0
        self._depth = 0

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "div" and "visually-hidden" in (a.get("class") or ""):
            self._hidden = 1
        elif self._hidden and tag == "div":
            self._hidden += 1
        if self._hidden:
            self.hidden_tags.append(tag)
            if "tabindex" in a:
                self.hidden_tags.append("tabindex")
        if tag == "a" and a.get("data-day"):
            self._day = {
                "iso": a["data-day"],
                "href": a.get("href"),
                "group": a.get("data-group"),
                "dots": [],
                "points": [],
            }
            self.days.append(self._day)
        elif self._day is not None and tag == "polyline":
            self._day["points"] = [
                tuple(float(v) for v in p.split(",")) for p in a["points"].split()
            ]
        elif self._day is not None and tag == "circle":
            self._day["dots"].append((float(a["cx"]), float(a["cy"]), a.get("class", "")))

    def handle_endtag(self, tag):
        if tag == "a":
            self._day = None
        if self._hidden and tag == "div":
            self._hidden -= 1


def _picture(html: str) -> _Picture:
    figure = "".join(re.findall(r'<figure[^>]*data-chart="ten-days".*?</figure>', html, re.S))
    assert figure, "the ten-days picture is not on the page"
    p = _Picture()
    p.feed(figure)
    return p


def test_the_picture_draws_the_ten_days_best_five_then_worst_five():
    _built()
    pic = _picture(fact_page("best-days", TRIPS))
    assert [d["iso"] for d in pic.days] == [d for d, _ in BEST] + [d for d, _ in WORST]
    assert [d["group"] for d in pic.days] == ["best"] * 5 + ["worst"] * 5


def test_a_dot_sits_where_each_trade_closed():
    _built()
    pic = _picture(fact_page("best-days", TRIPS))
    assert [len(d["dots"]) for d in pic.days] == [2, 1, 2, 1, 2, 1, 2, 3, 2, 1]
    assert sum(len(d["dots"]) for d in pic.days) == 17


def test_the_ten_lines_share_one_rupee_scale():
    """Pixels up per rupee are the same on every day: 8 Sep climbs 400 then 400 more; 2 Sep climbs 700."""
    _built()
    days = {d["iso"]: d for d in _picture(fact_page("best-days", TRIPS)).days}
    (_, y_start), (_, y_400), (_, y_800) = days["2026-09-08"]["points"]
    per_rupee = (y_start - y_800) / 800
    assert abs((y_start - y_400) / 400 - per_rupee) < 0.01
    (_, z_start), (_, z_700), _ = days["2026-09-02"]["points"]
    assert abs((z_start - z_700) / 700 - per_rupee) < 0.01
    assert per_rupee > 0
    (_, w_start), (_, w_900) = days["2026-09-09"]["points"]  # a loss hangs below its zero
    assert abs((w_900 - w_start) / 900 - per_rupee) < 0.01


def test_the_ten_lines_share_one_clock():
    """10:05 is the same distance across on every day it closes a trade at 10:05; 14:05 is later."""
    _built()
    days = {d["iso"]: d for d in _picture(fact_page("best-days", TRIPS)).days}
    ten_oh_five = {days[i]["dots"][0][0] for i in ("2026-09-01", "2026-09-02", "2026-09-08")}
    assert len(ten_oh_five) == 1
    assert days["2026-09-15"]["dots"][0][0] > max(ten_oh_five)
    assert days["2026-09-09"]["dots"][0][0] == days["2026-09-15"]["dots"][0][0]  # both 14:05


def test_each_day_in_the_picture_opens_its_trades():
    _built()
    html = fact_page("best-days", TRIPS)
    for d in _picture(html).days:
        if d["group"] == "best":
            assert d["href"] == f"#day-{d['iso']}"
            assert f'id="day-{d["iso"]}"' in html
        else:
            assert d["href"].startswith(S.fact_href("worst-days", lens=False))
            assert d["href"].endswith(f"#day-{d['iso']}")


def test_the_picture_draws_through_charts_py_and_carries_its_figures_as_text(monkeypatch):
    _built()
    assert hasattr(charts, "ten_days_chart"), "charts.ten_days_chart is not built yet"
    drawn, texted = [], []
    ten, table = charts.ten_days_chart, charts.text_table
    monkeypatch.setattr(charts, "ten_days_chart", lambda *a, **k: drawn.append(a) or ten(*a, **k))
    monkeypatch.setattr(charts, "text_table", lambda *a, **k: texted.append(a) or table(*a, **k))
    fact_page("best-days", TRIPS)
    assert len(drawn) == 1 and texted


def test_the_hidden_table_is_plain_text_with_nothing_focusable():
    _built()
    html = fact_page("best-days", TRIPS)
    pic = _picture(html)
    assert "table" in pic.hidden_tags, "the picture has no visually hidden text table"
    for tag in ("a", "button", "input", "select", "textarea", "summary", "tabindex"):
        assert tag not in pic.hidden_tags, tag


def test_the_hidden_table_has_every_day_with_its_result():
    _built()
    figure = "".join(
        re.findall(
            r'<figure[^>]*data-chart="ten-days".*?</figure>', fact_page("best-days", TRIPS), re.S
        )
    )
    rows = re.findall(r"<tr>(.*?)</tr>", figure.split("<tbody>", 1)[1], re.S)
    cells = [re.findall(r"<td[^>]*>(.*?)</td>", r, re.S) for r in rows]
    assert [c[0] for c in cells] == [formatting.day(d) for d, _ in BEST + WORST]
    assert [c[1] for c in cells] == ["Best five"] * 5 + ["Worst five"] * 5
    assert [c[3] for c in cells] == [formatting.rupees(Decimal(n)) for _, n in BEST + WORST]


# ---------- under the picture: what four of each five share, side by side as counts ----------


class _Table(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.rows: list[list[str]] = []
        self._in = False
        self._cell: list[str] | None = None
        self._row: list[str] | None = None

    def handle_starttag(self, tag, attrs):
        if tag == "table" and "ten-days-counts" in (dict(attrs).get("class") or ""):
            self._in = True
        elif self._in and tag == "tr":
            self._row = []
        elif self._in and tag in ("td", "th"):
            self._cell = []

    def handle_endtag(self, tag):
        if tag == "table":
            self._in = False
        elif tag in ("td", "th") and self._cell is not None and self._row is not None:
            self._row.append(re.sub(r"\s+", " ", "".join(self._cell)).strip())
            self._cell = None
        elif tag == "tr" and self._row is not None:
            self.rows.append(self._row)
            self._row = None

    def handle_data(self, data):
        if self._cell is not None:
            self._cell.append(data)


def test_what_four_of_each_five_share_is_set_side_by_side_under_the_picture():
    _built()
    html = fact_page("best-days", TRIPS)
    table = _Table()
    table.feed(html)
    assert table.rows == [
        ["", "Your five best days", "Your five worst days"],
        ["Book", "5 of 5: WIDGETOIL options", "fewer than 4 of 5"],
        ["Began", "4 of 5: before noon", "4 of 5: between noon and 5 pm"],
    ]
    assert html.index('data-chart="ten-days"') < html.index("ten-days-counts")


def test_when_neither_five_shares_anything_the_line_reads_as_d9_signed_it():
    """Ten days, one trade each, each in its own book: five gains (three before noon, two after) and
    five losses (three before noon, two after). No book, no hour, no size and no losing run reaches
    four of five on either side, so the page says so in the signed sentence."""
    _built()
    trips = [
        *_day("2026-09-01", "10:00", [500], "ALPHAOIL"),
        *_day("2026-09-02", "10:00", [600], "BRAVOIDX"),
        *_day("2026-09-03", "10:00", [700], "CHARLIEGAS"),
        *_day("2026-09-04", "14:00", [800], "DELTAORE"),
        *_day("2026-09-07", "14:00", [900], "ECHOWHEAT"),
        *_day("2026-09-08", "10:00", [-500], "FOXTROTOIL"),
        *_day("2026-09-09", "10:00", [-600], "GOLFIDX"),
        *_day("2026-09-10", "10:00", [-700], "HOTELGAS"),
        *_day("2026-09-11", "14:00", [-800], "INDIAORE"),
        *_day("2026-09-14", "14:00", [-900], "JULIETWHEAT"),
    ]
    text = readable(fact_page("best-days", trips))
    assert (
        "No four of your best days share a book, an hour or a size, and no four of your worst do."
        in text
    )
    assert (
        "Four of five of your best days share none of a book, an hour or a size, and neither do your worst."
        not in text
    )


# ---------- fewer than five days: told so, as the worst-days page tells him ----------


def test_under_five_days_the_page_says_trading_days_never_best_days():
    _built()
    for nets in ([600], [600, 200], [400, 300, 200, 100]):
        text = readable(fact_page("best-days", trips_from(nets)))
        assert not re.findall(r"(?i).{0,40}best (?:trading )?days?.{0,20}", text), nets
        assert f"You have {len(nets)} trading day" in text, nets


def test_under_five_days_the_title_follows_the_body():
    _built()
    assert S.title_of("best-days", 5) == "Your best trading days"
    assert S.title_of("best-days", 4) == "Your 4 trading days"
    assert S.title_of("best-days", 1) == "Your only trading day"


def test_under_ten_days_there_is_no_picture_and_the_page_says_how_many_it_needs():
    _built()
    html = fact_page("best-days", trips_from([500, -400, 300, -200, 100, 600, -700]))
    assert 'data-chart="ten-days"' not in html
    assert "needs ten trading days" in readable(html) and "You have 7" in readable(html)


# ---------- where the fact sits ----------


def test_the_fact_sits_after_the_worst_days_in_chapter_one_and_under_the_phone_dial():
    """Founder's ruling, 18 Dec (Rikk, Discord): it sits in chapter 1's list of pages right after
    "Your worst trading days", and in the list under the phone dial."""
    _built()
    keys = [f.key for f in S.chapter(1).facts]
    assert keys == ["hidden", "worst-days", "best-days", "money", "charges"]
    fact = S.FACTS["best-days"]
    assert fact.title == "Your best trading days" and fact.on_phone_dial is False


def test_the_next_links_run_worst_days_then_best_days_then_what_followed_worst_days_on_main():
    _built()
    assert S.next_step("worst-days", 5)["label"] == f"Next: {S.FACTS['best-days'].title}"
    assert S.next_step("best-days", 5)["label"] == f"Next: {S.FACTS['money'].title}"
    assert S.next_step("charges", 5)["label"] == f"Next, chapter 2: {S.FACTS['math'].title}"


def test_under_five_days_the_spine_says_nothing_about_five_days_for_the_best_days():
    """Fewer than five days are never called five: the signed line is drawn from five days on."""
    _built()
    assert S.next_step("worst-days", 5)["line"] == "The five days with the largest gains"
    assert S.next_step("worst-days", 4)["line"] == ""


def test_chapter_ones_desktop_dial_draws_the_wedges_main_draws_and_none_for_best_days():
    """Founder's ruling, 18 Dec: no fifth wedge. On main the desktop dial of chapter 1 has four
    wedges (hidden, worst days, money, charges); the best days are reached from the worst-days
    page and the chapter's list, not from a wedge."""
    from services.production.api import dial as D
    from tests.helpers.hub_answers import CTX
    from tests.helpers.scope_chapters import IMP

    _built()
    view = SF.chapter_view(1, SF.facts(CTX, IMP))
    desk = str(D.scope_dial(view, "desktop"))
    wedges = re.findall(r'<a class="scope__slice.*?</a>', desk, flags=re.DOTALL)
    assert len(wedges) == 4
    assert not [w for w in wedges if "best trading days" in w.lower() or "best days" in w.lower()]
    assert "Your best trading days" in [r["title"] for r in view["phone_list"]]


def test_the_process_page_still_counts_three_best_days_as_it_did():
    from services.production.api import process

    assert process.BEST_DAYS == 3
