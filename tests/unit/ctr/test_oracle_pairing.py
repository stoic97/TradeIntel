"""The oracle for pairing fills into trips: a second, plain first-in-first-out.

``tests/oracle/pairing.py`` reads definitions_v1.md (section 1, "first in, first out"; a close
larger than the position flips it; a position still open is never closed at a guessed price) and
imports nothing from ``services``. Held here: the oracle equals the arithmetic worked by hand in
``tests/fixtures/oracle/pairing_cases.json``; ``reconstruct`` equals the oracle on those and on
generated fills; and the oracle imports no production code.

Out of scope for this oracle, and kept out of the generated fills: the intraday product rule,
options held to expiry, and sold options.
"""

from __future__ import annotations

import ast
import json
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

import pytest

from services.production.ctr.reconstruct import reconstruct
from services.shared.schemas.ctr_v1 import Fill, Segment, Side
from tests.oracle import pairing

CASES = json.loads(Path("tests/fixtures/oracle/pairing_cases.json").read_text(encoding="utf-8"))
NAMES = list(CASES["cases"])
PAISA = Decimal("0.01")


def _fills(raw: list[dict]) -> list[Fill]:
    out = []
    for r in raw:
        value = Decimal(r["value"])
        out.append(
            Fill(
                trader_id="T01",
                broker="dhan",
                ts=datetime.fromisoformat(r["ts"]),
                side=Side[r["side"]],
                quantity=r["qty"],
                price=value / r["qty"],
                trade_value=value,
                raw_hash="c" * 64,
                exchange="NSE",
                segment=Segment.EQ,
                symbol=r["contract"],
            )
        )
    return out


def _production(raw: list[dict]) -> dict:
    result = reconstruct(_fills(raw))
    return {
        "trips": sorted(
            (
                {
                    "contract": t.symbol,
                    "entry": t.entry_ts.isoformat(),
                    "exit": t.exit_ts.isoformat(),
                    "qty": t.quantity,
                    "direction": t.direction.name,
                    "gross": str(t.gross_pnl.quantize(PAISA, ROUND_HALF_UP)),
                }
                for t in result.round_trips
            ),
            key=pairing.order,
        ),
        "open": sorted(
            (
                {"contract": o.symbol, "qty": o.quantity, "direction": o.direction.name}
                for o in result.open_positions
            ),
            key=lambda o: o["contract"],
        ),
    }


@pytest.mark.parametrize("name", NAMES)
def test_the_oracle_equals_the_arithmetic_worked_by_hand(name):
    case = CASES["cases"][name]
    assert pairing.pair(case["fills"]) == case["expected"]


@pytest.mark.parametrize("name", [n for n in NAMES if n != "one_position_over_several_fills"])
def test_production_equals_the_oracle(name):
    fills = CASES["cases"][name]["fills"]
    assert _production(fills) == pairing.pair(fills)


def test_the_oracle_imports_no_production_code_and_no_shared_helper():
    tree = ast.parse(Path("tests/oracle/pairing.py").read_text(encoding="utf-8"))
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            imported.add((node.module or "").split(".")[0])
    assert imported <= {"__future__", "datetime", "fractions"}, imported


# F2: where one closing fill reaches back over two entry lots, the product makes ONE trip (the
# quantity it closed, entered when the oldest lot was) and the oracle one trip for each lot. The
# money is the same; the number of trades is not, and so is whether the trip is same-day or held,
# which the oldest lot alone decides. definitions_v1.md does not say. The assertion is the RED
# one, unchanged: the case is expected to fail until a ruling picks the reading.
FINDING_F2 = "one_position_over_several_fills"


@pytest.mark.xfail(strict=True, reason="finding F2: trips for a close that spans two entry lots")
def test_f2_trips_for_a_close_over_two_lots():
    fills = CASES["cases"][FINDING_F2]["fills"]
    assert _production(fills) == pairing.pair(fills)


def _books():
    from datetime import timedelta

    from hypothesis import strategies as st

    step = st.tuples(st.sampled_from(["BUY", "SELL"]), st.integers(1, 20), st.integers(100, 99999))
    contract = st.tuples(
        st.sampled_from(["AAA", "BBB", "CCC"]), st.lists(step, min_size=1, max_size=10)
    )

    def build(contracts):
        start = datetime.fromisoformat("2026-11-02T09:15:00+05:30")
        fills, seen = [], set()
        for name, steps in contracts:
            if name in seen:
                continue
            seen.add(name)
            for i, (side, qty, paise) in enumerate(steps):
                fills.append(
                    {
                        "contract": name,
                        "ts": (start + timedelta(minutes=i)).isoformat(),
                        "side": side,
                        "qty": qty,
                        "value": f"{paise // 100}.{paise % 100:02d}",
                    }
                )
        return fills

    return st.lists(contract, min_size=1, max_size=3).map(build)


def test_production_equals_the_oracle_on_generated_fills():
    """However a close is cut into trips: the money, the units closed and what is left open."""
    from hypothesis import HealthCheck, given, settings

    @settings(max_examples=300, deadline=None, suppress_health_check=list(HealthCheck))
    @given(_books())
    def check(fills):
        result = reconstruct(_fills(fills))
        theirs = pairing.totals(fills)
        for name, want in theirs["contracts"].items():
            mine = [t for t in result.round_trips if t.symbol == name]
            assert (
                str(sum((t.gross_pnl for t in mine), Decimal(0)).quantize(PAISA, ROUND_HALF_UP))
                == want["gross"]
            ), name
            assert sum(t.quantity for t in mine) == want["closed"], name
        assert sorted(
            (o.symbol, o.quantity, o.direction.name) for o in result.open_positions
        ) == sorted((o["contract"], o["qty"], o["direction"]) for o in theirs["open"])

    check()
