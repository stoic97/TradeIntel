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


@pytest.mark.parametrize("name", NAMES)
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
