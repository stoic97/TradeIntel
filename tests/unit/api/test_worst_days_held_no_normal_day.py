"""Worst days never compares with a normal day that does not exist [TICKET-1172].

Every trade below is synthetic and hand-written. The normal day is counted on same-day trades
only. A record where every position was held past its day has none, so the normal day is 0 and
every day's count is above it. The page must say nothing that compares a day with a normal day.

TICKET-1418 (rikk as founder, 23 Dec 2026): the worst days read same-day trades only, so a record
where every position was held past its day has no worst day either; the page says how many
positions were left out.

Held record, worked by hand. Every trade enters on its day and closes the next morning, so no
trade closes on the date it opened and the same-day list is empty:

    day          trades   nets          net
    2025-03-03   2        -100 -100     -200
    2025-03-04   2        -200 -100     -300
    2025-03-05   2        -300 -100     -400
    2025-03-06   2        -400 -100     -500
    2025-03-07   2        -500 -100     -600
    2025-03-10 to 2025-03-14, one trade of +10 each, so +50 in all.

The same-day control is the same five worst days, then six quiet days (10 to 14 and 17 March),
one trade of +10 each. Trades per day, sorted: 1 1 1 1 1 1 2 2 2 2 2. Eleven days, so the median
is the sixth, 1. The normal day is exactly 1 and every worst day (2 trades) is above it.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal

from services.production.api import scope_facts as SF
from services.production.mirror import metrics as mx
from services.shared.schemas import scope_v1 as s
from tests.helpers.scope_chapters import readable
from tests.helpers.scope_facts import fact_page


def _trade(day: str, at: str, n: int, net: int, held: bool, symbol: str = "CRUDEOIL") -> mx.Trip:
    start = datetime.fromisoformat(f"{day}T{at}:00+05:30") + timedelta(minutes=10 * n)
    end = start + (timedelta(days=1) if held else timedelta(minutes=5))
    return mx.Trip(
        f"{day}-{n}",
        symbol,
        day,
        start,
        end,
        int((end - start).total_seconds()),
        Decimal(net),
        1,
        s.RiskUnitSourceV1.PREMIUM_PAID,
        is_option=True,
    )


def _day(day: str, at: str, nets: list[int], held: bool, symbol: str = "CRUDEOIL") -> list[mx.Trip]:
    return [_trade(day, at, n, net, held, symbol) for n, net in enumerate(nets)]


def _record(
    held: bool, quiet_days: tuple[str, ...] = ("10", "11", "12", "13", "14")
) -> list[mx.Trip]:
    worst = [
        *_day("2025-03-03", "18:05", [-100, -100], held),
        *_day("2025-03-04", "18:30", [-200, -100], held),
        *_day("2025-03-05", "19:00", [-300, -100], held),
        *_day("2025-03-06", "17:10", [-400, -100], held),
        *_day("2025-03-07", "20:00", [-500, -100], held),
    ]
    quiet = [t for d in quiet_days for t in _day(f"2025-03-{d}", "09:20", [10], held, "NIFTY")]
    return worst + quiet


HELD = _record(held=True)
SAME_DAY = _record(held=False, quiet_days=("10", "11", "12", "13", "14", "17"))


def test_the_fixture_has_no_same_day_trade_and_so_no_worst_day():
    assert mx.same_day_trips(HELD) == []
    assert mx.worst_day_blocks(HELD) == ()
    assert SF.record_context(HELD)["days"].normal_day == 0


def test_a_held_record_never_prints_a_normal_day_of_0():
    page = readable(fact_page("worst-days", HELD))
    assert "normal day of 0" not in page
    assert not [
        line for line in SF.worst_days_in_common(SF.record_context(HELD)) if "normal day" in line
    ]


def test_a_held_record_compares_no_day_with_a_normal_day():
    """The in-common sentence and each day block's "times your normal day" are both silent."""
    page = readable(fact_page("worst-days", HELD))
    assert "normal day" not in page
    assert "more trades than" not in page


def test_a_held_record_says_nothing_is_shared_and_how_many_were_left_out():
    """No day is counted, so nothing is shared. The 15 held positions (ten on the first five days,
    one on each of the other five) are said."""
    assert SF.worst_days_in_common(SF.record_context(HELD)) == []
    page = readable(fact_page("worst-days", HELD))
    assert "of your worst days" not in page
    assert "15 positions held past the day are not counted here." in page


def test_a_same_day_record_says_the_sentence_exactly_as_before():
    """Same-day trades: the normal day is one trade and all five worst days had two."""
    ctx = SF.record_context(SAME_DAY)
    assert ctx["days"].normal_day == 1
    assert (
        "All 5 of your worst days had more trades than your normal day of 1."
        in SF.worst_days_in_common(ctx)
    )
    assert "All 5 of your worst days had more trades than your normal day of 1." in readable(
        fact_page("worst-days", SAME_DAY)
    )
