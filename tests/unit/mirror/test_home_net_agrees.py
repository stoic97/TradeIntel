"""Home's Net P&L, Scope's whole-period result (the dial's centre) and the charges page's After
charges are one figure, read from one place (``mx.period_result``).

Gate:
1. On one made-up record with calculated charges, and on one with charges from the file, the
   three print the same figure, to the rupee.
2. All three read that figure from one place.

Every record here is made up. Every figure below was worked by hand before the run, never taken
from the program's output. A rupee figure is rounded once, half away from zero, as every rupee
figure is.
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from services.production.api import charges_view as CV
from services.production.api import formatting
from services.production.api import home_groups as HG
from services.production.api import home_progress as HP
from services.production.api import scope_facts as SF
from services.production.charges import waterfall as W
from services.production.mirror import metrics as mx
from tests.helpers.back_in_b1 import trip

D = Decimal

# ---------- Record A: charges calculated from the rate table ----------
# Each trade's net is its gross less its calculated components:
#   02 Mar  a1 09:20-09:30  gross +500.00  charges 20.00 + 12.45 + 3.10 + 4.16 = 39.71  net +460.29
#           a2 10:00-10:10  gross -200.00  charges 20.00 +  4.98 + 1.24 + 3.32 = 29.54  net -229.54
#   03 Mar  a3 09:20-09:30  gross +150.00  charges 20.00 +  3.73 + 4.47        = 28.20  net +121.80
#   04 Mar  a4 09:20-09:30  gross +180.00  charges 20.00 +  4.48 + 4.92        = 29.40  net +150.60
# Before charges 500 - 200 + 150 + 180 = 630.00; charges 39.71 + 29.54 + 28.20 + 29.40 = 126.85;
# after charges 630.00 - 126.85 = 503.15, which is also the nets added up:
#   460.29 - 229.54 + 121.80 + 150.60 = 503.15  -> printed +₹503.
# Each trade cut on its own along its day (the old Home): 02 Mar runs 460.29 -> 460, then 230.75
# -> 230, so the day prints 230; 03 Mar 121; 04 Mar 150: 230 + 121 + 150 = 501, ₹2 short.
CALC = {
    "a1": ("2026-03-02", "09:20", "09:30", "500.00", ("20.00", "12.45", "3.10", "4.16")),
    "a2": ("2026-03-02", "10:00", "10:10", "-200.00", ("20.00", "4.98", "1.24", "3.32")),
    "a3": ("2026-03-03", "09:20", "09:30", "150.00", ("20.00", "3.73", "4.47")),
    "a4": ("2026-03-04", "09:20", "09:30", "180.00", ("20.00", "4.48", "4.92")),
}
PARTS = ("BROKERAGE", "STT", "EXCHANGE", "GST")
NETS_A = {"a1": "460.29", "a2": "-229.54", "a3": "121.80", "a4": "150.60"}
TRIPS_A = [trip(k, day, o, c, NETS_A[k]) for k, (day, o, c, _g, _p) in CALC.items()]
ENTRIES_A = [
    W.TripCharge(
        k,
        day,
        D(gross),
        "calculated",
        dict(
            zip(
                PARTS if len(parts) == 4 else ("BROKERAGE", "STT", "GST"),
                map(D, parts),
                strict=True,
            )
        ),
    )
    for k, (day, _o, _c, gross, parts) in CALC.items()
]

# ---------- Record B: charges from the file (one figure a trade, as his tradebook states) ----------
#   02 Mar  b1  gross +1,000.00  charges 47.35  net +952.65
#   03 Mar  b2  gross   -300.00  charges 21.10  net -321.10
#   04 Mar  b3  gross   +410.00  charges 19.55  net +390.45
#   05 Mar  b4  gross    +75.00  charges 12.20  net  +62.80
# Before charges 1,000 - 300 + 410 + 75 = 1,185.00; charges 47.35 + 21.10 + 19.55 + 12.20 = 100.20;
# after charges 1,185.00 - 100.20 = 1,084.80, the nets added up:
#   952.65 - 321.10 = 631.55; + 390.45 = 1,022.00; + 62.80 = 1,084.80  -> printed +₹1,085
#   (.80 is over half, so the nearer rupee, up).
# Each day cut on its own (the old Home): 952 - 321 + 390 + 62 = 1,083, ₹1 short.
FILE = {
    "b1": ("2026-03-02", "1000.00", "47.35", "952.65"),
    "b2": ("2026-03-03", "-300.00", "21.10", "-321.10"),
    "b3": ("2026-03-04", "410.00", "19.55", "390.45"),
    "b4": ("2026-03-05", "75.00", "12.20", "62.80"),
}
TRIPS_B = [trip(k, day, "09:20", "09:30", net) for k, (day, _g, _f, net) in FILE.items()]
ENTRIES_B = [
    W.TripCharge(k, day, D(gross), "tradebook", {"tradebook": D(fee)})
    for k, (day, gross, fee, _n) in FILE.items()
]

RECORDS = [
    pytest.param(TRIPS_A, ENTRIES_A, "+₹503", id="calculated-charges"),
    pytest.param(TRIPS_B, ENTRIES_B, "+₹1,085", id="charges-from-the-file"),
]


def home_net(trips) -> str:
    return formatting.rupees(HP.kpis(trips)["net"])


def dial_centre(trips, entries) -> str:
    ctx = SF.record_context(trips, W.build(entries, trips))
    return HG.view([], ctx["share"].total, gross=False)["centre"]["figure"]


def after_charges(trips, entries) -> str:
    wf = W.build(entries, trips)
    ctx = SF.record_context(trips, wf)
    return formatting.rupees(CV.view(wf, ctx)["after"])


@pytest.mark.parametrize(("trips", "entries", "printed"), RECORDS)
def test_homes_net_is_the_hand_worked_figure(trips, entries, printed):
    assert home_net(trips) == printed


@pytest.mark.parametrize(("trips", "entries", "printed"), RECORDS)
def test_scopes_whole_period_result_is_the_hand_worked_figure(trips, entries, printed):
    assert dial_centre(trips, entries) == printed


@pytest.mark.parametrize(("trips", "entries", "printed"), RECORDS)
def test_after_charges_is_the_hand_worked_figure(trips, entries, printed):
    assert after_charges(trips, entries) == printed


@pytest.mark.parametrize(("trips", "entries", "printed"), RECORDS)
def test_homes_chart_ends_on_its_net(trips, entries, printed):
    view = HP.candles(trips, None, None, "d", calculated=True)
    assert view["enough"]
    assert formatting.rupees(view["run"].candles["day"][-1].close) == printed


@pytest.mark.parametrize(("trips", "entries", "printed"), RECORDS)
def test_all_three_read_one_place(monkeypatch, trips, entries, printed):
    """Gate 2: move the one place and all three move with it."""
    marked = D("7777.77")
    monkeypatch.setattr(mx, "period_result", lambda nets: marked, raising=False)
    assert HP.kpis(trips)["net"] == marked
    assert SF.record_context(trips, W.build(entries, trips))["share"].total == marked
    assert W.build(entries, trips).after == marked


def test_the_one_place_adds_every_net_exactly():
    # 460.29 - 229.54 + 121.80 + 150.60 = 503.15, exact, no rupee cut yet.
    assert mx.period_result(D(n) for n in NETS_A.values()) == D("503.15")


def _held(tid, day, next_day, net):
    """A trade opened on ``day`` at 10:00 and closed on ``next_day`` at 10:00: held past the day."""
    from dataclasses import replace

    t = trip(tid, day, "10:00", "10:00", net)
    leave = t.entry_ts.replace(day=int(next_day[8:]))
    return replace(t, exit_ts=leave, holding_seconds=int((leave - t.entry_ts).total_seconds()))


def test_a_record_of_only_held_positions_has_its_result_in_the_dial():
    # Two positions, each held overnight, so no trade closed the same day:
    #   +250.40 - 90.15 = 160.25 -> printed +₹160 on Home and in the dial (not ₹0).
    trips = [_held("h1", "2026-03-02", "2026-03-03", "250.40")]
    trips.append(_held("h2", "2026-03-04", "2026-03-05", "-90.15"))
    assert not mx.same_day_trips(trips)
    assert home_net(trips) == dial_centre(trips, []) == "+₹160"
