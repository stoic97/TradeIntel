"""Dhan Global Transactions' golden (TICKET-1304): its own known input and committed output.

The fixture is a made-up Global Transactions CSV laid out as a real download was on 19 Dec
2026: the account holder's details, the header, one row per contract per day, a summary line
and a download note. Each trip's figure below was worked by hand from the fixture's rows
before the reader was run:

* NIFTY 23000 CE (9 Apr), 6 Apr: bought 65 for 6500.00, sold 65 for 7150.00: 650.00
* BANKNIFTY 52000 PE (28 Apr): bought 30 for 9000.00 on 6 Apr, sold 30 for 7500.00 on
  8 Apr: -1500.00
* MCX CRUDEOILM 6500 PE (16 Apr), 8 Apr: bought 10 for 1200.00, sold 10 for 1400.00: 200.00
* refused: a scrip name in a form not seen in a real file, and a row with nothing traded;
  set aside: the summary line and the download note
"""

from __future__ import annotations

import hashlib
import json
import subprocess
from decimal import Decimal
from pathlib import Path

from scripts import make_dhan_global_fixture
from services.production.ctr.intake import outcomes as oc
from services.production.ctr.intake import pipeline as pl
from services.production.ctr.reconstruct import reconstruct
from services.production.ctr.snapshot import canonical_json, digest, snapshot

FIXTURE = Path("data/fixtures/dhan_global_sample.csv")
GOLDEN = Path("data/golden/dhan_global_sample.ctr.json")

HAND_WORKED = {
    ("NIFTY", "23000", "CE"): Decimal("650.00"),
    ("BANKNIFTY", "52000", "PE"): Decimal("-1500.00"),
    ("CRUDEOILM", "6500", "PE"): Decimal("200.00"),
}


def _import():
    adapter = oc.adapter_for("dhan_global_v1")
    assert adapter is not None, "no Dhan Global Transactions reader in the registry"
    content = FIXTURE.read_bytes()
    parsed = adapter.parse(
        pl.text_of(content).splitlines(),
        trader_id="FIXTURE",
        raw_hash=hashlib.sha256(content).hexdigest(),
    )
    return parsed, reconstruct(parsed.fills, fees_available=parsed.fees_available)


def test_the_fixture_is_what_its_script_writes():
    assert FIXTURE.read_bytes().replace(b"\r\n", b"\n") == make_dhan_global_fixture.build(), (
        "run: uv run python -m scripts.make_dhan_global_fixture"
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
        "run `uv run python scripts/regenerate_golden.py --dhan-global` to see the diff"
    )


def test_the_golden_covers_the_cases_it_claims_to():
    g = json.loads(GOLDEN.read_text(encoding="utf-8"))
    # 6 trade rows and 2 lines under the table; 4 rows read into 6 fills (two rows one-sided).
    assert (g["parse"]["rows_in"], g["parse"]["fills_parsed"]) == (8, 6)
    recon = g["reconstruction"]
    assert {t["exchange"] for t in recon["round_trips"]} == {"NSE", "MCX"}
    assert not recon["open_positions"]


def test_the_fixture_and_golden_are_not_gitignored():
    for path in (FIXTURE, GOLDEN):
        done = subprocess.run(
            ["git", "check-ignore", "-q", str(path)], capture_output=True, check=False
        )
        assert done.returncode == 1, f"{path} is gitignored and would never be committed"
