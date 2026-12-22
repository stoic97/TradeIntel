"""TICKET-1289: one review across every broker he has.

rikk's founder ruling on 1280 (comment 18528) gives the definitions, written into
docs/product/definitions_v1.md section 18 as signed on this ticket (comments 18578 and 18579):
a day is one IST trading day across his brokers, and its result is the sum of each broker's net
for that day; each trip keeps the charges its own broker's rate table gave it, never mixed; every
book is named by its broker, "{broker} · {book}". Each broker's own review stays as it is.

The fixture below is worked by hand from those sentences, before any code ran:

  Zerodha  Z1  2026-11-02  NIFTY option   gross  1000.00  charges 40.00  net   960.00
  Zerodha  Z2  2026-11-03  NIFTY option   gross  -200.00  charges 20.00  net  -220.00
  Dhan     D1  2026-11-02  NIFTY option   gross  -500.00  charges 25.00  net  -525.00
  Dhan     D2  2026-11-02  CRUDEOIL opt.  gross   300.00  charges 12.00  net   288.00

  2026-11-02: 960.00 - 525.00 + 288.00 = 723.00 over 3 trades
  2026-11-03: -220.00 over 1 trade
  all of it:  723.00 - 220.00 = 503.00
  charges:    Zerodha 40.00 + 20.00 = 60.00; Dhan 25.00 + 12.00 = 37.00 (each its own, never mixed)
  books:      "Zerodha · NIFTY options" 960.00 - 220.00 = 740.00
              "Dhan · NIFTY options"    -525.00
              "Dhan · Crude options"     288.00

With Zerodha holding one overnight (Z3, BANKNIFTY, opened 2 Nov 15:00, closed 3 Nov; gross 500.00,
charges 30.00, net 470.00), its own review counts its same-day trades and says Z3 apart:

  2026-11-02: still 723.00 over 3 trades (not 723.00 + 470.00 = 1193.00 over 4)
  all of it:  still 503.00;  held: 1
  books:      no "Zerodha · BANKNIFTY options" (its one trip is held)
  charges:    Zerodha 60.00 + 30.00 = 90.00 (its own review's charges are every trip's); Dhan 37.00
"""

from __future__ import annotations

import re
from dataclasses import replace
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from services.production.mirror import metrics as mx
from services.shared.schemas import scope_v1 as s

try:  # imported here so a missing module fails each test on its assertion, not on collection
    from services.production.mirror import across_brokers as ab
except ImportError:  # pragma: no cover - RED only
    ab = None

IST = ZoneInfo("Asia/Kolkata")
REPO = Path(__file__).resolve().parents[3]
SIGNED = (
    "A record that spans his brokers is the trips of each broker's own record, together, and "
    "nothing else. A day is one IST trading day across all his brokers: the day's result is the "
    "sum of each broker's net for that day. Each trip keeps the charges its own broker's rate "
    "table gave it when that broker's record was read; combining never works charges out again "
    'and never mixes two brokers\' rates. Every book is named by its broker, "{broker} · {book}". '
    "Each broker's own review stays as it is: the combined review is an addition, not a "
    "replacement."
)


def _trip(trip_id: str, day: str, hour: int, symbol: str, gross: str, net: str) -> mx.Trip:
    entry = datetime.fromisoformat(f"{day}T{hour:02d}:15:00").replace(tzinfo=IST)
    return mx.Trip(
        trip_id=trip_id,
        symbol=symbol,
        trading_day=day,
        entry_ts=entry,
        exit_ts=entry + timedelta(minutes=20),
        holding_seconds=1200,
        net=Decimal(net),
        lots=1,
        risk_unit_source=s.RiskUnitSourceV1.DECLARED_BUDGET,
        is_option=True,
        gross=Decimal(gross),
    )


ZERODHA = (
    _trip("T1", "2026-11-02", 9, "NIFTY", "1000.00", "960.00"),
    _trip("T2", "2026-11-03", 10, "NIFTY", "-200.00", "-220.00"),
)
DHAN = (
    _trip("T1", "2026-11-02", 11, "NIFTY", "-500.00", "-525.00"),  # same id as Zerodha's T1
    _trip("T2", "2026-11-02", 13, "CRUDEOIL", "300.00", "288.00"),
)


def _both():
    assert ab is not None, "services.production.mirror.across_brokers does not exist yet"
    return ab.combine(
        [
            ab.BrokerRecord(key="zerodha", name="Zerodha", trips=ZERODHA),
            ab.BrokerRecord(key="dhan", name="Dhan", trips=DHAN),
        ]
    )


# ---------- gate 4: the hand-worked figures ----------


def test_a_day_is_the_sum_of_each_brokers_net_that_day():
    days = {d.trading_day: (d.net, d.trips) for d in _both().days()}
    assert days == {
        "2026-11-02": (Decimal("723.00"), 3),
        "2026-11-03": (Decimal("-220.00"), 1),
    }


def test_the_whole_is_the_sum_worked_by_hand():
    assert sum((t.net for t in _both().trips), Decimal(0)) == Decimal("503.00")


HELD = replace(
    _trip("T3", "2026-11-02", 15, "BANKNIFTY", "500.00", "470.00"),
    exit_ts=datetime(2026, 11, 3, 9, 30, tzinfo=IST),
    holding_seconds=66900,
)


def _held_overnight():
    assert ab is not None, "services.production.mirror.across_brokers does not exist yet"
    return ab.combine(
        [
            ab.BrokerRecord(key="zerodha", name="Zerodha", trips=(*ZERODHA, HELD)),
            ab.BrokerRecord(key="dhan", name="Dhan", trips=DHAN),
        ]
    )


def test_a_position_held_past_the_day_is_in_no_day_no_whole_and_no_book():
    combined = _held_overnight()
    days = {d.trading_day: (d.net, d.trips) for d in combined.days()}
    assert days == {
        "2026-11-02": (Decimal("723.00"), 3),
        "2026-11-03": (Decimal("-220.00"), 1),
    }
    assert combined.whole() == Decimal("503.00")
    assert "Zerodha · BANKNIFTY options" not in combined.books()
    assert [combined.source_id(t) for t in combined.held] == ["T3"]
    assert len(combined.trips) == 5 and len(combined.counted) == 4


def test_a_combined_day_is_each_brokers_own_same_day_day_added():
    """Each broker's own day is its same-day trades' (``mx.same_day_trips``); the page's is those
    added, a broker holding overnight or not."""
    own: dict[str, Decimal] = {}
    for trips in ((*ZERODHA, HELD), DHAN):
        for d in mx.daily_series(mx.same_day_trips(list(trips))):
            own[d.trading_day] = own.get(d.trading_day, Decimal(0)) + d.net
    assert {d.trading_day: d.net for d in _held_overnight().days()} == own


def test_a_held_positions_charges_stay_in_its_brokers_charges():
    assert _held_overnight().charges_by_broker() == {
        "Zerodha": Decimal("90.00"),
        "Dhan": Decimal("37.00"),
    }


def test_a_broker_whose_every_trade_was_held_has_nothing_set_apart():
    """As its own review: with every trade held past the day, every trade is counted."""
    assert ab is not None
    combined = ab.combine([ab.BrokerRecord(key="zerodha", name="Zerodha", trips=(HELD,))])
    assert combined.held == () and combined.whole() == Decimal("470.00")


def test_each_brokers_charges_stay_its_own():
    assert _both().charges_by_broker() == {"Zerodha": Decimal("60.00"), "Dhan": Decimal("37.00")}


def test_a_broker_with_a_trip_that_has_no_gross_has_no_charges_figure():
    """Never a sum that leaves a trip out: that broker's charges are not known, the other's are."""
    assert ab is not None, "services.production.mirror.across_brokers does not exist yet"
    no_gross = (replace(_trip("T9", "2026-11-03", 12, "NIFTY", "0", "-10.00"), gross=None),)
    combined = ab.combine(
        [
            ab.BrokerRecord(key="zerodha", name="Zerodha", trips=ZERODHA + no_gross),
            ab.BrokerRecord(key="dhan", name="Dhan", trips=DHAN),
        ]
    )
    assert combined.charges_by_broker() == {"Zerodha": None, "Dhan": Decimal("37.00")}


def test_no_trip_is_charged_again_when_combined():
    """Each trip's net is the one its own broker's record gave it: combining never re-prices."""
    combined = _both()
    by_source = {("Zerodha", t.trip_id): t for t in ZERODHA} | {
        ("Dhan", t.trip_id): t for t in DHAN
    }
    for trip in combined.trips:
        source = by_source[(combined.broker_of(trip), combined.source_id(trip))]
        assert (trip.gross, trip.net) == (source.gross, source.net)


def test_every_book_is_named_by_its_broker():
    books = {name: sum((t.net for t in ts), Decimal(0)) for name, ts in _both().books().items()}
    assert books == {
        "Zerodha · NIFTY options": Decimal("740.00"),
        "Dhan · NIFTY options": Decimal("-525.00"),
        "Dhan · Crude options": Decimal("288.00"),
    }
    for name in books:
        assert re.match(r"^(Zerodha|Dhan) · ", name), name


def test_two_brokers_with_the_same_trip_id_stay_two_trips():
    combined = _both()
    assert len(combined.trips) == 4
    assert len({t.trip_id for t in combined.trips}) == 4


def test_a_broker_given_twice_is_refused():
    assert ab is not None, "services.production.mirror.across_brokers does not exist yet"
    with pytest.raises(ValueError):
        ab.combine(
            [
                ab.BrokerRecord(key="dhan", name="Dhan", trips=DHAN),
                ab.BrokerRecord(key="dhan", name="Dhan", trips=DHAN),
            ]
        )


# ---------- gate 5's golden is in tests/reproducibility/test_golden_across_brokers.py ----------


def test_the_combined_days_match_the_existing_day_rule():
    """One day rule: the combined days are mx.daily_series over the counted trips."""
    combined = _held_overnight()
    assert combined.days() == mx.daily_series(list(combined.counted))


# ---------- gate 1 and the words ----------


def test_the_definition_is_in_definitions_v1_as_signed():
    text = (REPO / "docs/product/definitions_v1.md").read_text(encoding="utf-8")
    assert "## 18. One review across his brokers" in text
    flat = " ".join(text.split())
    assert " ".join(SIGNED.split()) in flat


def test_the_labels_are_the_signed_words():
    assert ab is not None, "services.production.mirror.across_brokers does not exist yet"
    assert ab.ALL_BROKERS == "All my brokers"
    assert ab.book_name("Zerodha", "NIFTY options") == "Zerodha · NIFTY options"
