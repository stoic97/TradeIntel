"""TICKET-1311: Your calendar marks the days his own contracts expired, and lists them.

The expiry dates come only from his own contracts in the record (the trade list's expiry lookup),
never from a guessed exchange schedule. A day a contract of his expired carries the underlying's
name as a word in its cell, so the mark is never colour alone. Under the calendar, a short list
names each such day, the contracts of his that expired on it, and a link to those trades.

Every trade here is made up. Expected tags, worked by hand from the fixture below:
    6 Jan (Tue)   NIFTY    a weekly option, closed on its own expiry day
    8 Jan (Thu)   SENSEX   a weekly option closed the day before; no trade closed on the 8th
   27 Jan (Tue)   NIFTY    the monthly option, closed the day before it expired
   12 Jan         none     shares: no expiry
No other day carries a tag.
"""

from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from services.production.api import numbers as N
from services.production.api import trade_list as TL
from services.production.api.app import TEMPLATES
from services.production.mirror import loader
from services.production.mirror import metrics as mx
from services.shared.schemas import scope_v1 as s

IST = ZoneInfo("Asia/Kolkata")
D = Decimal

# The words, typed from the D9 request on the ticket (comment 18636; signed by rikk, 18637).
LEGEND = "A name in a day, such as NIFTY, marks a day a contract of yours on it expired."
HEADING = "Your expiry days"
OPEN = "Open those trades"


def _option(tid: str, symbol: str, opened: str, closed: str, strike: int, kind: str, net: int):
    entry = datetime.fromisoformat(opened).replace(tzinfo=IST)
    leave = datetime.fromisoformat(closed).replace(tzinfo=IST)
    line = mx.TradeLine(
        symbol,
        "OPT",
        "Buy",
        1,
        D(10),
        D(12),
        D(net),
        strike=D(strike),
        option_type=kind,
        entry_ts=entry,
    )
    trip = mx.Trip(
        trip_id=tid,
        symbol=symbol,
        trading_day=entry.date().isoformat(),
        entry_ts=entry,
        exit_ts=leave,
        holding_seconds=int((leave - entry).total_seconds()),
        net=D(net),
        lots=1,
        risk_unit_source=s.RiskUnitSourceV1.PREMIUM_PAID,
        is_option=True,
        lines=(line,),
    )
    return trip, line


def _share(tid: str, opened: str, closed: str, net: int) -> mx.Trip:
    entry = datetime.fromisoformat(opened).replace(tzinfo=IST)
    leave = datetime.fromisoformat(closed).replace(tzinfo=IST)
    return mx.Trip(
        trip_id=tid,
        symbol="WIDGET",
        trading_day=entry.date().isoformat(),
        entry_ts=entry,
        exit_ts=leave,
        holding_seconds=int((leave - entry).total_seconds()),
        net=D(net),
        lots=1,
        risk_unit_source=s.RiskUnitSourceV1.PREMIUM_PAID,
        is_option=False,
        lines=(mx.TradeLine("WIDGET", "EQ", "Buy", 5, D(10), D(11), D(net), entry_ts=entry),),
    )


def fixture():
    a, la = _option("a", "NIFTY", "2026-01-05T10:00", "2026-01-06T11:00", 200, "CE", 50)
    b, lb = _option("b", "SENSEX", "2026-01-07T10:00", "2026-01-07T12:00", 700, "PE", -30)
    c, lc = _option("c", "NIFTY", "2026-01-26T10:00", "2026-01-26T14:00", 210, "CE", 20)
    e = _share("e", "2026-01-12T10:00", "2026-01-12T11:00", 5)
    expiries = {
        loader.expiry_key(la): date(2026, 1, 6),
        loader.expiry_key(lb): date(2026, 1, 8),
        loader.expiry_key(lc): date(2026, 1, 27),
    }
    return [a, b, c, e], expiries


def _cells(view):
    for m in view["months"]:
        for week in m["weeks"]:
            for c in week:
                if c:
                    yield c


def test_exactly_the_days_his_contracts_expired_carry_the_underlying_as_a_word():
    trips, expiries = fixture()
    view = N.calendar(trips, expiries=expiries)
    tagged = {c["iso"]: c["expiry"] for c in _cells(view) if c["expiry"]}
    assert tagged == {
        "2026-01-06": ("NIFTY",),
        "2026-01-08": ("SENSEX",),
        "2026-01-27": ("NIFTY",),
    }


def test_without_an_expiry_lookup_no_day_is_tagged():
    trips, _ = fixture()
    view = N.calendar(trips)
    assert not any(c["expiry"] for c in _cells(view))
    assert view["expiry_days"] == []


def test_the_list_names_each_day_his_contracts_and_opens_those_trades():
    trips, expiries = fixture()
    days = N.calendar(trips, expiries=expiries)["expiry_days"]
    assert [d["iso"] for d in days] == ["2026-01-27", "2026-01-08", "2026-01-06"]
    assert [d["contracts"] for d in days] == [
        ["NIFTY 210 CE"],
        ["SENSEX 700 PE"],
        ["NIFTY 200 CE"],
    ]
    for d in days:
        assert f"expired_on={d['iso']}" in d["href"]


def test_the_expired_on_filter_keeps_exactly_that_days_contracts():
    trips, expiries = fixture()
    filt = next(f for f in TL.FILTERS if f.name == "expired_on")
    chosen = {t.trip_id: filt.read(t, expiries) for t in trips}
    assert chosen["a"][1] == "2026-01-06"
    assert chosen["b"][1] == "2026-01-08"
    assert chosen["c"][1] == "2026-01-27"
    assert chosen["e"] is None


def _render(view) -> str:
    return TEMPLATES.env.get_template("_calendar.html").render(calendar=view)


def test_the_page_shows_the_tag_in_the_cell_the_legend_and_the_list():
    trips, expiries = fixture()
    html = _render(N.calendar(trips, expiries=expiries))
    assert LEGEND in html
    assert HEADING in html
    assert html.count(OPEN) == 3
    cell_tags = re.findall(r'class="cal__expiry"[^>]*>([^<]+)<', html)
    assert sorted(cell_tags) == ["NIFTY", "NIFTY", "SENSEX"]


def test_a_record_with_no_contract_expiry_shows_no_legend_and_no_list():
    trips, _ = fixture()
    html = _render(N.calendar(trips))
    assert LEGEND not in html
    assert HEADING not in html


def test_no_cause_or_verdict_word_beside_an_expiry():
    trips, expiries = fixture()
    html = _render(N.calendar(trips, expiries=expiries)).lower()
    for word in ("because", "should", "best", "worst", "leak", "pattern", "risky"):
        assert word not in html
