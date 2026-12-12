"""Two trades that closed the same way read "Both", not "All two" (TICKET-1177).

Gate: a period of two trades that both closed the same way reads "Both closed down."
or "Both closed up."; three or more read "All three ..." as before. The expected
sentences are typed from the ticket's gate, not from the program's output. Figures are
invented and summed by hand: 40 + 60 = 100; 40 + 60 + 50 = 150.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from services.production.journal import periods as pd
from services.production.journal import prose
from services.production.journal import sections as sec
from services.production.mirror.metrics import Trip
from services.shared.schemas import scope_v1 as s


def _trip(name: str, opened: str, net: int) -> Trip:
    entry = datetime.fromisoformat(opened)
    exit_ = entry.replace(minute=entry.minute + 10)
    return Trip(
        trip_id=name,
        symbol="OPT",
        trading_day=entry.date().isoformat(),
        entry_ts=entry,
        exit_ts=exit_,
        holding_seconds=600,
        net=Decimal(net),
        lots=1,
        risk_unit_source=s.RiskUnitSourceV1.PREMIUM_PAID,
    )


def _summary(*trips: Trip) -> str:
    period = pd.Period(
        unit=s.JournalUnit.DAY,
        period_start=trips[0].trading_day,
        period_end=trips[0].trading_day,
        trips=tuple(trips),
        complete=True,
    )
    facts = sec.build(period, history=list(trips), fees_available=False)
    return prose.render(facts).split("\n\n")[0]


def test_two_trades_both_closed_down():
    summary = _summary(
        _trip("a", "2024-03-04T09:10:00", -40), _trip("b", "2024-03-04T14:00:00", -60)
    )
    assert "Net −₹100. Both closed down." in summary
    assert "All two" not in summary


def test_two_trades_both_closed_up():
    summary = _summary(_trip("a", "2024-03-04T09:10:00", 40), _trip("b", "2024-03-04T14:00:00", 60))
    assert "Net +₹100. Both closed up." in summary
    assert "All two" not in summary


def test_three_trades_still_read_all_three():
    summary = _summary(
        _trip("a", "2024-03-04T09:10:00", -40),
        _trip("b", "2024-03-04T11:00:00", -60),
        _trip("c", "2024-03-04T14:00:00", -50),
    )
    assert "Net −₹150. All three closed down." in summary
    assert "Both" not in summary
