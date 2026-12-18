"""Angel One's golden (TICKET-1282): its own known input and committed output.

The fixture is a made-up trade history laid out as Angel One's Download Trade History is
publicly described: a TradesAndCharges sheet, a charges summary above the table, the header
on row 34, a brokerage line per order, a note under the table. Each trip's figure below was
worked by hand from the fixture's rows before the reader was run:

* NIFTY 24000 CE, 17 Nov 2026: bought 65 at 110.00, sold 65 at 125.40:
  65 x 15.40 = 1001.00
* SENSEX 82500 PE, 19 Nov 2026, BSE: bought 40 at 300.00; sold 20 at 320.00 and 20 at
  280.50: 20 x 20.00 + 20 x (-19.50) = 400.00 - 390.00 = 10.00
* RELIANCE, NSE share, intraday: bought 5 at 1500.00, sold 5 at 1490.20: 5 x (-9.80) = -49.00
* refused: a date with no time of day, and a future whose form has not been described
"""

from __future__ import annotations

import hashlib
import json
import subprocess
from decimal import Decimal
from pathlib import Path

from scripts import make_angelone_fixture
from services.production.ctr.intake import outcomes as oc
from services.production.ctr.intake import pipeline as pl
from services.production.ctr.reconstruct import reconstruct
from services.production.ctr.snapshot import canonical_json, digest, snapshot

FIXTURE = Path("data/fixtures/angelone_trades_sample.xlsx")
GOLDEN = Path("data/golden/angelone_trades_sample.ctr.json")

HAND_WORKED = {
    ("NIFTY", "24000", "CE"): Decimal("1001.00"),
    ("SENSEX", "82500", "PE"): Decimal("10.00"),
    ("RELIANCE", None, None): Decimal("-49.00"),
}


def _import():
    adapter = oc.adapter_for("angelone_trades_v1")
    assert adapter is not None, "no Angel One adapter in the registry"
    content = FIXTURE.read_bytes()
    parsed = adapter.parse(
        pl.text_of(content).splitlines(),
        trader_id="FIXTURE",
        raw_hash=hashlib.sha256(content).hexdigest(),
    )
    return parsed, reconstruct(parsed.fills, fees_available=parsed.fees_available)


def test_the_fixture_is_what_its_script_writes():
    assert FIXTURE.read_bytes() == make_angelone_fixture.build(), (
        "run: uv run python -m scripts.make_angelone_fixture"
    )


def test_every_trip_is_the_figure_worked_by_hand():
    got: dict[tuple, Decimal] = {}
    for t in _import()[1].round_trips:
        strike = None if t.strike is None else format(t.strike.normalize(), "f")
        key = (t.symbol, strike, t.option_type.value if t.option_type else None)
        got[key] = got.get(key, Decimal(0)) + t.gross_pnl
    assert got == HAND_WORKED


def test_parsing_twice_gives_identical_bytes():
    assert digest(snapshot(*_import())) == digest(snapshot(*_import()))


def test_the_import_matches_the_committed_golden():
    """If this fails, a number changed. Read the diff before regenerating."""
    assert canonical_json(snapshot(*_import())) == GOLDEN.read_text(encoding="utf-8"), (
        "run `uv run python scripts/regenerate_golden.py --angelone` to see the diff"
    )


def test_the_golden_covers_the_cases_it_claims_to():
    g = json.loads(GOLDEN.read_text(encoding="utf-8"))
    assert (g["parse"]["rows_in"], g["parse"]["fills_parsed"]) == (
        11,
        7,
    )  # the brokerage line and the note are counted, set aside
    assert g["parse"]["fees_available"] is False
    recon = g["reconstruction"]
    assert {t["segment"] for t in recon["round_trips"]} == {"EQ", "OPT"}
    assert any(t["exchange"] == "BSE" for t in recon["round_trips"])
    assert not recon["open_positions"] and not recon["skipped"]


def test_the_fixture_and_golden_are_not_gitignored():
    for path in (FIXTURE, GOLDEN):
        done = subprocess.run(
            ["git", "check-ignore", "-q", str(path)], capture_output=True, check=False
        )
        assert done.returncode == 1, f"{path} is gitignored and would never be committed"
