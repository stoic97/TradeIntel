"""Made-up tradebooks for the properties in tests/unit/mirror/test_invariants.py.

Closed trades with paise, level results, several to a day, some held overnight, in a few
instruments and segments; and fills for a few contracts. Nothing here is a trader's.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal

from hypothesis import strategies as st

from services.production.mirror import metrics as mx
from services.shared.schemas.ctr_v1 import Fill, Segment, Side

START = datetime.fromisoformat("2026-10-01T00:00:00+05:30")
SYMBOLS = ("NIFTY", "BANKNIFTY", "CRUDEOILM")


def _rows(items) -> list[mx.Trip]:
    rows = []
    for i, (day, minute, held, gross, charges, symbol, segment) in enumerate(items):
        entry = START + timedelta(days=day, minutes=minute)
        exit_ = entry + timedelta(minutes=held)
        rows.append(
            {
                "trip_id": f"G{i:03d}",
                "symbol": symbol,
                "trading_day": entry.date().isoformat(),
                "entry_ts": entry.isoformat(),
                "exit_ts": exit_.isoformat(),
                "holding_seconds": held * 60,
                "net": str(gross - charges),
                "gross": str(gross),
                "lots": 1,
                "segment": segment,
                "risk_unit_source": "unavailable",
            }
        )
    return mx.load_trips(rows)


def trips(min_size: int = 0, max_size: int = 12):
    one = st.tuples(
        st.integers(0, 30),
        st.integers(9 * 60, 15 * 60),
        st.integers(1, 6 * 60) | st.integers(24 * 60, 3 * 24 * 60),
        st.integers(-300_000, 300_000).map(lambda p: Decimal(p) / 100),
        st.integers(0, 10_000).map(lambda p: Decimal(p) / 100),
        st.sampled_from(SYMBOLS),
        st.sampled_from(("OPT", "FUT")),
    )
    return st.lists(one, min_size=min_size, max_size=max_size).map(_rows)


def fills():
    step = st.tuples(st.sampled_from(("BUY", "SELL")), st.integers(1, 20), st.integers(100, 99999))
    contract = st.tuples(
        st.sampled_from(("AAA", "BBB", "CCC")), st.lists(step, min_size=1, max_size=8)
    )

    def build(contracts):
        out, seen = [], set()
        for name, steps in contracts:
            if name in seen:
                continue
            seen.add(name)
            for i, (side, qty, paise) in enumerate(steps):
                value = Decimal(paise) / 100
                out.append(
                    Fill(
                        trader_id="T01",
                        broker="dhan",
                        ts=START + timedelta(hours=9, minutes=15 + i),
                        side=Side[side],
                        quantity=qty,
                        price=value / qty,
                        trade_value=value,
                        raw_hash="c" * 64,
                        exchange="NSE",
                        segment=Segment.EQ,
                        symbol=name,
                    )
                )
        return out

    return st.lists(contract, min_size=1, max_size=3).map(build)
