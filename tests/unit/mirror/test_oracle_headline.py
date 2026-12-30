"""The oracle for the headline figures: a second, plain calculation of what Scope prints first.

``tests/oracle/headline.py`` works the figures out from closed trades (entry, exit, gross,
charges) in plain Python with ``Decimal`` and ``Fraction``. It reads definitions_v1.md and
imports nothing from ``services``. Three things are held here:

1. the oracle equals the arithmetic written out by hand in ``tests/fixtures/oracle``;
2. production equals the oracle: the whole-record rupee figures (gross, charges, net, best and
   worst trade) as Home's tiles print them, to the rupee, half away from zero, and the trade and
   trading-day counts, all read from Home's own producer (``home_numbers.numbers``); the rest to
   the paisa, a made-money rate and the break-even rate to the tenth. Not compared, for want of
   a producer that returns them on their own: the same-day gross and charges;
3. the oracle imports no production code, and no shared helper.

A disagreement in (2) is a finding. It is raised, never made to go away by loosening a case.
"""

from __future__ import annotations

import ast
import json
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

import pytest

from services.production.api import home_numbers as hn
from services.production.api import scope_map as sm
from services.production.charges import waterfall as W
from services.production.mirror import metrics as mx
from tests.oracle import headline

CASES = json.loads(Path("tests/fixtures/oracle/headline_cases.json").read_text(encoding="utf-8"))
NAMES = list(CASES["cases"])
PAISA = Decimal("0.01")
TENTH = Decimal("0.1")


def _paisa(value) -> str | None:
    return None if value is None else str(Decimal(value).quantize(PAISA, ROUND_HALF_UP))


def _tenth(value) -> str | None:
    return None if value is None else str(Decimal(value).quantize(TENTH, ROUND_HALF_UP))


def _trips(trades: list[dict]) -> list[mx.Trip]:
    rows = []
    for t in trades:
        entry, exit_ = datetime.fromisoformat(t["entry"]), datetime.fromisoformat(t["exit"])
        gross, charges = Decimal(t["gross"]), Decimal(t["charges"])
        rows.append(
            {
                "trip_id": t["id"],
                "symbol": "TEST",
                "trading_day": entry.date().isoformat(),
                "entry_ts": t["entry"],
                "exit_ts": t["exit"],
                "holding_seconds": int((exit_ - entry).total_seconds()),
                "net": str(gross - charges),
                "gross": str(gross),
                "lots": 1,
                "risk_unit_source": "unavailable",
            }
        )
    return mx.load_trips(rows)


def _tiles(trades: list[dict], trips: list[mx.Trip]) -> dict:
    """Home's own tiles for this record, by label: the producer for the whole-record figures
    (trades, trading days, gross, charges, net, best and worst trade). Each trade's charges are
    given as the file states them, so the charges code prices nothing here."""
    entries = [
        W.TripCharge(
            trip_id=t["id"],
            trading_day=t["entry"][:10],
            gross=Decimal(t["gross"]),
            source="tradebook",
            components={"own": Decimal(t["charges"])},
        )
        for t in trades
    ]
    wf = W.build(entries, trips)
    shown = hn.numbers(trips, sm.trade_nets(trips), wf, gross_only=False)
    return {tile["label"]: tile["fig"].value for tile in shown["general"] if tile["fig"]}


def _production(trades: list[dict]) -> dict:
    """The same figures read from production, in the oracle's shape. The whole-record figures come
    from Home's tiles (``hn.numbers``), printed to the rupee; the rest from the metrics
    functions Home reads. Left out, for want of a producer that returns them on their own: the
    same-day gross and charges."""
    trips = _trips(trades)
    tiles = _tiles(trades, trips)
    same = mx.same_day_trips(trips)
    held = mx.held_past_day(trips)
    found = mx.money_found(trips)
    strike, even, fall = mx.strike_rate(same), mx.break_even(same), mx.fall_from_peak(trips)
    return {
        "trades": tiles["Total trades"],
        "same_day": found.same_day_count,
        "held": held.count,
        "trading_days": tiles["Trading days"],
        "gross": str(tiles["Gross P&L"]),
        "charges": str(-tiles["Charges"]),
        "net": str(tiles["Net P&L"]),
        "same_day_net": _paisa(found.same_day_net),
        "held_net": _paisa(held.net),
        "winners": strike.wins,
        "losers": strike.losses,
        "level": strike.scratches,
        "made_money_of_100": _tenth(strike.rate_percent),
        "average_winner": _paisa(even.average_winner),
        "average_loser": _paisa(even.average_loser),
        "break_even_of_100": _tenth(even.percent),
        "best_trade": str(tiles["Best trade"]),
        "worst_trade": str(tiles["Worst trade"]),
        "drop": {
            "amount": _paisa(fall.amount),
            "from": fall.from_day,
            "to": fall.to_day,
            "days_below": fall.days_below,
            "back": fall.back_day,
        },
    }


def _theirs(trades: list[dict]) -> dict:
    """The oracle's figures, with the rupee figures as a page prints them."""
    return {
        **{k: v for k, v in headline.figures(trades).items() if k not in SAME_DAY_MONEY},
        **headline.printed(trades),
    }


# F5: Home's Best trade and Worst trade tiles print a trade as its step on the day's running result,
# each as printed (``scope_map.trade_nets``), so two trades of -2.25 print -2 and -3. Ruled on
# TICKET-1371, comment 19495: a single trade prints its own result rounded once, never the step of
# running totals, so those two print -2 each. Production does not do this yet and is not fixed here.
# The two figures are left out of the comparisons below and shown in the expected failure at the end.
PRINTED_AS_A_STEP = ("best_trade", "worst_trade")

# The oracle's same-day gross and charges have no producer to compare with (see ``_production``).
SAME_DAY_MONEY = {"same_day_gross", "same_day_charges"}


@pytest.mark.parametrize("name", NAMES)
def test_the_oracle_equals_the_arithmetic_worked_by_hand(name):
    case = CASES["cases"][name]
    assert headline.figures(case["trades"]) == case["expected"]


@pytest.mark.parametrize("name", NAMES)
def test_the_printed_rupee_figures_equal_the_arithmetic_worked_by_hand(name):
    case = CASES["cases"][name]
    assert headline.printed(case["trades"]) == case["printed"]


# Disagreements found, each a bug to raise and link on the ticket (a finding is never made to go
# away by loosening a case). The figure is left out of the comparison below and compared on its
# own, expected to fail, so the test goes red the day the finding is fixed and the entry must go.
FINDINGS = {
    ("a_record_of_one_trade", "average_winner"): "F1",
    ("a_day_of_only_losses_with_paise", "average_loser"): "F1",
}
# F1: Home's "Average win" and "Average loss" tiles read metrics.break_even, which gives nothing
# unless the record has both a winner and a loser. A trader with winners only sees no average win.


@pytest.mark.parametrize("name", NAMES)
def test_production_equals_the_oracle(name):
    trades = CASES["cases"][name]["trades"]
    left_out = {figure for case, figure in FINDINGS if case == name}
    ours, theirs = _production(trades), _theirs(trades)
    for figure in (*left_out, *PRINTED_AS_A_STEP):
        ours.pop(figure), theirs.pop(figure)
    assert ours == theirs


@pytest.mark.parametrize(("name", "figure"), sorted(FINDINGS))
@pytest.mark.xfail(strict=True, reason="finding F1: no average win or loss with one side empty")
def test_a_finding_until_it_is_fixed(name, figure):
    trades = CASES["cases"][name]["trades"]
    assert _production(trades)[figure] == _theirs(trades)[figure]


def test_the_oracle_imports_no_production_code_and_no_shared_helper():
    tree = ast.parse(Path("tests/oracle/headline.py").read_text(encoding="utf-8"))
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            imported.add((node.module or "").split(".")[0])
    assert imported <= {"__future__", "datetime", "decimal", "fractions"}, imported


def _books():
    """Made-up closed trades: paise, level trades, overnight holds, several to a day."""
    from datetime import timedelta

    from hypothesis import strategies as st

    money = st.integers(-500_000, 500_000).map(lambda p: Decimal(p) / 100)
    cost = st.integers(0, 20_000).map(lambda p: Decimal(p) / 100)
    trade = st.tuples(
        st.integers(0, 40),  # day offset from 1 Oct 2026
        st.integers(9 * 60, 15 * 60),  # minute of the day it opened
        st.integers(1, 6 * 60) | st.integers(24 * 60, 4 * 24 * 60),  # minutes held
        money,
        cost,
    )

    def build(rows):
        start = datetime.fromisoformat("2026-10-01T00:00:00+05:30")
        trades = []
        for i, (day, minute, held, gross, charges) in enumerate(rows):
            entry = start + timedelta(days=day, minutes=minute)
            trades.append(
                {
                    "id": f"G{i:03d}",
                    "entry": entry.isoformat(),
                    "exit": (entry + timedelta(minutes=held)).isoformat(),
                    "gross": str(gross),
                    "charges": str(charges),
                }
            )
        return trades

    return st.lists(trade, min_size=1, max_size=14).map(build)


def test_production_equals_the_oracle_on_generated_books():
    from hypothesis import HealthCheck, given, settings

    @settings(max_examples=300, deadline=None, suppress_health_check=list(HealthCheck))
    @given(_books())
    def check(trades):
        ours, theirs = _production(trades), _theirs(trades)
        for figure in PRINTED_AS_A_STEP:  # F5
            ours.pop(figure), theirs.pop(figure)
        if not (ours["winners"] and ours["losers"]):  # F1
            for figure in ("average_winner", "average_loser"):
                ours.pop(figure), theirs.pop(figure)
        assert ours == theirs

    check()


# Two losing trades of -2.25 on one day: each prints -2 on its own, -2 and -3 as steps of the day.
TWO_LOSSES_ONE_DAY = [
    {
        "id": f"X{n}",
        "entry": f"2026-11-02T{9 + n}:00:00+05:30",
        "exit": f"2026-11-02T{9 + n}:01:00+05:30",
        "gross": "0",
        "charges": "2.25",
    }
    for n in (1, 2)
]


@pytest.mark.xfail(
    strict=True,
    reason="finding F5 (ruled, comment 19495): Worst trade prints its step on the day, not its own rounding",
)
def test_f5_a_trade_prints_its_own_rounding_not_its_step_on_the_day():
    assert (
        _production(TWO_LOSSES_ONE_DAY)["worst_trade"] == _theirs(TWO_LOSSES_ONE_DAY)["worst_trade"]
    )
