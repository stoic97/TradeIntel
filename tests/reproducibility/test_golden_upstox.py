"""Upstox's golden (TICKET-1282): its own known input and committed output.

The fixture is a made-up trade report laid out as Upstox's XLSX is publicly described: a
preamble, the header on row 11, one row per execution, a note under the table. Each trip's
figure below was worked by hand from the fixture's rows before the reader was run:

* NIFTY 24000 CE, 17 Nov 2026: bought 65 at 120.50 (7832.50), sold 65 at 135.25 (8791.25):
  8791.25 - 7832.50 = 958.75
* NIFTY 23800 PE, 17 Nov 2026: bought 65 at 97.50 (6337.50) and 65 at 98.50 (6402.50) in
  one second, sold 130 at 90.10 (11713.00): 11713.00 - 12740.00 = -1027.00
* SENSEX 82000 CE, 19 Nov 2026, BSE (written BSX): bought 20 at 250 (5000.00), sold 20 at
  231.40 (4628.00): 4628.00 - 5000.00 = -372.00
* RELIANCE, NSE share: bought 10 at 1500 (15000.00), sold 10 at 1512.35 (15123.50): 123.50
* NIFTY 24200 CE, 1 Dec 2026: bought 65 and still open
* refused: a future (form not yet seen), an amount that is not quantity x price, an MCX row
"""

from __future__ import annotations

import hashlib
import json
import subprocess
from decimal import Decimal
from pathlib import Path

from scripts import make_upstox_fixture
from services.production.ctr.intake import outcomes as oc
from services.production.ctr.intake import pipeline as pl
from services.production.ctr.reconstruct import reconstruct
from services.production.ctr.snapshot import canonical_json, digest, snapshot

FIXTURE = Path("data/fixtures/upstox_trades_sample.xlsx")
GOLDEN = Path("data/golden/upstox_trades_sample.ctr.json")

HAND_WORKED = {
    ("NIFTY", "24000", "CE"): Decimal("958.75"),
    ("NIFTY", "23800", "PE"): Decimal("-1027.00"),
    ("SENSEX", "82000", "CE"): Decimal("-372.00"),
    ("RELIANCE", None, None): Decimal("123.50"),
}


def _import():
    adapter = oc.adapter_for("upstox_trades_v1")
    assert adapter is not None, "no Upstox adapter in the registry"
    content = FIXTURE.read_bytes()
    parsed = adapter.parse(
        pl.text_of(content).splitlines(),
        trader_id="FIXTURE",
        raw_hash=hashlib.sha256(content).hexdigest(),
    )
    return parsed, reconstruct(parsed.fills, fees_available=parsed.fees_available)


def test_the_fixture_is_what_its_script_writes():
    assert FIXTURE.read_bytes() == make_upstox_fixture.build(), (
        "run: uv run python -m scripts.make_upstox_fixture"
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
        "run `uv run python scripts/regenerate_golden.py --upstox` to see the diff"
    )


def test_the_golden_covers_the_cases_it_claims_to():
    g = json.loads(GOLDEN.read_text(encoding="utf-8"))
    assert (g["parse"]["rows_in"], g["parse"]["fills_parsed"]) == (
        14,
        10,
    )  # the note is counted, set aside
    assert g["parse"]["fees_available"] is False
    recon = g["reconstruction"]
    assert {t["segment"] for t in recon["round_trips"]} == {"EQ", "OPT"}
    assert any(t["exchange"] == "BSE" for t in recon["round_trips"])
    assert len(recon["open_positions"]) == 1
    assert not recon["skipped"]


def test_the_fixture_and_golden_are_not_gitignored():
    for path in (FIXTURE, GOLDEN):
        done = subprocess.run(
            ["git", "check-ignore", "-q", str(path)], capture_output=True, check=False
        )
        assert done.returncode == 1, f"{path} is gitignored and would never be committed"
