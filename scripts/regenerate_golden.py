"""Regenerate the committed golden snapshot. A deliberate act, never automatic.

The golden is a photograph of correct output. Regenerating it is how an intended
behaviour change is recorded -- and the only way to be sure the change was intended
is to read the diff. So this script prints the diff and refuses to write unless
--yes is passed.

    uv run python scripts/regenerate_golden.py          # show the diff
    uv run python scripts/regenerate_golden.py --yes    # write it

Each broker has its own golden; ``--groww`` regenerates Groww's (TICKET-895), ``--zerodha``
Zerodha's (TICKET-1281), and ``--upstox``, ``--angelone`` and ``--fyers`` theirs (TICKET-1282).
Since TICKET-1287 those four are read from their maps, through the registry, as an upload is.
``--across-brokers`` regenerates the golden of one review across two brokers (TICKET-1289): two
made-up brokers' own records, each read alone and then together.
"""

from __future__ import annotations

import difflib
import hashlib
import json
import sys
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

from services.production.ctr.adapters import groww_orders
from services.production.ctr.adapters.dhan_tradebook import parse
from services.production.ctr.intake import outcomes as oc
from services.production.ctr.intake import pipeline as pl
from services.production.ctr.reconstruct import reconstruct
from services.production.ctr.snapshot import canonical_json, snapshot
from services.production.mirror import across_brokers as ab
from services.production.mirror import metrics as mx
from services.shared.schemas import scope_v1 as s1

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
    """Zerodha's golden: the Console CSV read the way an upload reads it, through its map."""
    return build_other("zerodha_tradebook_v1", ZERODHA_FIXTURE)


ACROSS_FIXTURE = Path("data/fixtures/across_brokers_sample.json")
ACROSS_GOLDEN = Path("data/golden/across_brokers_sample.json")


def across_records(fixture: Path = ACROSS_FIXTURE) -> list[ab.BrokerRecord]:
    """The made-up brokers' own records, each trip as its own broker's record gives it."""
    ist = ZoneInfo("Asia/Kolkata")
    records = []
    for broker in json.loads(fixture.read_text(encoding="utf-8"))["brokers"]:
        trips = []
        for t in broker["trips"]:
            entry = datetime.fromisoformat(f"{t['day']}T{t['entry']}:00").replace(tzinfo=ist)
            # Twenty minutes after its entry; on its exit_day, where it gives one (held overnight).
            exit_ts = entry + timedelta(minutes=20)
            if "exit_day" in t:
                exit_ts = datetime.fromisoformat(f"{t['exit_day']}T09:30:00").replace(tzinfo=ist)
            trips.append(
                mx.Trip(
                    trip_id=t["id"],
                    symbol=t["symbol"],
                    trading_day=t["day"],
                    entry_ts=entry,
                    exit_ts=exit_ts,
                    holding_seconds=int((exit_ts - entry).total_seconds()),
                    net=Decimal(t["net"]),
                    lots=1,
                    risk_unit_source=s1.RiskUnitSourceV1.DECLARED_BUDGET,
                    is_option=True,
                    gross=Decimal(t["gross"]),
                )
            )
        records.append(ab.BrokerRecord(key=broker["key"], name=broker["name"], trips=tuple(trips)))
    return records


def _days(days: list[mx.DayNet]) -> list[dict]:
    return [{"day": d.trading_day, "net": str(d.net), "trades": d.trips} for d in days]


def _whole(trips) -> str:
    return str(sum((t.net for t in trips), Decimal(0)))


def _charges(trips) -> str | None:
    if any(t.gross is None for t in trips):
        return None
    return str(sum((t.gross - t.net for t in trips), Decimal(0)))


def build_across_brokers() -> str:
    """Each broker's own figures read alone, then the record across both: days, books, the
    whole, each broker's charges and every trip, as the combined review gives them."""
    records = across_records()
    alone = {}
    for r in records:
        trips = list(r.trips)
        counted = ab.counted_of(trips)  # its own review's same-day trades
        books: dict[str, list[mx.Trip]] = {}
        for t in counted:
            books.setdefault(mx.trade_book(t), []).append(t)
        alone[r.key] = {
            "days": _days(mx.daily_series(counted)),
            "whole": _whole(counted),
            "charges": _charges(trips),  # every trip's, as its own review's charges are
            "books": {name: _whole(ts) for name, ts in books.items()},
            "held": len(trips) - len(counted),
        }
    combined = ab.combine(records)
    charges = combined.charges_by_broker()
    together = {
        "days": _days(combined.days()),
        "whole": str(combined.whole()),
        "held": len(combined.held),
        "charges": {k: None if v is None else str(v) for k, v in charges.items()},
        "books": {name: _whole(ts) for name, ts in combined.books().items()},
        "trips": [
            {
                "id": t.trip_id,
                "broker": combined.broker_of(t),
                "own_id": combined.source_id(t),
                "day": t.trading_day,
                "book": combined.book(t),
                "gross": str(t.gross),
                "net": str(t.net),
                "held": t in combined.held,
            }
            for t in combined.trips
        ],
    }
    return canonical_json({"alone": alone, "combined": together, "printed": _printed(records)})


def _printed(records: list[ab.BrokerRecord]) -> dict:
    """The figures as the pages print them, in whole rupees. Each broker alone, as its own
    review prints them: a day and a book are its same-day trades' own printed figures added
    (``trade_nets`` over its record, ``printed_sum``, as its Your numbers); its same-day whole is
    the exact sum cut once. Then the combined page's (``all_brokers.build``)."""
    from services.production.api import all_brokers, formatting
    from services.production.api import scope_map as SM

    alone = {}
    for r in records:
        nets = SM.trade_nets(list(r.trips))
        counted = ab.counted_of(r.trips)
        days: dict[str, list[mx.Trip]] = {}
        books: dict[str, list[mx.Trip]] = {}
        for t in counted:
            days.setdefault(t.exit_ts.date().isoformat(), []).append(t)
            books.setdefault(mx.trade_book(t), []).append(t)
        alone[r.key] = {
            "days": {d: str(SM.printed_sum(ts, nets)) for d, ts in sorted(days.items())},
            "books": {b: str(SM.printed_sum(ts, nets)) for b, ts in books.items()},
            "whole": str(formatting.whole(sum((t.net for t in counted), Decimal(0)))),
        }
    review = all_brokers.build(records)
    return {
        "alone": alone,
        "combined": {
            "days": {d.trading_day: str(d.net) for d in review.days},
            "books": {b.name: str(b.net) for b in review.books},
            "whole": str(review.whole),
        },
    }


def main() -> int:
    global GOLDEN
    other = next((OTHERS[flag] for flag in OTHERS if flag in sys.argv), None)
    if other is not None:
        GOLDEN = other[2]
        fresh = build_other(other[0], other[1])
    elif "--groww" in sys.argv:
        GOLDEN = GROWW_GOLDEN
        fresh = build_groww()
    elif "--across-brokers" in sys.argv:
        GOLDEN = ACROSS_GOLDEN
        fresh = build_across_brokers()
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
