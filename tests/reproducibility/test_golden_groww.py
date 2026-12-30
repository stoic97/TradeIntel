"""Groww's golden (TICKET-895): its own known input and committed output.

The fixture is a made-up workbook laid out as Groww's real download is: a preamble with a
name and client code, the header on row 6, one row per order, a total value and no price.
It holds the awkward cases:

* an **order filled at several prices** (3 shares, total 4595.50): the trip's gross is
  exactly 204.50, the value carried, never rebuilt from a price
* an **after-market order** stamped 09:00
* a **share on BSE**, read against BSE's cash-equity profile
* a **partial close** that leaves a position open, and a buy left open
* **weekly and monthly options and a future**, in the exchanges' symbol forms
* a **cancelled** and a **rejected** order, and a row nothing can identify
* a **comma** inside a stock name
"""

from __future__ import annotations

import hashlib
import json
import subprocess
from decimal import Decimal
from pathlib import Path

from scripts import make_groww_fixture
from services.production.ctr.adapters.groww_orders import parse
from services.production.ctr.intake import pipeline as pl
from services.production.ctr.reconstruct import reconstruct
from services.production.ctr.snapshot import canonical_json, digest, snapshot

FIXTURE = Path("data/fixtures/groww_orders_sample.xlsx")
GOLDEN = Path("data/golden/groww_orders_sample.ctr.json")


def _import():
    content = FIXTURE.read_bytes()
    parsed = parse(
        pl.text_of(content).splitlines(),
        trader_id="FIXTURE",
        raw_hash=hashlib.sha256(content).hexdigest(),
    )
    return parsed, reconstruct(parsed.fills, fees_available=parsed.fees_available)


def test_the_fixture_is_what_its_script_writes():
    assert FIXTURE.read_bytes() == make_groww_fixture.build(), (
        "run: uv run python scripts/make_groww_fixture.py"
    )


def test_parsing_twice_gives_identical_bytes():
    assert digest(snapshot(*_import())) == digest(snapshot(*_import()))


def test_the_import_matches_the_committed_golden():
    """If this fails, a number changed. Read the diff before regenerating."""
    assert canonical_json(snapshot(*_import())) == GOLDEN.read_text(encoding="utf-8"), (
        "run `uv run python scripts/regenerate_golden.py --groww` to see the diff"
    )


def test_the_golden_covers_the_cases_it_claims_to():
    g = json.loads(GOLDEN.read_text(encoding="utf-8"))
    assert (g["parse"]["rows_in"], g["parse"]["fills_parsed"]) == (20, 17)
    assert g["parse"]["fees_available"] is False
    reasons = " ".join(r["reason"] for r in g["parse"]["rejected"])
    assert "Cancelled" in reasons and "Rejected" in reasons and "NOT A CONTRACT" in reasons

    recon = g["reconstruction"]
    trips = recon["round_trips"]
    assert {t["segment"] for t in trips} == {"EQ", "OPT", "FUT"}
    assert any(t["exchange"] == "BSE" for t in trips)
    assert len(recon["open_positions"]) == 2
    assert not recon["skipped"]


def test_the_order_filled_at_several_prices_stays_exact():
    (infy,) = [t for t in _import()[1].round_trips if t.symbol == "INFY"]
    assert infy.gross_pnl == Decimal("204.50")


def test_the_fixture_and_golden_are_not_gitignored():
    for path in (FIXTURE, GOLDEN):
        done = subprocess.run(
            ["git", "check-ignore", "-q", str(path)], capture_output=True, check=False
        )
        assert done.returncode == 1, f"{path} is gitignored and would never be committed"


# ---------- every trip worked by hand from the orders (TICKET-1446) ----------
# Each order carries its total value, and a trip is the value out less the value in for the
# quantity it closes (first in, first out). Worked from the orders in scripts/make_groww_fixture.py,
# never from the golden or from a run:
#
#   RELIANCE   buy 10 for 25000.00, sell 10 for 25210.50 (2 Nov)        gross 25210.50 - 25000.00 = 210.50
#   INFY       buy 3 for 4595.50 (3 Nov), sell 3 for 4800.00 (4 Nov)     gross 4800.00 - 4595.50 = 204.50
#   SBIN       buy 5 for 4000.00, sell 5 for 4105.25 (5 Nov)             gross 105.25
#   TATASTEEL  buy 20 for 3100.00 (6 Nov), sell 20 for 3062.00 (9 Nov)   gross 3062.00 - 3100.00 = -38.00
#   ITC        buy 10 for 4100.00 (9 Nov), sell 4 for 1652.00 (10 Nov)   the 4 closed cost 4100.00 x 4/10 = 1640.00;
#              gross 1652.00 - 1640.00 = 12.00; 6 stay open
#   BANKNIFTY 52000 PE  buy 30 for 5100.00, sell 30 for 4650.00         gross -450.00
#   NIFTY Nov future    buy 65 for 1560000.00, sell 65 for 1565200.00   gross 5200.00
#   NIFTY 24000 CE      buy 65 for 6630.00, sell 65 for 7125.00         gross 495.00
#   HDFCBANK cancelled, YESBANK rejected and the mystery item are not fills; BAJFINANCE buy 2 for
#   1800.10 has no sell, so it stays open: 2 shares.
# The eight trips add up to 210.50 + 204.50 + 105.25 - 38.00 + 12.00 - 450.00 + 5200.00 + 495.00
# = 5739.25.
# In the order the trades were entered; an option or a future is named by its underlying.
BY_HAND = [
    ("RELIANCE", "10", "210.50", "02-11 09:31", "02-11 14:45"),
    ("INFY", "3", "204.50", "03-11 10:05", "04-11 11:20"),
    ("SBIN", "5", "105.25", "05-11 09:00", "05-11 13:10"),
    ("TATASTEEL", "20", "-38.00", "06-11 10:40", "09-11 12:15"),
    ("ITC", "4", "12.00", "09-11 09:45", "10-11 10:30"),
    ("BANKNIFTY", "30", "-450.00", "10-11 11:00", "11-11 14:00"),
    ("NIFTY", "65", "5200.00", "11-11 09:20", "12-11 15:10"),
    ("NIFTY", "65", "495.00", "12-11 10:00", "13-11 10:00"),
]
OPEN_BY_HAND = {"ITC": 6, "BAJFINANCE": 2}


def test_every_trip_equals_the_arithmetic_worked_by_hand():
    from datetime import timedelta, timezone

    ist = timezone(timedelta(hours=5, minutes=30))
    result = _import()[1]

    def at(ts):
        return ts.astimezone(ist).strftime("%d-%m %H:%M")

    got = [
        (t.symbol, str(t.quantity), f"{t.gross_pnl:.2f}", at(t.entry_ts), at(t.exit_ts))
        for t in sorted(result.round_trips, key=lambda t: t.entry_ts)
    ]
    assert got == BY_HAND
    assert sum((t.gross_pnl for t in result.round_trips), Decimal(0)) == Decimal("5739.25")
    assert {o.symbol: o.quantity for o in result.open_positions} == OPEN_BY_HAND
