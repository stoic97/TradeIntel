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
    trips, row = _math_row()
    e = ENTRY["winner-gap"]
    assert FR.work(e.formula, _same_rows(trips)) == D("1826.50") / 17 - D("100.25")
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
        "median-hold-winners", "median-hold-losers", "winners", "losers", "level-trades",
        "held-past-day-trades", "held-past-day-net", "same-day-trades", "same-day-net",
        "cost-drag",
    }  # fmt: skip
    assert set(ENTRY) == worked


def test_a_held_position_moves_none_of_the_section_8_figures():
    # Counted, h0 would be an 18th winner: 18 / 31 = 58.06, "58 of 100", not "57 of 100".
    trips, row = _math_row()
    assert row.wins == 17 and row.losses == 13 and row.scratches == 1
    assert not mx.same_day_trips([t for t in trips if t.trip_id == "h0"])
