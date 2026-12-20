"""TICKET-1293: the fall from a peak is named in desk terms: "Your max drawdown (peak to trough)".

The maths is unchanged. On the desk-terms ticket (comment 18608, signed in 18609) the heading, the
caption, the link and the empty line took the desk name, and the days below the peak are said as
"Time to recover: {n} trading days" once he is back at that peak, or "{n} trading days below that
peak so far" while he is not.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from decimal import Decimal

from services.production.api import scope_facts as SF
from services.production.api import trade_list as TL
from services.production.mirror import metrics as mx
from services.shared.schemas import scope_v1 as s
from tests.helpers.scope_chapters import readable
from tests.helpers.scope_facts import fact_page

D = Decimal
DAYS = [date(2026, 3, 2) + timedelta(days=n) for n in range(5)] + [date(2026, 3, 9)]


def trip(n: int, net: int) -> mx.Trip:
    opened = datetime.fromisoformat(f"{DAYS[n].isoformat()}T10:00:00+05:30")
    line = mx.TradeLine("NIFTY", "OPT", "Buy", 75, D(100), D(100), D(net), entry_ts=opened)
    return mx.Trip(
        trip_id=f"t{n}",
        symbol="NIFTY",
        trading_day=DAYS[n].isoformat(),
        entry_ts=opened,
        exit_ts=opened + timedelta(minutes=10),
        holding_seconds=600,
        net=D(net),
        lots=1,
        risk_unit_source=s.RiskUnitSourceV1.PREMIUM_PAID,
        is_option=True,
        lines=(line,),
    )


# The same three records as the drawdown's own tests, worked by hand there.
RECOVERED = [trip(0, 1000), trip(1, -400), trip(2, -300), trip(3, 200), trip(4, 600), trip(5, -100)]
OPEN = [trip(0, 500), trip(1, 500), trip(2, -800), trip(3, 300)]
NO_FALL = [trip(0, 100), trip(1, 200), trip(2, 300)]

# The signed words, typed from comment 18608 (signed in 18609).
HEADING = "Your max drawdown (peak to trough)"
CAPTION = "Your running net after charges, trade by trade. The shaded stretch is your max drawdown."
LINK = "See the trades in this drawdown"
NONE = "No drawdown from a peak in this period"


def test_a_recovered_drawdown_says_its_time_to_recover():
    text = readable(fact_page("money", RECOVERED))
    assert HEADING in text and CAPTION in text and LINK in text
    # Recovered: 4 trading days from the day after the peak to the day back at it (by hand).
    assert "Time to recover: 4 trading days" in text
    assert "deepest fall" not in text.lower()


def test_an_open_drawdown_says_the_days_so_far():
    text = readable(fact_page("money", OPEN))
    assert "2 trading days below that peak so far" in text
    assert "Time to recover" not in text


def test_no_drawdown_is_said_plainly():
    assert NONE in readable(fact_page("money", NO_FALL))


def test_the_trade_list_names_the_drawdown():
    got = TL.listing("risk", SF.record_context(RECOVERED), {"fall": "deepest"}, {})
    labels = [c["label"] for f in got["filters"] if f["name"] == "fall" for c in f["choices"]]
    assert labels == ["In your max drawdown"]
