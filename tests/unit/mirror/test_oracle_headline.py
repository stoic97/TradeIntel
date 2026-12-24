"""The oracle for the headline figures: a second, plain calculation of what Scope prints first.

``tests/oracle/headline.py`` works the figures out from closed trades (entry, exit, gross,
charges) in plain Python with ``Decimal`` and ``Fraction``. It reads definitions_v1.md and
imports nothing from ``services``. Three things are held here:

1. the oracle equals the arithmetic written out by hand in ``tests/fixtures/oracle``;
2. production equals the oracle, to the paisa (a made-money rate and the break-even rate to
   the tenth, as printed);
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


def _production(trades: list[dict]) -> dict:
    """The same figures read from production, in the oracle's shape."""
    trips = _trips(trades)
    same = mx.same_day_trips(trips)
    held = mx.held_past_day(trips)
    strike, even, fall = mx.strike_rate(same), mx.break_even(same), mx.fall_from_peak(trips)
    gross = sum((t.gross for t in trips), Decimal(0))
    net = sum((t.net for t in trips), Decimal(0))
    s_gross = sum((t.gross for t in same), Decimal(0))
    s_net = sum((t.net for t in same), Decimal(0))
    return {
        "trades": len(trips),
        "same_day": len(same),
        "held": held.count,
        "trading_days": len({t.trading_day for t in trips}),
        "gross": _paisa(gross),
        "charges": _paisa(gross - net),
        "net": _paisa(net),
        "same_day_gross": _paisa(s_gross),
        "same_day_charges": _paisa(s_gross - s_net),
        "same_day_net": _paisa(s_net),
        "held_net": _paisa(held.net),
        "winners": strike.wins,
        "losers": strike.losses,
        "level": strike.scratches,
        "made_money_of_100": _tenth(strike.rate_percent),
        "average_winner": _paisa(even.average_winner),
        "average_loser": _paisa(even.average_loser),
        "break_even_of_100": _tenth(even.percent),
        "best_trade": _paisa(max(t.net for t in trips)),
        "worst_trade": _paisa(min(t.net for t in trips)),
        "drop": {
            "amount": _paisa(fall.amount),
            "from": fall.from_day,
            "to": fall.to_day,
            "days_below": fall.days_below,
            "back": fall.back_day,
        },
    }


@pytest.mark.parametrize("name", NAMES)
def test_the_oracle_equals_the_arithmetic_worked_by_hand(name):
    case = CASES["cases"][name]
    assert headline.figures(case["trades"]) == case["expected"]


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
    ours, theirs = _production(trades), headline.figures(trades)
    for figure in left_out:
        ours.pop(figure), theirs.pop(figure)
    assert ours == theirs


@pytest.mark.parametrize(("name", "figure"), sorted(FINDINGS))
@pytest.mark.xfail(strict=True, reason="finding F1: no average win or loss with one side empty")
def test_a_finding_until_it_is_fixed(name, figure):
    trades = CASES["cases"][name]["trades"]
    assert _production(trades)[figure] == headline.figures(trades)[figure]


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
        ours, theirs = _production(trades), headline.figures(trades)
        if not (ours["winners"] and ours["losers"]):  # F1
            for figure in ("average_winner", "average_loser"):
                ours.pop(figure), theirs.pop(figure)
        assert ours == theirs

    check()
