"""The oracle for an option the exchange closes at expiry, against the product.

``tests/oracle/expiry.py`` reads definitions_v1.md section 1 ("Expiry day", signed on
TICKET-1371, comments 19424 and 19446): closed on its expiry date at its value that day (a call
max(0, close - strike), a put max(0, strike - close)); the file's settlement price used where it
gives one, the difference noted; with neither, left out of figures and counted. Held here: the
oracle equals the arithmetic worked by hand in ``tests/fixtures/oracle/expiry_cases.json`` (four
cases: the file's price equal to the worked value; differing; none, priced from the close; neither,
left out and counted); ``reconstruct`` equals the oracle on three of them; the fourth, the file's
price used and the difference noted, is a strict expected failure because ``reconstruct`` takes no
settlement price from the file and records no difference; and the oracle imports no production
code.
"""

from __future__ import annotations

import ast
import json
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from services.production.ctr.reconstruct import reconstruct
from services.shared.schemas.ctr_v1 import Fill, OptionType, Segment, Side
from tests.oracle import expiry

CASES = json.loads(Path("tests/fixtures/oracle/expiry_cases.json").read_text(encoding="utf-8"))[
    "cases"
]
NAMES = list(CASES)
DIFFERING = "a_settlement_price_that_differs_is_used_and_noted"
PRODUCTION_NAMES = [n for n in NAMES if n != DIFFERING]


def _fill(n, o, when, expiry_on, *, qty=None, value=None, side=None, kind=None, strike=None):
    qty = qty or o["qty"]
    value = Decimal(value or o["value"])
    return Fill(
        trader_id="T",
        broker="dhan",
        ts=when,
        side=side or Side[o["side"]],
        quantity=qty,
        price=value / qty,
        trade_value=value,
        raw_hash=f"{n:064x}",
        exchange="NSE",
        segment=Segment.OPT,
        symbol="NIFTY",
        expiry=expiry_on,
        option_type=kind or OptionType[o["kind"]],
        strike=Decimal(strike if strike is not None else o["strike"]),
    )


def _produced(case):
    fills = [
        _fill(i, o, datetime.fromisoformat(o["entered"]), date.fromisoformat(o["expiry"]))
        for i, o in enumerate(case["options"])
    ]
    # The file runs to 5 Mar (a round trip on another contract), so every expiry is before its last day.
    later = datetime.fromisoformat("2026-03-05T10:00:00+05:30")
    later_expiry = date(2026, 3, 10)
    fills += [
        _fill(90, case["options"][0], later, later_expiry, qty=65, value="650", side=Side.BUY),
        _fill(
            91,
            case["options"][0],
            later.replace(hour=11),
            later_expiry,
            qty=65,
            value="715",
            side=Side.SELL,
        ),
    ]
    closes = {
        ("NIFTY", date.fromisoformat(o["expiry"])): Decimal(o["close"])
        for o in case["options"]
        if o["close"] is not None
    }
    result = reconstruct(fills, closes=closes, short_options=True)
    trips = [t for t in result.round_trips if t.held_to_expiry]
    gross = sum((t.gross_pnl for t in trips), Decimal(0))
    return {
        "gross": f"{gross:.2f}",
        "closed": len(trips),
        "left_out": len(result.held_unsettled),
        "closed_on": sorted(t.exit_ts.date().isoformat() for t in trips),
    }


def _without_differences(result):
    return {k: v for k, v in result.items() if k != "differences"}


@pytest.mark.parametrize("name", NAMES)
def test_the_oracle_equals_the_arithmetic_worked_by_hand(name):
    assert expiry.settle(CASES[name]["options"]) == CASES[name]["by_hand"]


@pytest.mark.parametrize("name", PRODUCTION_NAMES)
def test_production_equals_the_oracle(name):
    assert _produced(CASES[name]) == _without_differences(expiry.settle(CASES[name]["options"]))


@pytest.mark.xfail(
    strict=True,
    reason="finding: reconstruct takes no settlement price from the file, so it prices at the "
    "worked value and records no difference (definitions 1, Expiry day, comment 19446)",
)
def test_b_the_files_settlement_price_is_used_and_the_difference_noted():
    case = CASES[DIFFERING]
    assert _produced(case)["gross"] == expiry.settle(case["options"])["gross"]


def test_the_oracle_imports_no_production_code():
    tree = ast.parse(Path("tests/oracle/expiry.py").read_text(encoding="utf-8"))
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            imported.add((node.module or "").split(".")[0])
    assert imported <= {"__future__", "fractions"}, imported
