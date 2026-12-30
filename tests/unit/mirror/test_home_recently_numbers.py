"""TICKET-1363: the new Home, part 2: Recently (your last session, your last 30 trading days,
"Your week ›") and Know your numbers with the charges strip.

Every record here is made up. Figures are worked by hand in the comments, before the run; the
words are typed from the D9 list signed on part 1 (comment 18926), and "Your week ›" from
comment 18927.
"""

from __future__ import annotations

import re
from datetime import date, timedelta
from decimal import Decimal
from html import unescape
from urllib.parse import parse_qs, urlparse

import pytest

from services.production.api import charges_view, formatting
from services.production.api import scope_facts as SF
from services.production.api import scope_map as SM
from services.production.api import trade_list as TL
from services.production.api import week_card as W
from services.production.charges import waterfall
from services.production.mirror import figure_registry as FR
from tests.helpers.back_in_b1 import trip

D = Decimal


def _recent():
    from services.production.api import home_recent

    return home_recent


def _numbers():
    from services.production.api import home_numbers

    return home_numbers


def said(markup) -> str:
    text = " ".join(unescape(re.sub(r"<[^>]+>", " ", str(markup))).split())
    return re.sub(r" ([.,;])", r"\1", text)


def held(tid, day, opened, next_day, closed, net, lots=1):
    """A trade opened on ``day`` and closed on ``next_day``: held past the day."""
    t = trip(tid, day, opened, opened, net, lots=lots)
    leave = t.entry_ts.replace(
        year=int(next_day[:4]),
        month=int(next_day[5:7]),
        day=int(next_day[8:]),
        hour=int(closed[:2]),
        minute=int(closed[3:]),
    )
    from dataclasses import replace

    return replace(t, exit_ts=leave, holding_seconds=int((leave - t.entry_ts).total_seconds()))


# ---------- Gate 1: every figure is the page it opens, to the rupee; Gross − Charges = Net ----------
# Five trades with paise, NIFTY options, one lot each. Each trade's printed figure is the step in
# its day's running result, each running value rounded once, half away from zero
# (scope_map.trade_nets):
#   02 Mar  f1 09:20-09:30 +100.60   running +100.60 -> 101   f1 = +101
#           f2 10:00-10:10  -40.75   running  +59.85 ->  60   f2 =  -41
#   03 Mar  f3 09:20-09:30  -70.80   running  -70.80 -> -71   f3 =  -71
#           f4 10:00-10:10  -10.90   running  -81.70 -> -82   f4 =  -11
#   04 Mar  f5 11:00-11:20  +20.45   running  +20.45 ->  20   f5 =  +20
# Those trade figures add up to 101 - 41 - 71 - 11 + 20 = -2, the list's total. Net P&L is the
# record's result rounded once, the figure Scope's dial and After charges print:
#   100.60 - 40.75 - 70.80 - 10.90 + 20.45 = -1.40 -> -1.
# Charges stored with f1-f4 (his tradebook carried them); f5 has none:
#   20.30 + 15.40 + 12.65 + 9.99 = 58.34 -> 58.  Gross P&L = -1 + 58 = +57.  57 - 58 = -1.
# Winners f1, f5: their list totals 101 + 20 = +121. Losers f2, f3, f4: -41 - 71 - 11 = -123.

FIG = [
    trip("f1", "2026-03-02", "09:20", "09:30", "100.60"),
    trip("f2", "2026-03-02", "10:00", "10:10", "-40.75"),
    trip("f3", "2026-03-03", "09:20", "09:30", "-70.80"),
    trip("f4", "2026-03-03", "10:00", "10:10", "-10.90"),
    trip("f5", "2026-03-04", "11:00", "11:20", "20.45"),
]
FEES = {"f1": D("20.30"), "f2": D("15.40"), "f3": D("12.65"), "f4": D("9.99")}
ENTRIES = [
    waterfall.TripCharge(
        t.trip_id,
        t.trading_day,
        t.net + FEES[t.trip_id],
        "tradebook",
        {"tradebook": FEES[t.trip_id]},
    )
    for t in FIG
    if t.trip_id in FEES
] + [waterfall.TripCharge("f5", "2026-03-04", D("20.45"), "none", {})]
CTX = SF.record_context(FIG)


def _nums():
    N = _numbers()
    return N.numbers(FIG, SM.trade_nets(FIG), waterfall.build(ENTRIES, FIG), gross_only=False)


def _tile(nums, label):
    return next(t for t in nums["general"] + nums["performance"] if t["label"] == label)


def opened(href: str) -> tuple[int, int]:
    """The trades page a link opens: (its trades, its total as printed), from its own listing."""
    url = urlparse(href)
    key = url.path.removeprefix("/mirror/fact/").removesuffix("/trades")
    query = {k: v[0] for k, v in parse_qs(url.query).items()}
    listing = TL.listing(key, CTX, query, {})
    shown = sum(len(g["trades"]) for g in listing["groups"])
    return shown, formatting.whole(sum((g["net"] for g in listing["groups"]), D(0)))


def test_the_record_is_one_where_rounding_once_and_per_trade_differ():
    assert formatting.whole(sum((t.net for t in FIG), D(0))) == -1
    assert SM.printed_sum(FIG, SM.trade_nets(FIG)) == -2


def test_net_pnl_is_the_record_cut_once_and_opens_every_trade():
    tile = _tile(_nums(), "Net P&L")
    assert tile["fig"].value == -1
    assert opened(tile["href"])[0] == 5


def test_total_trades_is_the_count_of_the_list_it_opens():
    tile = _tile(_nums(), "Total trades")
    assert tile["fig"].value == 5 and opened(tile["href"])[0] == 5


def test_gross_less_charges_is_net_exactly_and_charges_are_the_charges_pages():
    # By hand, each rounded once, half away from zero: net -1.40, rounded -1 (.40, toward zero);
    # charges 20.30 + 15.40 + 12.65 + 9.99 = 58.34; before charges -1.40 + 58.34 = 56.94,
    # rounded 57 (.94, up). The charges as the charges page prints them: 57 - (-1) = 58, and
    # Gross is the net plus them, -1 + 58 = 57.
    nums = _nums()
    gross, charges, net = (_tile(nums, k)["fig"].value for k in ("Gross P&L", "Charges", "Net P&L"))
    assert (gross, charges, net) == (57, -58, -1)
    assert gross + charges == net
    # The charges tile opens Where the money went, which prints the same charges in all.
    assert _tile(nums, "Charges")["href"].startswith("/mirror/fact/charges")
    wf = waterfall.build(ENTRIES, FIG)
    assert charges_view.view(wf, {"trips": FIG})["total"] == 58


def test_a_trade_without_charges_is_named_under_the_charges_tile():
    assert _tile(_nums(), "Charges")["sub"] == "none on 1 trade"


def test_best_and_worst_trade_are_their_trades_printed_figures_and_open_their_days():
    nums = _nums()
    best, worst = _tile(nums, "Best trade"), _tile(nums, "Worst trade")
    assert (best["fig"].value, best["href"]) == (101, "/mirror/day/2026-03-02")
    assert (worst["fig"].value, worst["href"]) == (-71, "/mirror/day/2026-03-03")


def test_the_winners_and_losers_lists_the_averages_open_hold_their_trades():
    nums = _nums()
    assert opened(_tile(nums, "Average win")["href"]) == (2, 121)
    assert opened(_tile(nums, "Average loss")["href"]) == (3, -123)


def test_charges_strip_says_more_than_half_your_gross_when_it_holds():
    strip = _nums()["strip"]
    # 58 x 2 = 116 > +57: more than half the gross. Net -1 is not a loss charges are part of.
    assert strip["words"] == "more than half your gross P&L" and strip["share"] is None
    assert strip["gw"] is None  # the gross is a gain: no Gross + Charges bar


def test_charges_strip_counts_charges_out_of_every_100_rupees_lost():
    N = _numbers()
    wf = waterfall.build(ENTRIES, FIG)
    # Gross -300, charges 100, net -400: 100 of the 400 lost = 25 of every 100. The bar's
    # gross part is 300 / (300 + 100) = 75.0 of its length.
    strip = N.strip(wf, D(-300), D(100), D(-400))
    assert (strip["share"], strip["gw"], strip["words"]) == (25, D("75.0"), None)


def test_no_charges_column_gives_no_strip_and_says_so():
    N = _numbers()
    nums = N.numbers(FIG, SM.trade_nets(FIG), waterfall.build([], FIG), gross_only=True)
    assert nums["strip"] is None
    assert _tile(nums, "Charges")["fig"] is None
    assert _tile(nums, "Net P&L")["info"] == "Before charges: your file has no charges column"
    assert _tile(nums, "Gross P&L")["fig"].value == _tile(nums, "Net P&L")["fig"].value == -1


def test_nine_tiles_a_column_and_eight_on_a_phone():
    nums = _nums()
    assert [t["label"] for t in nums["general"]] == [
        "Total trades",
        "Volume",
        "Trading days",
        "Gross P&L",
        "Charges",
        "Net P&L",
        "Best trade",
        "Worst trade",
        "Biggest drop",
    ]
    assert [t["label"] for t in nums["performance"]] == [
        "Batting average",
        "Needed to break even",
        "Win/loss ratio",
        "Average win",
        "Average loss",
        "Profit factor",
        "In/out average",
        "Per trade",
        "Longest losing run",
    ]
    core = [t["label"] for t in nums["general"] + nums["performance"] if t["core"]]
    assert len(core) == 8
    assert [t["label"] for t in nums["general"] + nums["performance"] if t["wide"]] == [
        "Biggest drop",
        "Longest losing run",
    ]


# ---------- Gate 2: each last-session sentence only when its fact holds ----------
# NIFTY's session opens 09:15, so a trade opened before 09:45 is in the first 30 minutes.


def _session(trips, usual):
    R = _recent()
    day = max(t.trading_day for t in trips)
    ts = sorted((t for t in trips if t.trading_day == day), key=lambda t: (t.entry_ts, t.trip_id))
    return [said(s) for s in R.sentences(ts, SM.trade_nets(trips), usual)]


def test_the_lead_names_the_trades_the_result_and_the_first_30_minutes():
    # +50 at 09:20, -20 at 09:30, +10 at 11:00: 3 trades, +40, 2 of them before 09:45.
    day = [
        trip("s1", "2026-03-10", "09:20", "09:25", 50),
        trip("s2", "2026-03-10", "09:30", "09:40", -20),
        trip("s3", "2026-03-10", "11:00", "11:10", 10),
    ]
    assert _session(day, 3)[0] == "3 trades, +₹40. 2 of them in the first 30 minutes."


def test_the_lead_says_nothing_of_the_first_30_minutes_when_none_were():
    day = [trip("s1", "2026-03-10", "11:00", "11:10", 10)]
    assert _session(day, 1)[0] == "1 trade, +₹10."


def test_a_loss_then_the_next_trade_within_5_minutes():
    # -150.40 closed 10:00, next opened 10:03: printed -150.
    day = [
        trip("q1", "2026-03-10", "09:50", "10:00", "-150.40"),
        trip("q2", "2026-03-10", "10:03", "10:10", 80),
    ]
    assert "Your first trade lost ₹150; you took the next one 3 minutes later." in _session(day, 2)


def test_within_a_minute_and_a_later_trade_named_by_its_time():
    day = [
        trip("q0", "2026-03-10", "09:50", "09:55", 30),
        trip("q1", "2026-03-10", "10:00", "10:05", -60),
        trip("q2", "2026-03-10", "10:05", "10:10", 20),
    ]
    assert "Your trade at 10:00 lost ₹60; you took the next one within a minute." in _session(
        day, 3
    )


def test_no_quick_back_sentence_after_6_minutes_or_after_a_win():
    late = [
        trip("q1", "2026-03-10", "09:50", "10:00", -60),
        trip("q2", "2026-03-10", "10:06", "10:10", 20),
    ]
    won = [
        trip("q1", "2026-03-10", "09:50", "10:00", 60),
        trip("q2", "2026-03-10", "10:01", "10:10", 20),
    ]
    for day in (late, won):
        assert not any("took the next one" in s for s in _session(day, 2))


def test_a_bigger_size_after_a_loss():
    day = [
        trip("b1", "2026-03-10", "09:50", "10:00", -100, lots=1),
        trip("b2", "2026-03-10", "10:20", "10:30", 50, lots=2),
    ]
    assert "After a loss at 09:50, your next trade was 2 lots against 1." in _session(day, 2)
    same = [
        trip("b1", "2026-03-10", "09:50", "10:00", -100, lots=2),
        trip("b2", "2026-03-10", "10:20", "10:30", 50, lots=2),
    ]
    assert not any("lots against" in s for s in _session(same, 2))


def test_the_count_against_his_usual_only_when_it_differs():
    day = [
        trip("c1", "2026-03-10", "11:00", "11:10", 10),
        trip("c2", "2026-03-10", "12:00", "12:10", 10),
    ]
    assert "2 trades against your usual 5." in _session(day, 5)
    assert not any("your usual" in s for s in _session(day, 2))


@pytest.mark.parametrize(("last", "words"), [(10, "a win"), (-10, "a loss"), (0, "a level trade")])
def test_how_he_stopped(last, words):
    day = [
        trip("e1", "2026-03-10", "11:00", "11:10", 5),
        trip("e2", "2026-03-10", "12:00", "12:10", last),
    ]
    assert _session(day, 2)[-1] == f"You stopped after {words}."


def test_at_most_three_in_the_fixed_priority():
    # Every sentence holds: the lead, the quick re-entry and the bigger size are said; the
    # count and how he stopped are not.
    day = [
        trip("p1", "2026-03-10", "09:50", "10:00", -100, lots=1),
        trip("p2", "2026-03-10", "10:02", "10:20", -40, lots=3),
    ]
    lines = _session(day, 5)
    assert len(lines) == 3
    assert lines[1].startswith("Your first trade lost") and lines[2].startswith(
        "After a loss at 09:50"
    )


def test_the_session_is_his_latest_day_with_trades_and_none_without_any():
    R = _recent()
    two = [
        trip("d1", "2026-03-09", "11:00", "11:10", 10),
        trip("d2", "2026-03-12", "11:00", "11:10", -30),
    ]
    session = R.last_session(two, SM.trade_nets(two))
    assert session["day"] == "2026-03-12" and session["net"] == -30
    assert session["href"] == "/mirror/day/2026-03-12"
    assert said(session["lines"][0]) == "1 trade, −₹30."
    assert R.last_session([], {}) is None and R.sentences([], {}, 3) == []


def test_one_or_two_trades_label_their_dots_and_more_do_not():
    R = _recent()
    two = [
        trip("t1", "2026-03-10", "09:50", "10:00", "-150.40"),
        trip("t2", "2026-03-10", "10:30", "10:40", 80),
    ]
    dots = R.last_session(two, SM.trade_nets(two))["dots"]
    assert [d["label"] for d in dots] == ["09:50 · −₹150", "10:30 · +₹80"]
    three = two + [trip("t3", "2026-03-10", "11:30", "11:40", 5)]
    assert all(d["label"] is None for d in R.last_session(three, SM.trade_nets(three))["dots"])


# ---------- Gate 3: the last 30 trading days, same-day trades as the KPIs, hidden under 30 ----------
# 40 weekdays from 05 Jan 2026, two trades a day. The first 10: two losses of -50 each. The last
# 30: a win of +100 and a loss of -50. On the last day a third trade, +200, held to the next day.
#   last 30, same-day: 30 wins of 60 decided            -> 50 of 100
#   all time, same-day: 30 wins of 80 decided            -> 37.5 of 100
#   Every figure reads same-day trades only, like the KPIs: h1 (+200, held past its day) is in
#   none of them.
#   per trade, last 30: 30 x 50 / 60 = 25                -> +25
#   per trade, all time: (1,500 - 1,000) / 80 = 6.25     -> +6
#   net, last 30: +1,500 over 60 trades. Trades a day: 2 and 2, the same as all time.


def _weekdays(n, start=date(2026, 1, 5)):
    out, d = [], start
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d.isoformat())
        d += timedelta(days=1)
    return out


def _forty():
    days = _weekdays(41)
    trips = []
    for i, day in enumerate(days[:40]):
        if i < 10:
            trips += [
                trip(f"o{i}a", day, "10:00", "10:10", -50),
                trip(f"o{i}b", day, "11:00", "11:10", -50),
            ]
        else:
            trips += [
                trip(f"n{i}a", day, "10:00", "10:10", 100),
                trip(f"n{i}b", day, "11:00", "11:10", -50),
            ]
    trips.append(held("h1", days[39], "15:00", days[40], "10:00", 200))
    return trips, days


def test_the_last_30_trading_days_read_same_day_trades_like_the_kpis():
    R = _recent()
    trips, days = _forty()
    L = R.lately(trips, SM.trade_nets(trips))
    assert (L["from"], L["to"]) == (days[10], days[39])
    assert L["rate"] == (50, 37.5, "up")
    assert L["per"] == (25, 6, "up")
    assert L["day"] == (2, 2, None)
    assert (L["net"], L["trades"]) == (1500, 60)


def test_hidden_under_30_trading_days():
    R = _recent()
    trips, days = _forty()
    short = [t for t in trips if t.trading_day >= days[11]]  # 29 trading days
    assert R.lately(short, SM.trade_nets(short)) is None


# ---------- Gate 4: sparklines from real months only; under 3 months none ----------
# Net by month, each trade as printed: Jan +100, Feb -30, Mar +50 -> cumulative +100, +70, +120.


def test_sparklines_are_his_months_and_need_three():
    N = _numbers()
    three = [
        trip("m1", "2026-01-12", "10:00", "10:10", 100),
        trip("m2", "2026-02-12", "10:00", "10:10", -30),
        trip("m3", "2026-03-12", "10:00", "10:10", 50),
    ]
    wf = waterfall.build([], three)
    points = N.monthly_points(three, SM.trade_nets(three), wf, [])
    assert points["Net P&L"] == [100, 70, 120]
    assert "Charges" not in points  # no charges stored: no charges line
    assert N.mini_spark(points["Net P&L"]) is not None
    two = three[:2]
    points = N.monthly_points(two, SM.trade_nets(two), waterfall.build([], two), [])
    assert N.mini_spark(points["Net P&L"]) is None
    nums = N.context(two, SM.trade_nets(two), waterfall.build([], two), [], False)["nums"]
    assert all(t["spark"] is None for t in nums["general"] + nums["performance"])


def test_at_most_the_last_18_months():
    N = _numbers()
    months = [date(2025, 1, 15) + timedelta(days=31 * i) for i in range(24)]
    trips = [trip(f"y{i}", d.isoformat(), "10:00", "10:10", 10) for i, d in enumerate(months)]
    points = N.monthly_points(trips, SM.trade_nets(trips), waterfall.build([], trips), [])
    assert len(points["Net P&L"]) == 18 and points["Net P&L"][-1] == 240


# ---------- Gate 5: D9 words only from comment 18926 ----------
# Every word a trader reads in the two sections, typed from the signed list. A figure, a date,
# a time, an instrument and a count are read as # before the check.

SIGNED = [
    "Your last session",
    "Open the day ›",
    "Add a line about this day ›",
    "You wrote:",
    "# trades, #.",
    "# trade, #.",
    "# of them in the first 30 minutes.",
    "Your first trade lost #; you took the next one # minutes later.",
    "Your first trade lost #; you took the next one # minute later.",
    "Your first trade lost #; you took the next one within a minute.",
    "Your trade at # lost #; you took the next one # minutes later.",
    "Your trade at # lost #; you took the next one within a minute.",
    "After a loss at #, your next trade was # lots against #.",
    "# trades against your usual #.",
    "# trade against your usual #.",
    "You stopped after a win.",
    "You stopped after a loss.",
    "You stopped after a level trade.",
    "# · #",
    "Your last 30 trading days",
    "# – # · against all time",
    "all time: #",
    "same as all time",
    "higher than all time",
    "lower than all time",
    "▲",
    "▼",
    "Your last 30 days with trades in your file.",
    "Your last 30 days with trades in your file. Trades kept open closed later, up to #.",
    "Your week ›",
    "Know your numbers",
    "General",
    "Performance",
    "All your numbers",
    "Total trades",
    "Volume",
    "lots",
    "units",
    "Trading days",
    "Gross P&L",
    "Charges",
    "none on # trades",
    "none on # trade",
    "Net P&L",
    "Best trade",
    "Worst trade",
    "Biggest drop",
    "from #",
    "Batting average",
    "Needed to break even",
    "Win/loss ratio",
    "average win ÷ average loss",
    "Average win",
    "Average loss",
    "Profit factor",
    "money won ÷ money lost",
    "In/out average",
    "entry to exit, median",
    "Per trade",
    "Longest losing run",
    "in a row",
    "Charges vs trading P&L",
    "# in charges",
    "# in charges, # of every 100 rupees you lost",
    "# in charges, more than half your gross P&L",
    "Gross P&L #",
    "Charges #",
    "= Net P&L #",
    # New with Scope's first page as one story (26 Dec 2026), for D9: the money tile is one
    # line that opens Where the money went.
    "Charges took # of your # result ›",
    "Show all numbers",
    "Show fewer",
    "Before charges: your file has no charges column",
    "Batting average, average win and loss, win/loss ratio and longest losing run count "
    "same-day trades only",
    # Not new words: the dots' and the timeline's accessible names, a figure's own unit.
    "Your trades that session, by the time you opened them",
    "#×",
    "—",
    "ⓘ",
    "·",
    "# trades",
    "# trade",
    # "trades a day" is signed for part 1's chips; here it labels the same figure.
    "Trades a day",
    # New with every card's opener (29 Dec 2026), for D9: its label and its file's link.
    "How it's worked",
    "›",
    "Check it yourself ›",
    "(CSV)",
]
# Inside the opener, each figure's lines are the figure registry's own words (read, never typed).
SIGNED += [w for e in FR.ENTRIES for w in (e.name, e.plain, f"{e.rows}. {e.rounding}")]
FIGURES = [
    (re.compile(r"[−+]?₹[\d,]+(\.\d+)?"), "#"),
    (re.compile(r"\b(Mon|Tue|Wed|Thu|Fri|Sat|Sun) "), ""),
    (re.compile(r"\b\d{2} (Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec) \d{4}\b"), "#"),
    (re.compile(r"\b\d{1,2}:\d{2}\b"), "#"),
    (re.compile(r"\bNIFTY\b"), "#"),
    (re.compile(r"\b\d+(\.\d+)? of 100\b"), "#"),
    (re.compile(r"\b\d+ min\b"), "#"),
    (re.compile(r"\b[\d,]+(\.\d+)?\b"), "#"),
    (re.compile(r"#( · #)+"), "# · #"),
]


def _render(name: str, **ctx) -> str:
    from services.production.api.app import TEMPLATES

    return TEMPLATES.env.get_template(name).render(**ctx)


BLOCK = re.compile(r"</?(?:p|div|section|h2|h3|li|ol|details|summary|a|span|small|b)\b[^>]*>")
INLINE = re.compile(r'<(span|b) class="num[^"]*">([^<]*)</\1>')


def _plain(s: str) -> str:
    """A run of words with its figures, dates, times and instruments read as #."""
    s = " ".join(unescape(s).split()).replace("“", "").replace("”", "")
    for pattern, to in FIGURES:
        s = pattern.sub(to, s)
    return re.sub(r" ([.,;])", r"\1", s).strip()


def _chunks(html: str) -> list[str]:
    """Every block's words (inline tags dropped), and every title and aria-label."""
    attrs = re.findall(r'(?:title|aria-label)="([^"]*)"', html)
    text = re.sub(r"<[^>]+>", " ", BLOCK.sub("\n", INLINE.sub(r"\2", html)))
    found = [_plain(raw) for raw in [*attrs, *text.split("\n")]]
    return [c for c in found if c and c != "#"]


def _loose(html: str) -> list[str]:
    signed = {_plain(w) for w in SIGNED}
    return [c for c in _chunks(html) if c not in signed]


def _home_context():
    R, N = _recent(), _numbers()
    trips, _ = _forty()
    nets = SM.trade_nets(trips)
    week = W.build(trips, max(t.exit_ts.date() for t in trips) + timedelta(days=7))
    ctx = {
        "session": R.last_session(trips, nets),
        "session_journal": "/journals",
        "session_note": None,
        "lately": R.lately(trips, nets),
        "file_end": "2026-03-03",
        "week_href": R.week_href(week),
    }
    return ctx, N.context(FIG, SM.trade_nets(FIG), waterfall.build(ENTRIES, FIG), ENTRIES, False)


def test_every_word_in_the_two_sections_is_signed():
    recent, nums = _home_context()
    html = _render("home/_recently.html", **recent) + _render("home/_numbers.html", **nums)
    assert _loose(html) == []


def test_the_strip_and_the_session_variants_are_signed_too():
    N = _numbers()
    nums = N.context(FIG, SM.trade_nets(FIG), waterfall.build(ENTRIES, FIG), ENTRIES, False)
    nums["nums"]["strip"] = N.strip(waterfall.build(ENTRIES, FIG), D(-300), D(100), D(-400))
    gross_only = N.context(FIG, SM.trade_nets(FIG), waterfall.build([], FIG), [], True)
    html = _render("home/_numbers.html", **nums) + _render("home/_numbers.html", **gross_only)
    assert _loose(html) == []


def test_no_advice_no_grade_no_would_have():
    recent, nums = _home_context()
    text = said(
        _render("home/_recently.html", **recent) + _render("home/_numbers.html", **nums)
    ).lower()
    for word in ("should", "try to", "better", "worse", "would have", "score", "streak", "great"):
        assert not re.search(rf"\b{word}\b", text), word


# ---------- Home itself: the sections are on it, the week card is not ----------


def _sunday_after(trips) -> date:
    last = max(t.exit_ts.date() for t in trips)
    return last - timedelta(days=last.weekday()) + timedelta(days=6)


def test_home_carries_recently_and_know_your_numbers(client, engine, monkeypatch):
    html = client.get("/").text
    text = said(html)
    for heading in ("Your last session", "Know your numbers", "General", "Performance"):
        assert heading in text
    assert 'class="hs-more"' in html and "<summary" in html  # Show all numbers needs no script


def test_the_week_card_leaves_home_and_your_week_opens_the_weekly_page(client, engine, monkeypatch):
    from sqlalchemy import select

    from services.production.db import models as m
    from services.production.db.session import make_session
    from services.production.mirror import loader

    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader).order_by(m.Trader.id)).first()
        trips, _ = loader.load_for(sess, trader)
    sunday = _sunday_after(trips)
    monkeypatch.setattr(W, "today", lambda: sunday)
    html = client.get("/").text
    assert 'id="week-card-title"' not in html and "Hide until next week" not in said(html)
    link = re.search(r'<a class="link hn-week__link" href="([^"]+)">Your week ›</a>', html)
    assert link is not None
    # 1241's weekly page has its route now; it opens on the week just closed (comment 18927).
    assert link.group(1) == "/week"


def test_no_your_week_link_when_his_record_does_not_reach_the_week(client, engine, monkeypatch):
    monkeypatch.setattr(W, "today", lambda: date(2099, 1, 5))
    assert "Your week ›" not in client.get("/").text


def test_on_any_width_a_figure_is_never_cut_and_every_link_is_a_44px_tap():
    """The page read at 1280 on Home's own column: a tile with a sparkline cut its figure short,
    and the heads' links were 32px. A figure keeps its width and its sparkline drops under it."""
    from pathlib import Path

    css = Path("services/production/api/static/css/pages/home-numbers.css").read_text("utf-8")
    assert ".hs-cell__row { flex-wrap: wrap;" in css
    assert ".hs-cell__fig { flex: 0 0 auto; max-width: 100%; overflow: visible;" in css
    assert ".hn .hs-head > .link--back { min-height: 44px; }" in css
    assert (
        ".hn .hs-sess__add .link { display: inline-flex; align-items: center; min-height: 44px; }"
        in css
    )


def _opened(trips, href: str) -> tuple[dict, list]:
    """The trades list a link opens, as the route draws it from the same record."""
    url = urlparse(unescape(href))
    assert url.path == "/mirror/fact/risk/trades", href
    query = {k: v[0] for k, v in parse_qs(url.query).items()}
    ctx = SF.record_context(trips)
    listing = TL.listing("risk", ctx, query, {})
    shown = [ctx["trips"][r["number"] - 1] for g in listing["groups"] for r in g["trades"]]
    return listing, shown


def test_each_last_30_cell_opens_the_trades_list_over_its_range_and_heads_with_its_figure():
    """1368's range on the trades list is on main: each cell opens its trades. The block counts
    same-day trades only, so every cell opens the same-day trades of its 30 days (one trade in
    the range was held past its day), and the list heads itself with the cell's net to the
    rupee. Worked by hand in _forty: 60 same-day trades, +₹1,500, 30 of them made money."""
    R = _recent()
    trips, days = _forty()
    L = R.lately(trips, SM.trade_nets(trips))
    assert L["href"] == L["rate_href"] == TL.range_href(days[10], days[39], same_day="yes")
    listing, shown = _opened(trips, L["href"])
    assert len(shown) == L["trades"] == 60
    assert all(L["from"] <= t.trading_day <= L["to"] and t.closed_same_day for t in shown)
    assert sum(g["net"] for g in listing["groups"]) == L["net"] == 1500
    # Per trade is the exact result over the same trades, rounded once (whole rupees here).
    assert formatting.nearest_rupee(sum(t.net for t in shown) / len(shown)) == L["per"][0]
    assert sum(t.is_win for t in shown) == 30
    assert L["rate"][0] == 50
    # drawn: all four cells open the same-day list
    recent, _ = _home_context()
    html = _render("home/_recently.html", **recent)
    cells = re.findall(r'<a class="hs-lt__cell" href="([^"]+)"', html)
    assert [unescape(c) for c in cells] == [L["rate_href"], L["href"], L["href"], L["href"]]


# ---------- A position held past the day is in none of the last 30 trading days' figures ----------
# 33 weekdays from Mon 05 Jan 2026, D[0]..D[32]. One trade a day, so each prints its own net
# rounded once, half away from zero (scope_map.trade_nets):
#   D[0]           o0 10:00-10:10  -30.40 -> -30   (all time only)
#   D[1]..D[15],   the 30 days with a same-day trade in the window, W[0]..W[29]:
#   D[17]..D[31]   W[even] +50.75 -> +51 (15 wins), W[odd] -20.30 -> -20 (15 losses)
#   D[16]          h1 opened 15:00, closed D[32] 10:00, -632.55 -> -633: held past its day, and
#                  the only trade opened on D[16]
# Same-day trading days: D[0]..D[15], D[17]..D[31] = 31; the last 30 are D[1]..D[31] without D[16].
#   batting average: last 30 15 of 30 = 50; all time 15 of 31 = 48.39 -> 48.4
#   net, last 30: 15 x 51 - 15 x 20 = +465 over 30 trades (exact 456.75; each printed figure adds)
#   per trade, worked exact and rounded once, half away from zero: last 30, 15 x 50.75 -
#   15 x 20.30 = 761.25 - 304.50 = 456.75, / 30 = 15.225 -> +15; all time, 456.75 - 30.40 =
#   426.35, / 31 = 13.753 -> +14. (From the printed net, 465 / 30 = 15.5 rounded again to +16.)
#   trades a day: 1 and 1
# Counting h1 would make the range D[2]..D[31], W[1]..W[29] and h1: 14 x 51 - 15 x 20 - 633 =
# -219 over 30 trades.


def _held_inside():
    D_ = _weekdays(33)
    window = D_[1:16] + D_[17:32]
    trips = [trip("o0", D_[0], "10:00", "10:10", "-30.40")]
    for i, day in enumerate(window):
        trips.append(trip(f"w{i}", day, "10:00", "10:10", "50.75" if i % 2 == 0 else "-20.30"))
    trips.append(held("h1", D_[16], "15:00", D_[32], "10:00", "-632.55"))
    return trips, D_


def test_a_held_position_inside_the_window_is_not_in_the_count_rupees_or_rates():
    R = _recent()
    trips, D_ = _held_inside()
    L = R.lately(trips, SM.trade_nets(trips))
    assert (L["from"], L["to"]) == (D_[1], D_[31])
    assert (L["net"], L["trades"]) == (465, 30)
    assert L["rate"] == (50, D("48.4"), "up")
    assert L["per"] == (15, 14, "up")
    assert L["day"] == (1, 1, None)


def test_the_held_positions_day_is_not_one_of_the_30_trading_days():
    """The 30 days are days with same-day trades, as the KPIs' trading days: D[16] holds only
    h1, so 31 same-day days make the block, and dropping D[0] leaves 30 still."""
    R = _recent()
    trips, D_ = _held_inside()
    assert R.lately(trips, SM.trade_nets(trips))["from"] == D_[1]
    short = [t for t in trips if t.trip_id != "w0"]  # 30 same-day days, h1's day not one of them
    assert R.lately(short, SM.trade_nets(short))["from"] == D_[0]
    shorter = [t for t in short if t.trip_id != "o0"]  # 29 same-day days and h1's
    assert R.lately(shorter, SM.trade_nets(shorter)) is None


def test_the_held_positions_tile_opens_exactly_the_trades_it_counts():
    R = _recent()
    trips, D_ = _held_inside()
    L = R.lately(trips, SM.trade_nets(trips))
    assert L["href"] == L["rate_href"] == TL.range_href(D_[1], D_[31], same_day="yes")
    listing, shown = _opened(trips, L["href"])
    assert "h1" not in {t.trip_id for t in shown}
    assert len(shown) == L["trades"] == 30
    assert sum(g["net"] for g in listing["groups"]) == L["net"] == 465
    assert sum(t.is_win for t in shown) == 15


def test_with_no_held_position_in_the_range_the_tile_opens_the_range_as_it_is():
    R = _recent()
    trips, D_ = _held_inside()
    trips = [t for t in trips if t.trip_id != "h1"]
    L = R.lately(trips, SM.trade_nets(trips))
    assert L["href"] == L["rate_href"] == TL.range_href(D_[1], D_[31])
    assert (L["net"], L["trades"]) == (465, 30)
