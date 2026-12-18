"""Zerodha's golden (TICKET-1281 gate 3): its own known input and committed output.

The fixture is a made-up Console tradebook (``scripts/make_zerodha_fixture.py``), all four
segments in one CSV, two years. Every trip's figure is worked by hand below, from the
fixture's rows alone, before the reader was run:

  trip                              rows (qty, price)                 gross
  RELIANCE, NSE share, 2025         buy 10 @ 2500.00, sell 10 @ 2521.05    10 x 21.05 = 210.50
  NIFTY25NOVFUT, 2025               buy 75 @ 25900.00, sell 75 @ 25980.50  75 x 80.50 = 6037.50
  INFY, one order as two trades     buy 2 @ 1530.10 + 1 @ 1530.25 = 4590.45,
                                    sell 3 @ 1600.00 = 4800.00     4800.00 - 4590.45 = 209.55
  TATASTEEL, BSE share              buy 20 @ 155.00, sell 20 @ 153.10      20 x -1.90 = -38.00
  ITC, partial close                buy 10 @ 410.00, sell 4 @ 413.00   4 x 3.00 = 12.00, 6 open
  BANKNIFTY26NOV52000PE, monthly    buy 30 @ 170.00, sell 30 @ 155.00      30 x -15 = -450.00
  NIFTY26N1724000CE, weekly         buy 65 @ 102.00, sell 65 @ 109.60      65 x 7.60 = 494.00
  CRUDEOIL26DECFUT, MCX             buy 100 @ 5800, sell 100 @ 5835        100 x 35 = 3500.00
  GOLDM26DECFUT, MCX                buy 10 @ 76000, sell 10 @ 75850        10 x -150 = -1500.00
  USDINR26NOVFUT, currency          buy 1000 @ 84.1025, sell 1000 @ 84.1500
                                                                 1000 x 0.0475 = 47.50

Ten trips, one position open (6 ITC), nothing skipped; 24 rows, 21 read, 3 rejected (no
instrument, no time of day, a side that is neither buy nor sell).
"""

from __future__ import annotations

import hashlib
import json
import subprocess
from decimal import Decimal as D
from pathlib import Path

from scripts import make_zerodha_fixture
from services.production.ctr.intake import outcomes as oc
from services.production.ctr.intake import pipeline as pl
from services.production.ctr.reconstruct import reconstruct
from services.production.ctr.snapshot import canonical_json, digest, snapshot

CSV = Path("data/fixtures/zerodha_tradebook_sample.csv")
XLSX = Path("data/fixtures/zerodha_tradebook_sample.xlsx")
GOLDEN = Path("data/golden/zerodha_tradebook_sample.ctr.json")

BY_HAND = {
    "RELIANCE": D("210.50"),
    "NIFTY FUT": D("6037.50"),
    "INFY": D("209.55"),
    "TATASTEEL": D("-38.00"),
    "ITC": D("12.00"),
    "BANKNIFTY": D("-450.00"),
    "NIFTY OPT": D("494.00"),
    "CRUDEOIL": D("3500.00"),
    "GOLDM": D("-1500.00"),
    "USDINR": D("47.50"),
}


def _import(path: Path = CSV):
    content = path.read_bytes()
    text = pl.text_of(content)
    adapter = oc.select_adapter(text)
    assert adapter is not None and adapter.adapter_id == "zerodha_tradebook_v1"
    parsed = adapter.parse(
        text.splitlines(), trader_id="FIXTURE", raw_hash=hashlib.sha256(content).hexdigest()
    )
    return parsed, reconstruct(parsed.fills, fees_available=parsed.fees_available)


def _name(trip) -> str:
    return f"{trip.symbol} {trip.segment.value}" if trip.symbol == "NIFTY" else trip.symbol


def test_the_fixtures_are_what_their_script_writes():
    assert CSV.read_bytes() == make_zerodha_fixture.build_csv(), (
        "run: uv run python scripts/make_zerodha_fixture.py"
    )
    assert XLSX.read_bytes() == make_zerodha_fixture.build_xlsx()


def test_every_trip_is_the_figure_worked_by_hand():
    _, recon = _import()
    assert {_name(t): t.gross_pnl for t in recon.round_trips} == BY_HAND
    (still_open,) = recon.open_positions
    assert (still_open.symbol, still_open.quantity) == ("ITC", 6)
    assert not recon.skipped


def test_the_workbook_gives_the_same_trips():
    _, from_csv = _import(CSV)
    _, from_xlsx = _import(XLSX)
    assert {_name(t): t.gross_pnl for t in from_xlsx.round_trips} == BY_HAND
    assert len(from_xlsx.round_trips) == len(from_csv.round_trips)


def test_parsing_twice_gives_identical_bytes():
    assert digest(snapshot(*_import())) == digest(snapshot(*_import()))


def test_the_import_matches_the_committed_golden():
    """If this fails, a number changed. Read the diff before regenerating."""
    assert GOLDEN.exists(), "run: uv run python scripts/regenerate_golden.py --zerodha --yes"
    assert canonical_json(snapshot(*_import())) == GOLDEN.read_text(encoding="utf-8"), (
        "run `uv run python scripts/regenerate_golden.py --zerodha` to see the diff"
    )


def test_the_golden_covers_the_cases_it_claims_to():
    g = json.loads(GOLDEN.read_text(encoding="utf-8"))
    assert (g["parse"]["rows_in"], g["parse"]["fills_parsed"]) == (24, 21)
    assert g["parse"]["fees_available"] is False
    reasons = " ".join(r["reason"] for r in g["parse"]["rejected"])
    assert "NOT A CONTRACT" in reasons and "no time of day" in reasons and "'short'" in reasons
    trips = g["reconstruction"]["round_trips"]
    assert {t["segment"] for t in trips} == {"EQ", "OPT", "FUT"}
    assert {t["exchange"] for t in trips} == {"NSE", "BSE", "MCX", "CDS"}
    assert {t["entry_ts"][:4] for t in trips} == {"2025", "2026"}
    assert {D(t["gross_pnl"]) for t in trips} == set(BY_HAND.values())


def test_the_fixtures_and_golden_are_not_gitignored():
    for path in (CSV, XLSX, GOLDEN):
        done = subprocess.run(
            ["git", "check-ignore", "-q", str(path)], capture_output=True, check=False
        )
        assert done.returncode == 1, f"{path} is gitignored and would never be committed"
