"""TICKET-1368: the trades list takes a from/to range of trading days, inclusive.

Home's "Your last 30 trading days" figures open their trades through it, so the list it opens
must head itself with the same total the figure prints (``printed_sum``), alone, with the book
filter and with same-day scoping. A bad date is ignored, as a stale filter is.

Made-up record, worked by hand. By the trading day each trade was opened:
     6 Mar  p NIFTY      +70                        same day
     9 Mar  e NIFTY      +50                        same day
     9 Mar  a NIFTY     +500 (closed 10 Mar)        held past its day
    10 Mar  b BANKNIFTY +100                        same day
    10 Mar  c NIFTY     -300 (closed 11 Mar)        held past its day
    11 Mar  d NIFTY      -50                        same day
    12 Mar  q NIFTY      +20                        same day
9 Mar to 11 Mar:                 e a b c d   50 + 500 + 100 - 300 - 50 = +300
  same-day only:                 e b d       50 + 100 - 50             = +100
  NIFTY options only:            e a c d     50 + 500 - 300 - 50       = +200
  NIFTY options, same-day only:  e d         50 - 50                   =    0
9 Mar to 9 Mar:                  e a         50 + 500                  = +550
7 Mar to 8 Mar (a weekend):      nothing.
"""

from __future__ import annotations

import re
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import select

from services.production.api import scope_facts as SF
from services.production.api import scope_map as SM
from services.production.api import trade_list as TL
from services.production.db import models as m
from services.production.db.session import make_session
from services.production.mirror import loader
from services.production.mirror import metrics as mx
from services.shared.schemas import scope_v1 as s

IST = ZoneInfo("Asia/Kolkata")
D = Decimal


def trip(tid: str, symbol: str, opened: str, closed: str, net: str) -> mx.Trip:
    entry = datetime.fromisoformat(opened).replace(tzinfo=IST)
    leave = datetime.fromisoformat(closed).replace(tzinfo=IST)
    return mx.Trip(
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
        lines=(mx.TradeLine(symbol, "OPT", "Buy", 1, None, None, D(net)),),
    )


RECORD = [
    trip("p", "NIFTY", "2026-03-06T09:40", "2026-03-06T10:00", "70"),
    trip("e", "NIFTY", "2026-03-09T09:40", "2026-03-09T10:00", "50"),
    trip("a", "NIFTY", "2026-03-09T14:00", "2026-03-10T10:00", "500"),
    trip("b", "BANKNIFTY", "2026-03-10T09:40", "2026-03-10T10:00", "100"),
    trip("c", "NIFTY", "2026-03-10T14:00", "2026-03-11T10:00", "-300"),
    trip("d", "NIFTY", "2026-03-11T11:00", "2026-03-11T11:20", "-50"),
    trip("q", "NIFTY", "2026-03-12T09:30", "2026-03-12T09:50", "20"),
]
NIFTY = mx.trade_book(RECORD[0])


def listed(query: dict) -> tuple[dict, list[str]]:
    ctx = SF.record_context(RECORD)
    listing = TL.listing("risk", ctx, query, {})
    ids = [ctx["trips"][r["number"] - 1].trip_id for g in listing["groups"] for r in g["trades"]]
    assert len(ids) == listing["shown"]
    return listing, sorted(ids)


def header_total(listing: dict) -> Decimal:
    (group,) = listing["groups"]
    return group["net"]


RANGE = {"from": "2026-03-09", "to": "2026-03-11"}


@pytest.mark.parametrize(
    "extra, ids, total",
    [
        ({}, ["a", "b", "c", "d", "e"], D(300)),
        ({"same_day": "yes"}, ["b", "d", "e"], D(100)),
        ({"book": NIFTY}, ["a", "c", "d", "e"], D(200)),
        ({"book": NIFTY, "same_day": "yes"}, ["d", "e"], D(0)),
    ],
)
def test_a_range_keeps_its_trading_days_inclusive_and_heads_with_their_printed_sum(
    extra, ids, total
):
    listing, shown = listed({**RANGE, **extra})
    assert shown == ids
    assert listing["filtered"] and listing["total"] == len(RECORD)
    assert header_total(listing) == total  # by hand, in the docstring
    ctx = SF.record_context(RECORD)
    kept = [t for t in ctx["trips"] if t.trip_id in ids]
    assert header_total(listing) == SM.printed_sum(kept, SM.printed(ctx))


def test_one_day_is_a_range_of_its_own_and_reads_as_that_day():
    listing, shown = listed({"from": "2026-03-09", "to": "2026-03-09"})
    assert shown == ["a", "e"] and header_total(listing) == D(550)
    (group,) = listing["groups"]
    assert group["title"] == "09 Mar 2026"


def test_the_range_is_a_removable_filter_in_the_house_date_format():
    listing, _ = listed({**RANGE, "same_day": "yes"})
    (group,) = listing["groups"]
    assert group["title"] == "09 Mar 2026 – 11 Mar 2026 · Closed the day it opened"
    period = next(f for f in listing["filters"] if f["name"] == "from")
    assert period["label"] == "Period"
    assert period["choices"] == [
        {"value": "2026-03-09", "label": "09 Mar 2026 – 11 Mar 2026", "selected": True}
    ]
    assert period["hidden"] == {"to": "2026-03-11"}
    # Every link the page makes keeps the range: sorts and pages.
    for sort in listing["sorts"]:
        assert "from=2026-03-09" in sort["href"] and "to=2026-03-11" in sort["href"]
    assert listing["clear_href"] == "/mirror/fact/risk/trades"


def test_an_empty_range_says_so_and_stays_removable():
    listing, shown = listed({"from": "2026-03-07", "to": "2026-03-08"})
    assert shown == [] and listing["groups"] == []
    assert listing["filtered"]
    assert any(f["name"] == "from" for f in listing["filters"])


@pytest.mark.parametrize(
    "query",
    [
        {"from": "2026-02-30", "to": "2026-03-11"},
        {"from": "2026-03-09", "to": "tomorrow"},
        {"from": "20260309", "to": "20260311"},
        {"from": "2026-03-09T00:00", "to": "2026-03-11"},
        {"from": "２０２６-03-09", "to": "2026-03-11"},
        {"from": "2026-03-11", "to": "2026-03-09"},
        {"from": "2026-03-09"},
        {"to": "2026-03-11"},
        {"from": "", "to": "2026-03-11"},
    ],
)
def test_a_bad_date_is_ignored(query):
    listing, shown = listed(query)
    assert shown == sorted(t.trip_id for t in RECORD)
    assert not listing["filtered"]
    assert all(f["name"] != "from" for f in listing["filters"])


def test_range_href_names_the_parameters_home_links_with():
    assert TL.range_href("2026-03-09", "2026-03-11") == (
        "/mirror/fact/risk/trades?from=2026-03-09&to=2026-03-11"
    )
    assert TL.range_href("2026-03-09", "2026-03-11", same_day="yes") == (
        "/mirror/fact/risk/trades?from=2026-03-09&to=2026-03-11&same_day=yes"
    )


# ---------- through the route, on the 40-trip contract fixture ----------


def _days(engine) -> list[str]:
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader).order_by(m.Trader.id)).first()
        trips, _ = loader.load_for(sess, trader)
    return sorted({t.trading_day for t in trips})


def _said(html: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html))


def _day(iso: str) -> str:
    year, month, dom = iso.split("-")
    return f"{dom} {('Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec').split()[int(month) - 1]} {year}"


def test_the_page_draws_the_range_as_a_removable_period(client, engine):
    days = _days(engine)
    first, last = days[1], days[-2]
    html = client.get(f"/mirror/fact/risk/trades?from={first}&to={last}&same_day=yes").text
    said = _said(html)
    assert f"{_day(first)} – {_day(last)}" in said
    assert re.search(r'<select class="field__input" name="from">', html)
    assert f'<input type="hidden" name="to" value="{last}">' in html
    assert "Clear filters" in said


def test_a_bad_date_on_the_page_is_ignored_and_never_echoed(client):
    html = client.get("/mirror/fact/risk/trades?from=<b>x</b>&to=2026-99-99").text
    assert 'name="from"' not in html and 'name="to"' not in html
    assert "<b>x</b>" not in html and "&lt;b&gt;x" not in html and "2026-99-99" not in html


WORD = re.compile(r"[A-Za-z][A-Za-z']*")
MONTH_WORDS = set("Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split())


def test_the_range_brings_no_new_words(client, engine):
    """Against the whole list and the same list opened by an existing date filter (closed_day):
    the only words the range adds are the dates and "Period", the word the report's filter bar
    already says."""
    days = _days(engine)
    day = days[len(days) // 2]
    ranged = _said(client.get(f"/mirror/fact/risk/trades?from={day}&to={day}").text)
    closed = _said(client.get(f"/mirror/fact/risk/trades?closed_day={day}").text)
    whole = _said(client.get("/mirror/fact/risk/trades").text)
    known = set(WORD.findall(closed)) | set(WORD.findall(whole)) | MONTH_WORDS
    new = set(WORD.findall(ranged)) - known
    assert new <= {"Period"}, new
    bar = Path("services/production/api/templates/scope/_filter_bar.html").read_text()
    assert ">Period<" in bar
