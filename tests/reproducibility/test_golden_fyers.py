"""Fyers' golden (TICKET-1282): its own known input and committed output.

The fixture is a made-up trade book CSV for the financial year 2026-27, laid out as Fyers'
Reports -> Trade Book download is publicly described: a report preamble, the header, one
row per trade newest first, an offsetting entry Fyers writes beside a trade. Each trip's
figure below was worked by hand from the fixture's rows before the reader was run:

* NIFTY 24000 CE weekly, 17 Nov 2026: bought 130 at 105.50 (13715.00), sold 130 at 99.20
  (12896.00): 12896.00 - 13715.00 = -819.00
* SENSEX 82000 CE weekly, 19 Nov 2026, BSE: bought 40 at 210.00 (8400.00), sold 40 at
  236.75 (9470.00): 9470.00 - 8400.00 = 1070.00
* NIFTY December 2026 future (expiry 29 Dec, the month's last Tuesday): bought 65 at
  24010.00 (1560650.00), sold 65 at 24055.50 (1563607.50): 2957.50
* MCX crude 7900 CE, December 2026 (TICKET-1300: expiry 16 Dec 2026, two MCX business days
  before the future's 18 Dec): bought 100 at 90.00 (9000.00), sold 100 at 104.50 (10450.00):
  10450.00 - 9000.00 = 1450.00
* MCX Gold Mini 130000 PE, November 2026 (expiry 27 Nov 2026: the December future's 4 Dec
  tender period starts 2 Dec, and three business days before it are 1 Dec, 30 Nov, 27 Nov):
  bought 10 at 1520.00 (15200.00), sold 10 at 1388.50 (13885.00): 13885.00 - 15200.00 = -1315.00
* the April 2026 future's sell on 1 Apr 2026: alone in this year's file it opens a short
  and stays open; with last year's file it closes a buy (test_fyers_tradebook)
* refused: a total that is not quantity x price, a share row, and an MCX Silver Mini November
  option (no options rule is held for that month)
"""

from __future__ import annotations

import hashlib
import json
import subprocess
from decimal import Decimal
from pathlib import Path

from scripts import make_fyers_fixture
from services.production.ctr.intake import outcomes as oc
from services.production.ctr.intake import pipeline as pl
from services.production.ctr.reconstruct import reconstruct
from services.production.ctr.snapshot import canonical_json, digest, snapshot

FIXTURE = Path("data/fixtures/fyers_tradebook_sample.csv")
GOLDEN = Path("data/golden/fyers_tradebook_sample.ctr.json")

HAND_WORKED = {
    ("NIFTY", "24000", "CE"): Decimal("-819.00"),
    ("SENSEX", "82000", "CE"): Decimal("1070.00"),
    ("NIFTY", None, None): Decimal("2957.50"),
    ("CRUDEOIL", "7900", "CE"): Decimal("1450.00"),
    ("GOLDM", "130000", "PE"): Decimal("-1315.00"),
}


def _import():
    adapter = oc.adapter_for("fyers_tradebook_v1")
    assert adapter is not None, "no Fyers adapter in the registry"
    content = FIXTURE.read_bytes()
    parsed = adapter.parse(
        pl.text_of(content).splitlines(),
        trader_id="FIXTURE",
        raw_hash=hashlib.sha256(content).hexdigest(),
    )
    return parsed, reconstruct(parsed.fills, fees_available=parsed.fees_available)


def test_the_fixture_is_what_its_script_writes():
    assert FIXTURE.read_bytes() == make_fyers_fixture.build(), (
        "run: uv run python -m scripts.make_fyers_fixture"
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
        "run `uv run python scripts/regenerate_golden.py --fyers` to see the diff"
    )


def test_the_golden_covers_the_cases_it_claims_to():
    g = json.loads(GOLDEN.read_text(encoding="utf-8"))
    assert (g["parse"]["rows_in"], g["parse"]["fills_parsed"]) == (
        15,
        11,
    )  # the offsetting entry is counted, set aside
    assert g["parse"]["fees_available"] is False
    recon = g["reconstruction"]
    assert {t["segment"] for t in recon["round_trips"]} == {"OPT", "FUT"}
    assert any(t["exchange"] == "BSE" for t in recon["round_trips"])
    mcx = {(t["symbol"], t["expiry"]) for t in recon["round_trips"] if t["exchange"] == "MCX"}
    assert mcx == {("CRUDEOIL", "2026-12-16"), ("GOLDM", "2026-11-27")}
    assert len(recon["open_positions"]) == 1


def test_the_fixture_and_golden_are_not_gitignored():
    for path in (FIXTURE, GOLDEN):
        done = subprocess.run(
            ["git", "check-ignore", "-q", str(path)], capture_output=True, check=False
        )
        assert done.returncode == 1, f"{path} is gitignored and would never be committed"
