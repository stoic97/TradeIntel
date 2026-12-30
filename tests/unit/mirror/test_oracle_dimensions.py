"""The oracle across every way a figure is cut: by day (opened and closed), weekday, hour, month,
book, broker, usual size, and after a win or a loss.

``tests/oracle/groups.py`` is one function: group the closed trades by a key, then work the
figures per group. The keys are written from the definitions; where those are silent (hour,
weekday, month, book, usual size) the plain reading is used and listed on the ticket as a gap.

Held: the oracle equals the tables worked by hand in ``tests/fixtures/oracle/dimension_case.json``;
production equals the oracle on that case and on generated books, for every dimension in one loop.
"""

from __future__ import annotations

import json
import os
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

import pytest
from hypothesis import HealthCheck, given, settings

from services.production.api import numbers as api_numbers
from services.production.mirror import across_brokers as ab
from services.production.mirror import metrics as mx
from tests.helpers import oracle_reading as reading
from tests.oracle import groups

CASE = json.loads(Path("tests/fixtures/oracle/dimension_case.json").read_text(encoding="utf-8"))
DIMENSIONS = list(groups.DIMENSIONS)
PAISA = Decimal("0.01")
EXAMPLES = int(os.environ.get("ORACLE_EXAMPLES", "200"))


def _paisa(value) -> str:
    return str(Decimal(value).quantize(PAISA, ROUND_HALF_UP))


def _cell(trips) -> dict:
    return {"trades": len(trips), "net": _paisa(sum((t.net for t in trips), Decimal(0)))}


def _same_day(trips):
    return mx.same_day_trips(trips)


def produced(trades: list[dict], dimension: str):
    """What production says for one dimension, in the oracle's shape."""
    trips = reading.trips_of(trades)
    population = groups.POPULATION[dimension]
    chosen = _same_day(trips) if population == "same_day" else trips
    if dimension == "day_opened":
        return {
            d.trading_day: {"trades": d.trips, "net": _paisa(d.net)}
            for d in mx.daily_series(chosen)
        }
    if dimension == "day_closed":
        return {day: _cell(ts) for day, ts in api_numbers._closed_days(chosen).items()}
    if dimension == "hour":
        return {
            str(h.hour): {"trades": h.trips, "net": _paisa(h.net)}
            for h in mx.result_by_hour(chosen)
        }
    if dimension == "weekday":
        names = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
        out: dict[str, list] = {}
        for t in chosen:
            out.setdefault(names[t.entry_ts.weekday()], []).append(t)
        return {k: _cell(v) for k, v in out.items()}
    if dimension == "month":
        made = mx.months_made_money(trips)
        out = {}
        for t in chosen:
            out.setdefault(t.entry_ts.strftime("%Y-%m"), []).append(t)
        cells = {k: _cell(v) for k, v in out.items()}
        for period, did in made.months:
            assert (Decimal(cells[period]["net"]) > 0) == did
        return cells
    if dimension == "book":
        out = {}
        for t in chosen:
            out.setdefault(mx.trade_book(t), []).append(t)
        return {k: _cell(v) for k, v in out.items()}
    if dimension == "broker":
        by_id = {t["id"]: t["broker"] for t in trades}
        records = []
        for name in sorted({t["broker"] for t in trades}):
            records.append(
                ab.BrokerRecord(
                    key=name.lower(),
                    name=name,
                    trips=tuple(t for t in trips if by_id[t.trip_id] == name),
                )
            )
        combined = ab.combine(records)
        out = {}
        for t in combined.counted:
            out.setdefault(combined.broker_of(t), []).append(t)
        return {k: _cell(v) for k, v in out.items()}
    if dimension == "after":
        states = mx.previous_states(trips)
        out = {}
        by_trip = {t.trip_id: t for t in trips}
        for trip_id, state in states.items():
            out.setdefault(state, []).append(by_trip[trip_id])
        return {k: _cell(v) for k, v in out.items()}
    raise AssertionError(dimension)


@pytest.mark.parametrize("dimension", DIMENSIONS)
def test_the_oracle_equals_the_tables_worked_by_hand(dimension):
    assert groups.group(CASE["trades"], dimension) == CASE["expected"][dimension]


@pytest.mark.parametrize("dimension", DIMENSIONS)
def test_production_equals_the_oracle_on_the_hand_case(dimension):
    assert produced(CASE["trades"], dimension) == groups.group(CASE["trades"], dimension)


def test_the_scalars_worked_by_hand():
    want = CASE["scalars"]
    assert groups.months_made_money(CASE["trades"]) == want["months_made_money"]
    assert groups.usual_size(CASE["trades"]) == want["usual_size"]
    assert groups.charges_by_broker(CASE["trades"]) == want["charges_by_broker"]
    assert groups.previous_results(CASE["trades"]) == want["previous"]


def test_production_equals_the_scalars_on_the_hand_case():
    trips = reading.trips_of(CASE["trades"])
    same = _same_day(trips)
    made = mx.months_made_money(trips)
    assert {"made": made.made, "of": made.of} == CASE["scalars"]["months_made_money"]
    assert mx.usual_lots(same) == CASE["scalars"]["usual_size"]
    assert mx.previous_states(trips) == CASE["scalars"]["previous"]


# F3: a broker whose every trade was held past the day. Production counts every trade of that
# broker (``counted_of``: its same-day trades, or all of them when it has none); the definitions
# say same-day trades only. Ruled on TICKET-1371 (comment 19422): no same-day fallback; such a
# broker shows no behaviour figures, and the page says, in the existing not-enough state, that all
# of its trades were held past the day. Money figures still count every closed trade. Not fixed
# on this branch: it stays a strict expected failure until the fix lands. Such a broker is left
# out of the generated comparison and shown in the expected failure below.
ONE_HELD_TRADE = [
    {
        "id": "H1",
        "broker": "Zerodha",
        "instrument": "NIFTY",
        "segment": "OPT",
        "lots": 1,
        "entry": "2026-11-02T09:30:00+05:30",
        "exit": "2026-11-03T09:30:00+05:30",
        "gross": "100.00",
        "charges": "10.00",
    }
]


@pytest.mark.xfail(strict=True, reason="finding F3: a broker with only held trades is counted")
def test_f3_a_broker_with_only_held_trades():
    assert produced(ONE_HELD_TRADE, "broker") == groups.group(ONE_HELD_TRADE, "broker")


def _without_f3(trades, dimension, cells):
    if dimension != "broker":
        return cells
    same_day = {t["broker"] for t in trades if t["entry"][:10] == t["exit"][:10]}
    return {k: v for k, v in cells.items() if k in same_day}


@settings(max_examples=EXAMPLES, deadline=None, suppress_health_check=list(HealthCheck))
@given(reading.books())
def test_production_equals_the_oracle_on_generated_books_in_every_dimension(trades):
    for dimension in DIMENSIONS:
        ours = _without_f3(trades, dimension, produced(trades, dimension))
        assert ours == _without_f3(trades, dimension, groups.group(trades, dimension)), dimension
    trips = reading.trips_of(trades)
    assert mx.usual_lots(_same_day(trips)) == groups.usual_size(trades)
    assert mx.previous_states(trips) == groups.previous_results(trades)
    made = mx.months_made_money(trips)
    assert {"made": made.made, "of": made.of} == groups.months_made_money(trades)


# Shares and ETFs: the book a first mutation run found nothing looking at (trade_book's equity
# branch). Worked by hand, never from program output:
#   S1 RELIANCE share  gross  200.00 charges 20.00 net  180.00
#   S2 TCS share       gross -150.00 charges 15.00 net -165.00
#   F1 NIFTY future    gross  500.00 charges 30.00 net  470.00
#   O1 NIFTY option    gross  100.00 charges 10.00 net   90.00
#   Stocks and ETFs: 180.00 - 165.00 = 15.00 over 2;  Futures: 470.00 over 1;
#   NIFTY options: 90.00 over 1.  Shares are not lots: the usual size reads O1 alone, 1.
SHARES = [
    {
        "id": i,
        "broker": "Zerodha",
        "instrument": name,
        "segment": segment,
        "lots": 1,
        "entry": f"2026-11-0{n}T09:30:00+05:30",
        "exit": f"2026-11-0{n}T10:00:00+05:30",
        "gross": gross,
        "charges": charges,
    }
    for n, (i, name, segment, gross, charges) in enumerate(
        [
            ("S1", "RELIANCE", "EQ", "200.00", "20.00"),
            ("S2", "TCS", "EQ", "-150.00", "15.00"),
            ("F1", "NIFTY", "FUT", "500.00", "30.00"),
            ("O1", "NIFTY", "OPT", "100.00", "10.00"),
        ],
        start=2,
    )
]
SHARES_BY_HAND = {
    "Stocks and ETFs": {"trades": 2, "net": "15.00"},
    "Futures": {"trades": 1, "net": "470.00"},
    "NIFTY options": {"trades": 1, "net": "90.00"},
}


def test_a_share_is_in_stocks_and_etfs_by_hand():
    assert groups.group(SHARES, "book") == SHARES_BY_HAND
    assert groups.usual_size(SHARES) == 1


def test_production_puts_a_share_in_stocks_and_etfs():
    assert produced(SHARES, "book") == SHARES_BY_HAND
    assert mx.usual_lots(_same_day(reading.trips_of(SHARES))) == 1
