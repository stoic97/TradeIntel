"""Oracle-format trades read as production trips, for the tests that set the two side by side.

A trade is ``id``, ``broker``, ``instrument``, ``segment`` (OPT, FUT or EQ), ``lots``, ``entry``,
``exit``, ``gross`` and ``charges``. Net is gross less charges. Made-up trades only.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta
from decimal import Decimal

from hypothesis import strategies as st

from services.production.mirror import metrics as mx

START = datetime.fromisoformat("2026-10-01T00:00:00+05:30")
INSTRUMENTS = ("NIFTY", "BANKNIFTY", "CRUDEOILM")
BROKERS = ("Zerodha", "Dhan")


def trips_of(trades: list[dict]) -> list[mx.Trip]:
    rows = []
    for t in trades:
        entry, exit_ = datetime.fromisoformat(t["entry"]), datetime.fromisoformat(t["exit"])
        gross, charges = Decimal(t["gross"]), Decimal(t["charges"])
        rows.append(
            {
                "trip_id": t["id"],
                "symbol": t["instrument"],
                "segment": t["segment"],
                "trading_day": entry.date().isoformat(),
                "entry_ts": t["entry"],
                "exit_ts": t["exit"],
                "holding_seconds": int((exit_ - entry).total_seconds()),
                "net": str(gross - charges),
                "gross": str(gross),
                "lots": t["lots"],
                "risk_unit_source": "unavailable",
            }
        )
    trips = mx.load_trips(rows)
    shares = {t["id"] for t in trades if t["segment"] == "EQ"}
    return [
        replace(
            t,
            lines=(mx.TradeLine(t.symbol, "EQ", "Buy", t.lots, None, None, t.net),),
        )
        if t.trip_id in shares
        else t
        for t in trips
    ]


def books(min_size: int = 1, max_size: int = 14):
    """Generated trades in the oracle's format: two brokers, options and futures, paise."""
    one = st.tuples(
        st.integers(0, 70),
        st.integers(9 * 60, 15 * 60),
        st.integers(1, 6 * 60) | st.integers(24 * 60, 3 * 24 * 60),
        st.integers(-300_000, 300_000).map(lambda p: Decimal(p) / 100),
        st.integers(0, 10_000).map(lambda p: Decimal(p) / 100),
        st.sampled_from(INSTRUMENTS),
        st.sampled_from(("OPT", "FUT", "EQ")),
        st.integers(1, 6),
        st.sampled_from(BROKERS),
    )

    def build(rows):
        trades = []
        for i, (day, minute, held, gross, charges, instrument, segment, lots, broker) in enumerate(
            rows
        ):
            entry = START + timedelta(days=day, minutes=minute)
            trades.append(
                {
                    "id": f"G{i:03d}",
                    "broker": broker,
                    "instrument": instrument,
                    "segment": segment,
                    "lots": lots,
                    "entry": entry.isoformat(),
                    "exit": (entry + timedelta(minutes=held)).isoformat(),
                    "gross": str(gross),
                    "charges": str(charges),
                }
            )
        return trades

    return st.lists(one, min_size=min_size, max_size=max_size).map(build)
