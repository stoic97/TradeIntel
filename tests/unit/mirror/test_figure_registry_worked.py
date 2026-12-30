"""Each registry entry's formula, worked by hand over a made-up record, is the figure the page prints.

Gate 4. Every record here is made up. Every figure was worked by hand, in the comments, before the
run, and never taken from the program's output. Each test checks three things agree: the hand
arithmetic, the registry's formula worked over the rows (``figure_registry.work``), and the
figure as the page writes it. A rupee figure is rounded once, half away from zero.
"""

from __future__ import annotations

from dataclasses import replace
from decimal import Decimal

import pytest

from services.production.api import charges_view as CV
from services.production.api import formatting
from services.production.api import home_groups as HG
from services.production.api import home_numbers as HN
from services.production.api import home_progress as HP
from services.production.api import home_recent as HR
from services.production.api import numbers as N
from services.production.api import scope_facts as SF
from services.production.api import scope_map as SM
from services.production.charges import waterfall as W
from services.production.mirror import figure_registry as FR
from services.production.mirror import metrics as mx
from tests.helpers.back_in_b1 import trip

D = Decimal
ENTRY = {e.key: e for e in FR.ENTRIES}


def _held(tid, day, opened, next_day, closed, net):
    """Opened on ``day``, closed on ``next_day``: held past the day."""
    t = trip(tid, day, opened, opened, net)
    leave = trip(tid, next_day, closed, closed, net).exit_ts
    return replace(t, exit_ts=leave, holding_seconds=int((leave - t.entry_ts).total_seconds()))


# ---------- Record R: money figures, charges from his file ----------
#            opened            closed            gross     charges    net
#   r1  02 Mar 09:20     02 Mar 09:30     +600.00     40.25    +559.75
#   r2  02 Mar 10:00     02 Mar 10:15     -250.00     30.25    -280.25
#   r3  02 Mar 11:00     02 Mar 11:05     +120.00     20.00    +100.00
#   r4  03 Mar 09:20     03 Mar 09:40     -400.00     35.50    -435.50
#   r5  03 Mar 10:00     03 Mar 10:20      +80.00     19.75     +60.25
#   h1  01 Mar 14:00     02 Mar 09:10     +300.00     25.50    +274.50   held past the day
#   r6  05 Mar 09:20     05 Mar 09:30      +50.00     50.25      -0.25
# Gross:   600 - 250 = 350; + 120 = 470; - 400 = 70; + 80 = 150; + 300 = 450; + 50 = 500.00.
# Charges: 40.25 + 30.25 = 70.50; + 20.00 = 90.50; + 35.50 = 126.00; + 19.75 = 145.75;
#          + 25.50 = 171.25; + 50.25 = 221.50.
# Net:     500.00 - 221.50 = 278.50, and the nets added: 559.75 - 280.25 = 279.50; + 100.00 =
#          379.50; - 435.50 = -56.00; + 60.25 = 4.25; + 274.50 = 278.75; - 0.25 = 278.50.
R = {
    "r1": ("2026-03-02", "09:20", "09:30", "600.00", "40.25"),
    "r2": ("2026-03-02", "10:00", "10:15", "-250.00", "30.25"),
    "r3": ("2026-03-02", "11:00", "11:05", "120.00", "20.00"),
    "r4": ("2026-03-03", "09:20", "09:40", "-400.00", "35.50"),
    "r5": ("2026-03-03", "10:00", "10:20", "80.00", "19.75"),
    "r6": ("2026-03-05", "09:20", "09:30", "50.00", "50.25"),
}


def _record_r():
    trips = [
        replace(trip(k, day, o, c, D(g) - D(f)), gross=D(g)) for k, (day, o, c, g, f) in R.items()
    ]
    held = _held("h1", "2026-03-01", "14:00", "2026-03-02", "09:10", "274.50")
    trips.append(replace(held, gross=D("300.00")))
    fees = {k: v[4] for k, v in R.items()} | {"h1": "25.50"}
    entries = [
        W.TripCharge(
            t.trip_id, t.trading_day, t.gross, "tradebook", {"tradebook": D(fees[t.trip_id])}
        )
        for t in trips
    ]
    return trips, entries


def _rows(trips, printed=None):
    """The fields the formulas read, one row a trade, in the order the trades closed."""
    out = []
    for t in sorted(trips, key=lambda t: (t.exit_ts, t.trip_id)):
        gross = t.gross if t.gross is not None else t.net
        row = {"net": t.net, "gross": gross, "charges": gross - t.net}
        row["same_day"] = t.closed_same_day
        row["hold_seconds"] = D(t.holding_seconds)
        if printed is not None:
            row["net_printed"] = printed[t.trip_id]
        out.append(row)
    return out


def test_net_pnl():
    # Sum($net, 0) over every closed trade = 278.50 (above), rounded once, half away from zero:
    # .50 is half way, so away from zero: +₹279.
    trips, entries = _record_r()
    e = ENTRY["net-pnl"]
    assert FR.work(e.formula, _rows(trips)) == D("278.50")
    wf = W.build(entries, trips)
    ctx = SF.record_context(trips, wf)
    assert formatting.rupees(HP.kpis(trips)["net"]) == "+₹279"  # Home's KPI
    assert HG.view([], ctx["share"].total, gross=False)["centre"]["figure"] == "+₹279"  # dial
    assert formatting.rupees(CV.view(wf, ctx)["after"]) == "+₹279"  # After charges
    tiles = HN.numbers(trips, SM.trade_nets(trips), wf, False)
    net_tile = next(t for t in tiles["general"] if t["label"] == "Net P&L")
    assert formatting.rupees(net_tile["fig"].value) == "+₹279"  # Home's tile


def test_before_charges():
    # Sum($gross, 0) over every closed trade = 500.00 (above), rounded once: +₹500.
    trips, entries = _record_r()
    e = ENTRY["before-charges"]
    assert FR.work(e.formula, _rows(trips)) == D("500.00")
    wf = W.build(entries, trips)
    assert formatting.rupees(CV.view(wf, SF.record_context(trips, wf))["before"]) == "+₹500"


def test_charges_on_the_charges_page():
    # Before charges as printed less After charges as printed: 500 - 279 = 221. The exact charges
    # are 221.50, but the page's lines add up to its two ends, so the charges are their difference.
    trips, entries = _record_r()
    e = ENTRY["charges"]
    assert FR.work(e.formula, _rows(trips)) == D(221)
    wf = W.build(entries, trips)
    view = CV.view(wf, SF.record_context(trips, wf))
    assert formatting.rupees(view["total"], signed=False) == "₹221"


def test_charges_on_homes_money_line():
    # The charges page's rule (1490: one place): Sum($gross, 0) = 500.00, rounded 500; Sum($net,
    # 0) = 278.50, rounded half away from zero 279; 500 - 279 = ₹221, the charges page's ₹221
    # (above). Rounding Sum($charges, 0) = 221.50 alone would print ₹222, a rupee off the page.
    # Beside the Net P&L as printed, +₹279: "Charges took ₹221 of your +₹279 result".
    trips, entries = _record_r()
    e = ENTRY["money-line-charges"]
    assert FR.work(e.formula, _rows(trips)) == D(221)
    line = HN.money_line(trips, W.build(entries, trips))
    assert formatting.rupees(line["charges"], signed=False) == "₹221"
    assert formatting.rupees(line["net"]) == "+₹279"


# ---------- Record R: where the money came from (section 1), and the cost drag (15) ----------
# Held past the day: h1 alone, 1 position, +274.50, rounded once, half away from zero: +₹275.
# Closed the same day: r1 to r6, 6 trades; 559.75 - 280.25 = 279.50; + 100.00 = 379.50;
#   - 435.50 = -56.00; + 60.25 = 4.25; - 0.25 = +4.00: +₹4. The two add to the whole result,
#   274.50 + 4.00 = 278.50 (above).
# Cost drag: charges 221.50 for every ₹100 of the result before charges, 500.00:
#   221.50 / 500.00 = 0.443, x 100 = 44.30, written to the paisa: ₹44.30.
def _record_r_facts():
    trips, entries = _record_r()
    wf = W.build(entries, trips)
    return trips, wf, SF.record_context(trips, wf)


def test_held_past_the_day():
    trips, _wf, ctx = _record_r_facts()
    assert FR.work(ENTRY["held-past-day-trades"].formula, _rows(trips)) == 1
    assert FR.work(ENTRY["held-past-day-net"].formula, _rows(trips)) == D("274.50")
    held = ctx["held_past_day"]
    assert formatting.count(held.count) == "1"
    assert formatting.rupees(held.net) == "+₹275"


def test_closed_the_same_day():
    trips, _wf, ctx = _record_r_facts()
    assert FR.work(ENTRY["same-day-trades"].formula, _rows(trips)) == 6
    assert FR.work(ENTRY["same-day-net"].formula, _rows(trips)) == D("4.00")
    found = ctx["money_found"]
    assert formatting.count(found.same_day_count) == "6"
    assert formatting.rupees(found.same_day_net) == "+₹4"


def test_cost_drag():
    trips, wf, ctx = _record_r_facts()
    assert FR.work(ENTRY["cost-drag"].formula, _rows(trips)) == D("44.30")
    assert formatting.price(CV.view(wf, ctx)["drag"]) == "44.30"


# ---------- Per trade: rounded once from the exact result, never from the printed one ----------
#   P1: +1.00 + 0.50 + 0.40 = 1.90 over 3 trades = 0.6333..., the nearer rupee: +₹1.
#       (The printed result, ₹2, over 3 = 0.67 also gives 1; cut first, ₹1 over 3 = 0.33 gave ₹0.)
#   P2: +1.50 + 1.00 = 2.50 over 2 trades = 1.25, the nearer rupee: +₹1.
#       (The printed result, ₹3, over 2 = 1.50 would round to ₹2: rounded twice.)
@pytest.mark.parametrize(
    ("nets", "exact", "printed"),
    [
        (("1.00", "0.50", "0.40"), D("1.90") / 3, "+₹1"),
        (("1.50", "1.00"), D("1.25"), "+₹1"),
    ],
    ids=["P1", "P2"],
)
def test_per_trade(nets, exact, printed):
    trips = [trip(f"p{i}", f"2026-03-0{i + 1}", "09:20", "09:30", n) for i, n in enumerate(nets)]
    e = ENTRY["per-trade"]
    assert FR.work(e.formula, _rows(trips)) == exact
    tiles = HN.numbers(trips, SM.trade_nets(trips), W.build([], trips), True)
    tile = next(t for t in tiles["performance"] if t["label"] == "Per trade")
    assert formatting.rupees(tile["fig"].value) == printed


# ---------- Your days by how many trades you took: same-day trades only ----------
# Same-day trades by the day they closed (h1 was held past the day, so it is in no group):
#   02 Mar r1 r2 r3 = 3 trades; 03 Mar r4 r5 = 2; 05 Mar r6 = 1.
# Counts in order 1, 2, 3; n = 3: the cut points are the counts a third and two thirds of the
# way up, counts[ceil(3/3) - 1] = counts[0] = 1 and counts[ceil(6/3) - 1] = counts[1] = 2, so
# three groups: 1 trade (05 Mar), 2 trades (03 Mar), 3 or more trades (02 Mar).
# Each trade as its day prints it, the step between its day's running result before and after
# it, each rounded once, half away from zero:
#   02 Mar: 559.75 -> 560; 279.50 -> 280; 379.50 -> 380. r1 560, r2 280 - 560 = -280, r3 100.
#   03 Mar: -435.50 -> -436; -375.25 -> -375. r4 -436, r5 -375 - (-436) = +61.
#   05 Mar: -0.25 -> 0. r6 0.
#   01 Mar (h1's day): 274.50 -> 275.
# The groups: 3 or more = 560 - 280 + 100 = +380; 2 trades = -436 + 61 = -375; 1 trade = 0.
# With h1 counted on the day it closed, 02 Mar would have had 4 trades and the busiest group
# +380 + 275 = +655.
def test_busiest_days():
    trips, _entries = _record_r()
    printed = SM.trade_nets(trips)
    assert [printed[k] for k in ("r1", "r2", "r3", "r4", "r5", "r6", "h1")] == [
        560,
        -280,
        100,
        -436,
        61,
        0,
        275,
    ]
    same = [t for t in trips if t.closed_same_day]
    e = ENTRY["day-trades-group"]
    busiest = {"r1", "r2", "r3"}
    rows = [
        dict(row, in_group=t.trip_id in busiest)
        for t, row in zip(
            sorted(same, key=lambda t: (t.exit_ts, t.trip_id)), _rows(same, printed), strict=True
        )
    ]
    assert FR.work(e.formula, rows) == D(380)
    thirds = N.day_trades(trips, printed)["thirds"]
    assert [(g["days"], g["trades"], g["net"]) for g in thirds] == [
        (1, 1, D(0)),
        (1, 2, D(-375)),
        (1, 3, D(380)),
    ]
    assert formatting.rupees(thirds[-1]["net"]) == "+₹380"


# ---------- Record S: the math of your trading (section 8), same-day trades only ----------
# 17 winners of +100.25 (each held 10 minutes), 13 losers of -140.50 (each held 15 minutes), one
# level trade, and one winner of +500.00 held past the day, which none of these figures counts.
#   Winners 17, losers 13: 30 decided, the minimum, so the book has its figures.
#   You win: 17 / 30 = 0.56666... x 100 = 56.67, to one decimal 56.7, written "57 of 100".
#   Average winner 100.25; average loser 140.50.
#   Break even at: 140.50 / (100.25 + 140.50) = 140.50 / 240.75 = 0.583593... x 100 = 58.36,
#     to one decimal 58.4, written "58 of 100".
#   Average winner needed: 140.50 x 13 / 17 = 1,826.50 / 17 = 107.441...: ₹107.
#   Bigger by: 107.441 - 100.25 = 7.191...: +₹7.
#   More winners: 0.583593 x 30 - 17 = 17.5078 - 17 = 0.5078, to the nearest trade 1 (never
#     below one): 1. Winners made 17 x 100.25 = 1,704.25, less than losers' 13 x 140.50 =
#     1,826.50, so the book is short and the figure is said.
#   Average and median winner 100.25: ₹100. Average and median loser 140.50: half way, ₹141.
#   Median hold: winners 600 s = 10 min; losers 900 s = 15 min.
def _record_s():
    trips = []
    for i in range(17):
        trips.append(trip(f"w{i}", f"2026-01-{i + 1:02d}", "09:20", "09:30", "100.25"))
    for i in range(13):
        trips.append(trip(f"l{i}", f"2026-02-{i + 1:02d}", "09:20", "09:35", "-140.50"))
    trips.append(trip("z0", "2026-03-02", "09:20", "09:25", "0"))
    trips.append(_held("h0", "2026-03-03", "14:00", "2026-03-04", "10:00", "500.00"))
    return trips


def _math_row():
    trips = _record_s()
    ctx = SF.record_context(trips, W.build([], trips))
    (book,) = ctx["book_math"]
    return trips, book.whole


def _same_rows(trips):
    return _rows([t for t in trips if t.closed_same_day])


def test_win_rate():
    trips, row = _math_row()
    e = ENTRY["win-rate"]
    assert FR.work(e.formula, _same_rows(trips)) == D(17) / D(30) * 100
    assert formatting.out_of_a_hundred_beside(row.win_percent, row.break_even_percent) == (
        "57 of 100"
    )


def test_break_even_win_rate():
    trips, row = _math_row()
    e = ENTRY["break-even"]
    assert FR.work(e.formula, _same_rows(trips)) == D("140.50") / D("240.75") * 100
    assert formatting.out_of_a_hundred_beside(row.break_even_percent, row.win_percent) == (
        "58 of 100"
    )


def test_average_winner_needed():
    trips, row = _math_row()
    e = ENTRY["winner-needed"]
    assert FR.work(e.formula, _same_rows(trips)) == D("1826.50") / 17
    assert formatting.rupees(row.winner_needed, signed=False) == "₹107"


def test_bigger_winner_by():
    # The difference of the two figures printed beside it: ₹107 needed less ₹100 his = +₹7.
    # (Worked exact, 107.441 - 100.25 = 7.191 also rounds to 7: record Q2 below is where they
    # part.)
    trips, row = _math_row()
    e = ENTRY["winner-gap"]
    assert FR.work(e.formula, _same_rows(trips)) == D(7)
    assert formatting.rupees(row.winner_gap) == "+₹7"


def test_more_winners():
    trips, row = _math_row()
    e = ENTRY["more-winners"]
    assert FR.work(e.formula, _same_rows(trips)) == 1
    assert formatting.count(row.more_winners) == "1"


@pytest.mark.parametrize(
    ("key", "field", "exact", "printed"),
    [
        ("average-winner", "average_winner", D("100.25"), "₹100"),
        ("average-loser", "average_loser", D("140.50"), "₹141"),
        ("median-winner", "median_winner", D("100.25"), "₹100"),
        ("median-loser", "median_loser", D("140.50"), "₹141"),
    ],
)
def test_winners_and_losers_sizes(key, field, exact, printed):
    trips, row = _math_row()
    assert FR.work(ENTRY[key].formula, _same_rows(trips)) == exact
    assert formatting.rupees(getattr(row, field), signed=False) == printed


@pytest.mark.parametrize(
    ("key", "field", "exact", "printed"),
    [
        ("median-hold-winners", "winners_median_seconds", D(600), "10"),
        ("median-hold-losers", "losers_median_seconds", D(900), "15"),
    ],
)
def test_median_hold(key, field, exact, printed):
    trips, row = _math_row()
    assert FR.work(ENTRY[key].formula, _same_rows(trips)) == exact
    assert formatting.minutes(getattr(row, field)) == printed


@pytest.mark.parametrize(
    ("key", "field", "exact"),
    [("winners", "wins", 17), ("losers", "losses", 13), ("level-trades", "scratches", 1)],
)
def test_winners_losers_and_level_trades(key, field, exact):
    # Record S's same-day trades: 17 above zero, 13 below, 1 at zero (h0 is held, in none).
    trips = _record_s()
    strike = SF.record_context(trips, W.build([], trips))["strike"]
    assert FR.work(ENTRY[key].formula, _same_rows(trips)) == exact
    assert formatting.count(getattr(strike, field)) == str(exact)


def test_every_entry_is_worked_here():
    worked = {
        "net-pnl", "before-charges", "charges", "money-line-charges", "per-trade",
        "day-trades-group", "win-rate", "break-even", "winner-needed", "winner-gap",
        "more-winners", "average-winner", "average-loser", "median-winner", "median-loser",
        "median-hold-winners", "median-hold-losers",
        "total-trades", "volume", "trading-days", "gross-pnl", "charges-tile", "best-trade",
        "worst-trade", "biggest-drop", "win-loss-ratio", "average-loss", "profit-factor",
        "in-out-average", "longest-losing-run", "recent-per-trade",
        "winners", "losers", "level-trades", "held-past-day-trades", "held-past-day-net",
        "same-day-trades", "same-day-net", "cost-drag",
    }  # fmt: skip
    assert set(ENTRY) == worked


def test_a_held_position_moves_none_of_the_section_8_figures():
    # Counted, h0 would be an 18th winner: 18 / 31 = 58.06, "58 of 100", not "57 of 100".
    trips, row = _math_row()
    assert row.wins == 17 and row.losses == 13 and row.scratches == 1
    assert not mx.same_day_trips([t for t in trips if t.trip_id == "h0"])


# ---------- Rates: rounded once, from the exact rate ----------
# Record Q1, same-day trades: 11 winners of +100.00 and 20 losers of -129.70, 31 decided.
#   You win: 11 / 31 = 0.354838... x 100 = 35.48, the whole number half away from zero: 35.
#     (To one decimal first, 35.5, then whole: 36. Rounded twice.)
#   Break even at: 129.70 / (100.00 + 129.70) = 129.70 / 229.70 = 0.564649... x 100 = 56.46,
#     the whole number: 56. (To one decimal first, 56.5, then whole: 57.)
def _record_q(winner: str, loser: str):
    trips = [trip(f"w{i}", f"2026-01-{i + 1:02d}", "09:20", "09:30", winner) for i in range(11)]
    trips += [trip(f"l{i}", f"2026-02-{i + 1:02d}", "09:20", "09:35", loser) for i in range(20)]
    return trips


def _row_of(trips):
    ctx = SF.record_context(trips, W.build([], trips))
    (book,) = ctx["book_math"]
    return book.whole


def test_win_rate_rounds_once_from_the_exact_rate():
    trips = _record_q("100.00", "-129.70")
    assert FR.work(ENTRY["win-rate"].formula, _rows(trips)) == D(11) / D(31) * 100
    row = _row_of(trips)
    assert formatting.out_of_a_hundred_beside(row.win_percent, row.break_even_percent) == (
        "35 of 100"
    )
    k = HP.kpis(trips)
    assert formatting.out_of_a_hundred_beside(k["strike"], k["even"]) == "35 of 100"  # Home KPI
    tiles = HN.numbers(trips, SM.trade_nets(trips), W.build([], trips), True)
    bat = next(t for t in tiles["performance"] if t["label"] == "Batting average")
    assert formatting.out_of_a_hundred_beside(bat["fig"].value, bat["fig"].beside) == "35 of 100"


def test_break_even_rounds_once_from_the_exact_rate():
    trips = _record_q("100.00", "-129.70")
    want = D("129.70") / D("229.70") * 100
    assert FR.work(ENTRY["break-even"].formula, _rows(trips)) == want
    row = _row_of(trips)
    assert formatting.out_of_a_hundred_beside(row.break_even_percent, row.win_percent) == (
        "56 of 100"
    )
    assert formatting.out_of_a_hundred(row.break_even_percent) == "56 of 100"


def test_a_rate_keeps_its_one_decimal_figure():
    # Where a rate is written to one decimal (two rates beside each other that would print the
    # same whole number), it is that decimal of the exact rate: 35.48 to 35.5, 56.46 to 56.5.
    row = _row_of(_record_q("100.00", "-129.70"))
    assert str(row.win_percent) == "35.5" and str(row.break_even_percent) == "56.5"


# ---------- Or a bigger winner by: the difference of the two figures beside it ----------
# Record Q2, same-day trades: 11 winners of +100.60 and 20 losers of -129.47.
#   Average winner needed: 129.47 x 20 / 11 = 2,589.40 / 11 = 235.40: ₹235.
#   His average winner: 100.60: ₹101.
#   Bigger by: 235 - 101 = +₹134, so the sentence's three figures agree. (Worked on its own,
#   235.40 - 100.60 = 134.80 would print +₹135.)
def test_bigger_winner_by_is_the_difference_of_the_two_printed_figures():
    trips = _record_q("100.60", "-129.47")
    assert FR.work(ENTRY["winner-gap"].formula, _rows(trips)) == D(134)
    row = _row_of(trips)
    assert formatting.rupees(row.winner_needed, signed=False) == "₹235"
    assert formatting.rupees(row.average_winner, signed=False) == "₹101"
    assert formatting.rupees(row.winner_gap) == "+₹134"


# ---------- Home's Know your numbers: the tiles of record R ----------
# Record R (above), every closed trade, each as its day prints it (test_busiest_days):
#   h1 +275, r1 +560, r2 -280, r3 +100, r4 -436, r5 +61, r6 0; in the order they closed:
#   h1 (02 Mar 09:10), r1, r2, r3, r4, r5, r6.
#   Total trades: 7. Trading days, the days they were opened on: 01, 02, 03 and 05 Mar: 4.
#   Volume: 7 option trades of 1 lot each: 7 lots.
#   Gross P&L and Charges take the charges page's rule: Before charges 500.00, printed 500;
#     After charges 278.50, printed +₹279 (half away from zero); the charges 500 - 279 = 221.
#     Gross P&L: Net P&L as printed plus the charges, 279 + 221 = +₹500, the page's Before
#     charges. Charges: 279 - 500 = -₹221. (Rounding 221.50 alone would give -₹222 and +₹501.)
#   Best trade: r1, +₹560. Worst trade: r4, -₹436.
#   Biggest drop: the running result, each trade as printed: 275, 835, 555, 655, 219, 280, 280.
#     The high is 835 (after r1); the lowest after it is 219 (after r4): 835 - 219 = 616, -₹616.
#   Profit factor: won 274.50 + 559.75 + 100.00 + 60.25 = 994.50; lost 280.25 + 435.50 + 0.25 =
#     716.00; 994.50 / 716.00 = 1.38896..., to two decimals half away from zero: 1.39.
#   In/out average: holds 300, 600, 600, 900, 1,200, 1,200 and 69,000 s (h1, 19 h 10 min); the
#     middle of 7 is the 4th: 900 s, "15 min".
def _home_rows(trips, printed):
    """The fields the Home tiles' formulas read, one row a trade, in the order they closed."""
    seen_days: set[str] = set()
    by_entry = sorted(trips, key=lambda t: (t.entry_ts, t.trip_id))
    run, runs = 0, {}
    for t in by_entry:
        run = run + 1 if t.is_loss else 0
        runs[t.trip_id] = run
    out = []
    for t, row in zip(
        sorted(trips, key=lambda t: (t.exit_ts, t.trip_id)), _rows(trips, printed), strict=True
    ):
        lots = mx.in_lots(t)
        row |= {
            "in_lots": lots,
            "lots": D(t.lots if lots else 0),
            "units": D(t.units or 0),
            "first_of_day": t.trading_day not in seen_days,
            "loss_run": D(runs[t.trip_id]),
        }
        seen_days.add(t.trading_day)
        out.append(row)
    return out


def _tile(trips, label, wf=None):
    nums = HN.numbers(trips, SM.trade_nets(trips), wf or W.build([], trips), True)
    return next(t for t in nums["general"] + nums["performance"] if t["label"] == label)


@pytest.mark.parametrize(
    ("key", "label", "exact", "printed"),
    [
        ("total-trades", "Total trades", D(7), "7"),
        ("trading-days", "Trading days", D(4), "4"),
        ("volume", "Volume", D(7), "7"),
    ],
)
def test_homes_counts(key, label, exact, printed):
    trips, entries = _record_r()
    rows = _home_rows(trips, SM.trade_nets(trips))
    assert FR.work(ENTRY[key].formula, rows) == exact
    assert formatting.count(_tile(trips, label, W.build(entries, trips))["fig"].value) == printed


@pytest.mark.parametrize(
    ("key", "label", "exact", "printed"),
    [
        ("gross-pnl", "Gross P&L", D(500), "+₹500"),
        ("charges-tile", "Charges", D(-221), "−₹221"),
        ("best-trade", "Best trade", D(560), "+₹560"),
        ("worst-trade", "Worst trade", D(-436), "−₹436"),
        ("biggest-drop", "Biggest drop", D(-616), "−₹616"),
    ],
)
def test_homes_money_tiles(key, label, exact, printed):
    trips, entries = _record_r()
    rows = _home_rows(trips, SM.trade_nets(trips))
    assert FR.work(ENTRY[key].formula, rows) == exact
    assert formatting.rupees(_tile(trips, label, W.build(entries, trips))["fig"].value) == printed


def test_profit_factor():
    trips, entries = _record_r()
    rows = _home_rows(trips, SM.trade_nets(trips))
    assert FR.work(ENTRY["profit-factor"].formula, rows) == D("994.50") / D("716.00")
    assert str(_tile(trips, "Profit factor", W.build(entries, trips))["fig"].value) == "1.39"


# In/out average is the median, as every other median hold is worked: the middle of the holds,
# or half way between the middle two. Record I: two trades held 600 s and 1,260 s; the middle is
# (600 + 1,260) / 2 = 930 s, 15.5 minutes, written in whole minutes cut toward zero: "15 min".
# (The lower of the middle two, 600 s, would read "10 min".)
@pytest.mark.parametrize(
    ("trips", "exact", "printed"),
    [
        (None, D(900), "15 min"),
        (
            [
                trip("i1", "2026-03-02", "09:20", "09:30", "50"),
                trip("i2", "2026-03-03", "09:20", "09:41", "-20"),
            ],
            D(930),
            "15 min",
        ),
    ],
    ids=["R", "I"],
)
def test_in_out_average(trips, exact, printed):
    trips = trips or _record_r()[0]
    rows = _home_rows(trips, SM.trade_nets(trips))
    assert FR.work(ENTRY["in-out-average"].formula, rows) == exact
    assert formatting.hold(_tile(trips, "In/out average")["fig"].value) == printed


# ---------- Home's same-day tiles: record K ----------
#            opened            closed            net
#   k1  02 Mar 09:20     02 Mar 09:30     +300.40
#   k2  02 Mar 10:00     02 Mar 10:20     -120.30
#   k3  02 Mar 11:00     02 Mar 11:10      -80.20
#   hk  02 Mar 14:00     03 Mar 09:15     -500.00   held past the day: in none of these
#   k4  03 Mar 09:20     03 Mar 09:50      -50.10
#   k5  03 Mar 10:00     03 Mar 10:05     +150.60
# Same-day winners k1, k5: (300.40 + 150.60) / 2 = 451.00 / 2 = 225.50.
# Same-day losers k2, k3, k4: (120.30 + 80.20 + 50.10) / 3 = 250.60 / 3 = 83.5333...
#   Win/loss ratio: 225.50 / 83.5333 = 676.50 / 250.60 = 2.69952..., to one decimal half away
#     from zero: 2.7. (With hk: 225.50 / (750.60 / 4) = 1.20.)
#   Average loss: -83.5333..., half away from zero: -₹84.
#   Longest losing run, in the order they were opened: k1 W, k2 L, k3 L, k4 L, k5 W: 3. (With hk,
#     opened between k3 and k4: k2 k3 hk k4, 4.)
def _record_k():
    trips = [
        trip("k1", "2026-03-02", "09:20", "09:30", "300.40"),
        trip("k2", "2026-03-02", "10:00", "10:20", "-120.30"),
        trip("k3", "2026-03-02", "11:00", "11:10", "-80.20"),
        trip("k4", "2026-03-03", "09:20", "09:50", "-50.10"),
        trip("k5", "2026-03-03", "10:00", "10:05", "150.60"),
    ]
    return [*trips, _held("hk", "2026-03-02", "14:00", "2026-03-03", "09:15", "-500.00")]


def _same_home_rows(trips):
    same = [t for t in trips if t.closed_same_day]
    return _home_rows(same, SM.trade_nets(same))


def test_win_loss_ratio():
    trips = _record_k()
    assert FR.work(ENTRY["win-loss-ratio"].formula, _same_home_rows(trips)) == D("225.50") / (
        D("250.60") / 3
    )
    assert str(_tile(trips, "Win/loss ratio")["fig"].value) == "2.7"


def test_average_loss():
    trips = _record_k()
    assert FR.work(ENTRY["average-loss"].formula, _same_home_rows(trips)) == D("-250.60") / 3
    assert formatting.rupees(_tile(trips, "Average loss")["fig"].value) == "−₹84"


def test_longest_losing_run():
    trips = _record_k()
    assert FR.work(ENTRY["longest-losing-run"].formula, _same_home_rows(trips)) == D(3)
    assert formatting.count(_tile(trips, "Longest losing run")["fig"].value) == "3"


# ---------- Home's last 30 trading days: Per trade, rounded once ----------
# Record P: 31 days, 1 to 31 Jan, each with two same-day trades of +0.30.
#   Each day prints its trades as the steps of its running result: 0.30 to ₹0, 0.60 to ₹1, so
#   the two trades print 0 and +1.
#   The last 30 days (2 to 31 Jan): 60 trades, 60 x 0.30 = 18.00 exact; 18.00 / 60 = 0.30: ₹0.
#   All time: 62 trades, 18.60 / 62 = 0.30: ₹0.
#   (From the printed trades it was 30 / 60 = 0.50 and 31 / 62 = 0.50, each then rounded again
#   to +₹1: rounded twice.)
def _record_p():
    out = []
    for i in range(31):
        day = f"2026-01-{i + 1:02d}"
        out += [
            trip(f"p{i}a", day, "09:20", "09:30", "0.30"),
            trip(f"p{i}b", day, "10:00", "10:10", "0.30"),
        ]
    return out


@pytest.mark.parametrize(("first", "exact"), [("2026-01-02", D("0.30")), ("2026-01-01", D("0.30"))])
def test_recent_per_trade(first, exact):
    trips = _record_p()
    rows = [
        dict(row, in_days=t.trading_day >= first)
        for t, row in zip(
            sorted(trips, key=lambda t: (t.exit_ts, t.trip_id)), _rows(trips), strict=True
        )
    ]
    assert FR.work(ENTRY["recent-per-trade"].formula, rows) == exact
    lately = HR.lately(trips, SM.trade_nets(trips))
    assert [formatting.rupees(v) for v in lately["per"][:2]] == ["₹0", "₹0"]
