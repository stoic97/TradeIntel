"""Regenerate the committed golden snapshot. A deliberate act, never automatic.

The golden is a photograph of correct output. Regenerating it is how an intended
behaviour change is recorded -- and the only way to be sure the change was intended
is to read the diff. So this script prints the diff and refuses to write unless
--yes is passed.

    uv run python scripts/regenerate_golden.py          # show the diff
    uv run python scripts/regenerate_golden.py --yes    # write it

Each broker has its own golden; ``--groww`` regenerates Groww's (TICKET-895), ``--zerodha``
Zerodha's (TICKET-1281), and ``--upstox``, ``--angelone`` and ``--fyers`` theirs (TICKET-1282).
"""

from __future__ import annotations

import difflib
import hashlib
import sys
from pathlib import Path

from services.production.ctr.adapters import groww_orders, zerodha_tradebook
from services.production.ctr.adapters.dhan_tradebook import parse
from services.production.ctr.intake import outcomes as oc
from services.production.ctr.intake import pipeline as pl
from services.production.ctr.reconstruct import reconstruct
from services.production.ctr.snapshot import canonical_json, snapshot

FIXTURE = Path("data/fixtures/dhan_tradebook_sample.csv")
GOLDEN = Path("data/golden/dhan_tradebook_sample.ctr.json")
TRADER_ID = "FIXTURE"
GROWW_FIXTURE = Path("data/fixtures/groww_orders_sample.xlsx")
GROWW_GOLDEN = Path("data/golden/groww_orders_sample.ctr.json")
# TICKET-1282: one golden per broker, each read the way an upload reads it.
OTHERS = {
    "--upstox": (
        "upstox_trades_v1",
        Path("data/fixtures/upstox_trades_sample.xlsx"),
        Path("data/golden/upstox_trades_sample.ctr.json"),
    ),
    "--angelone": (
        "angelone_trades_v1",
        Path("data/fixtures/angelone_trades_sample.xlsx"),
        Path("data/golden/angelone_trades_sample.ctr.json"),
    ),
    "--fyers": (
        "fyers_tradebook_v1",
        Path("data/fixtures/fyers_tradebook_sample.csv"),
        Path("data/golden/fyers_tradebook_sample.ctr.json"),
    ),
    "--dhan-global": (
        "dhan_global_v1",
        Path("data/fixtures/dhan_global_sample.csv"),
        Path("data/golden/dhan_global_sample.ctr.json"),
    ),
}
ZERODHA_FIXTURE = Path("data/fixtures/zerodha_tradebook_sample.csv")
ZERODHA_GOLDEN = Path("data/golden/zerodha_tradebook_sample.ctr.json")


def build() -> str:
    raw_hash = hashlib.sha256(FIXTURE.read_bytes()).hexdigest()
    parsed = parse(FIXTURE, trader_id=TRADER_ID, raw_hash=raw_hash)
    recon = reconstruct(parsed.fills, fees_available=parsed.fees_available)
    return canonical_json(snapshot(parsed, recon))


def build_groww() -> str:
    """Groww's golden: the workbook read the way an upload reads it, then parsed."""
    content = GROWW_FIXTURE.read_bytes()
    raw_hash = hashlib.sha256(content).hexdigest()
    lines = pl.text_of(content).splitlines()
    parsed = groww_orders.parse(lines, trader_id=TRADER_ID, raw_hash=raw_hash)
    recon = reconstruct(parsed.fills, fees_available=parsed.fees_available)
    return canonical_json(snapshot(parsed, recon))


def build_other(adapter_id: str, fixture: Path) -> str:
    """A golden read through the registry's adapter, from the file as uploaded (TICKET-1282)."""
    adapter = oc.adapter_for(adapter_id)
    assert adapter is not None, f"no adapter {adapter_id} in the registry"
    content = fixture.read_bytes()
    raw_hash = hashlib.sha256(content).hexdigest()
    lines = pl.text_of(content).splitlines()
    parsed = adapter.parse(lines, trader_id=TRADER_ID, raw_hash=raw_hash)
    recon = reconstruct(parsed.fills, fees_available=parsed.fees_available)
    return canonical_json(snapshot(parsed, recon))


def build_zerodha() -> str:
    """Zerodha's golden: the Console CSV read the way an upload reads it, then parsed."""
    content = ZERODHA_FIXTURE.read_bytes()
    raw_hash = hashlib.sha256(content).hexdigest()
    lines = pl.text_of(content).splitlines()
    parsed = zerodha_tradebook.parse(lines, trader_id=TRADER_ID, raw_hash=raw_hash)
    recon = reconstruct(parsed.fills, fees_available=parsed.fees_available)
    return canonical_json(snapshot(parsed, recon))


def main() -> int:
    global GOLDEN
    other = next((OTHERS[flag] for flag in OTHERS if flag in sys.argv), None)
    if other is not None:
        GOLDEN = other[2]
        fresh = build_other(other[0], other[1])
    elif "--groww" in sys.argv:
        GOLDEN = GROWW_GOLDEN
        fresh = build_groww()
    elif "--zerodha" in sys.argv:
        GOLDEN = ZERODHA_GOLDEN
        fresh = build_zerodha()
    else:
        fresh = build()
    old = GOLDEN.read_text(encoding="utf-8") if GOLDEN.exists() else ""

    if fresh == old:
        print("golden is up to date; nothing to do")
        return 0

    diff = list(
        difflib.unified_diff(
            old.splitlines(keepends=True),
            fresh.splitlines(keepends=True),
            fromfile=f"{GOLDEN} (committed)",
            tofile=f"{GOLDEN} (fresh)",
        )
    )
    print("".join(diff) if old else "(no committed golden yet)")
    added = len([d for d in diff if d.startswith("+") and not d.startswith("+++")])
    removed = len([d for d in diff if d.startswith("-") and not d.startswith("---")])
    print(f"\n{added} lines added, {removed} removed")

    if "--yes" not in sys.argv:
        print("\nRead the diff above. Every changed number must be one you meant to change.")
        print("Then re-run with --yes to write it.")
        return 1

    GOLDEN.parent.mkdir(parents=True, exist_ok=True)
    GOLDEN.write_text(fresh, encoding="utf-8")
    print(f"\nwritten: {GOLDEN}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
