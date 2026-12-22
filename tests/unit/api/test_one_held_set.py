"""TICKET-1376: "held past the day" is one set of positions on every page.

The ruling (rikk, as founder): every position closed on a later day than it opened, all books,
stocks included (1026). The clock hero's held line counted options and futures only ("Held
overnight", shares "counted apart"), so it said 2 where Home said 4. It now counts the one set,
and where it shows a part of it (a report filter), it says so against the whole: "N of your M
positions held past the day".

Every trade here is made up and the expected values are worked by hand in the comments.
"""

from __future__ import annotations

import re
from datetime import datetime
from decimal import Decimal
from html import unescape
from urllib.parse import parse_qs, urlparse
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

from services.production.api import numbers as N
from services.production.api import scope_facts as SF
from services.production.api import scope_map as SM
from services.production.api import trade_list as TL
from services.production.api.app import create_app
from services.production.mirror import loader
from services.production.mirror import metrics as mx
from services.shared.schemas import scope_v1 as s
from tests.helpers.form_token import token_for
from tests.helpers.upload import sign_up

IST = ZoneInfo("Asia/Kolkata")
D = Decimal


def trip(
    tid: str, opened: str, closed: str, net: str, segment: str = "OPT", symbol: str = "NIFTY"
) -> mx.Trip:
    entry = datetime.fromisoformat(opened).replace(tzinfo=IST)
    leave = datetime.fromisoformat(closed).replace(tzinfo=IST)
    line = mx.TradeLine(symbol, segment, "Buy", 75, None, None, D(net), entry_ts=entry)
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
        is_option=segment == "OPT",
        lines=(line,),
    )


# Same-day (10): eight NIFTY options, one CRUDEOIL future, one TATASTEEL share.
# Held past the day (4), each closed on a later day than it opened:
#   o1  NIFTY option   2 Feb 14:00 -> 3 Feb 10:00   -250
#   f1  CRUDEOIL fut   3 Feb 22:00 -> 4 Feb 10:00    -60
#   s1  TATASTEEL      5 Jan 10:00 -> 4 Feb 11:00  +5,000   (a share)
#   s2  WIDGETCO       2 Feb 10:30 -> 6 Feb 11:00    +400   (a share)
# The old clock hero counted o1 and f1 only (2) and set s1, s2 and the same-day share apart.
RECORD = [
    trip("a1", "2026-02-02T09:20", "2026-02-02T09:40", "-100"),
    trip("a2", "2026-02-02T10:10", "2026-02-02T10:30", "300"),
    trip("b1", "2026-02-03T09:50", "2026-02-03T10:20", "-200"),
    trip("b2", "2026-02-03T11:00", "2026-02-03T11:30", "150"),
    trip("c1", "2026-02-04T11:00", "2026-02-04T11:20", "500"),
    trip("c2", "2026-02-04T13:00", "2026-02-04T13:10", "-80"),
    trip("d1", "2026-02-05T09:15", "2026-02-05T09:45", "-40"),
    trip("d2", "2026-02-05T10:15", "2026-02-05T10:45", "90"),
    trip("e1", "2026-02-02T09:10", "2026-02-02T11:10", "-50", "FUT", "CRUDEOIL"),
    trip("e2", "2026-02-06T10:00", "2026-02-06T14:00", "30", "EQ", "TATASTEEL"),
    trip("o1", "2026-02-02T14:00", "2026-02-03T10:00", "-250"),
    trip("f1", "2026-02-03T22:00", "2026-02-04T10:00", "-60", "FUT", "CRUDEOIL"),
    trip("s1", "2026-01-05T10:00", "2026-02-04T11:00", "5000", "EQ", "TATASTEEL"),
    trip("s2", "2026-02-02T10:30", "2026-02-06T11:00", "400", "EQ", "WIDGETCO"),
]
HELD = 4
SAME_DAY = 10


def _query(href: str) -> dict:
    return {k: v[0] for k, v in parse_qs(urlparse(href).query).items()}


def _listed(href: str) -> int:
    return TL.listing("risk", SF.record_context(RECORD), _query(href), {})["shown"]


# ---------- gate 1: one set, every book, shares included ----------


def test_the_one_set_is_every_position_closed_on_a_later_day():
    held = mx.held_past_day(RECORD)
    assert held.count == HELD
    assert {t.trip_id for t in held.trips} == {"o1", "f1", "s1", "s2"}
    assert len(mx.same_day_trips(RECORD)) == SAME_DAY


def test_the_held_filter_puts_every_trade_in_one_of_its_two_rows_shares_included():
    for t in RECORD:
        chosen = TL.overnight(t, {})
        assert chosen is not None, t.trip_id
        assert chosen[1] == ("same-day" if t.closed_same_day else "overnight"), t.trip_id
    assert TL.OVERNIGHTS[0][2] == "Held past the day"


def test_the_held_rows_are_the_one_set_and_the_same_day_trades():
    view = N.overnight(RECORD)
    printed = SM.trade_nets(RECORD)
    held, same = mx.held_past_day(RECORD), mx.same_day_trips(RECORD)
    assert [(r["name"], r["trades"]) for r in view["rows"]] == [
        ("Held past the day", HELD),
        ("Closed the same day", SAME_DAY),
    ]
    # Each row's figure is the total of the trades it opens, each as printed.
    assert view["rows"][0]["net"] == SM.printed_sum(held.trips, printed)
    assert view["rows"][1]["net"] == SM.printed_sum(same, printed)
    assert [_listed(r["href"]) for r in view["rows"]] == [HELD, SAME_DAY]
    assert "shares" not in view


def test_the_longest_hold_counts_a_share_too():
    # s1: 5 Jan to 4 Feb, 30 days; it opens the one trade held that long.
    view = N.overnight(RECORD)
    assert view["longest"] == 30
    assert _query(view["longest_href"]) == {"held_days": "30"}
    assert _listed(view["longest_href"]) == 1


# ---------- gates 2 and 3: the same count on every page that names held positions ----------


@pytest.fixture()
def reader(engine, monkeypatch):
    client = sign_up(TestClient(create_app()), engine, "H-1", "heldreader")
    client.post("/upload/demo", data={"csrf_token": token_for(client)})
    real = loader.load_for
    monkeypatch.setattr(
        loader, "load_for", lambda sess, trader, imp=None: (RECORD, real(sess, trader)[1])
    )
    return client


def plain(html: str) -> str:
    said = " ".join(unescape(re.sub(r"<[^>]+>", " ", html)).split())
    return re.sub(r" ([,.:])", r"\1", said)


def section(html: str, marker: str) -> str:
    at = html.index(marker)
    start = html.rindex("<", 0, at)
    tag = re.match(r"<(\w+)", html[start:]).group(1)
    depth = 0
    for m in re.finditer(rf"<(/?){tag}\b[^>]*>", html[start:]):
        depth += -1 if m.group(1) else 1
        if depth == 0:
            return html[start : start + m.end()]
    return html[start:]


HELD_SAID = (
    re.compile(r"(\d+) positions? held past the day"),
    re.compile(r"Held past the day: (\d+) positions?"),
    re.compile(r"(\d+) positions? you held past the day"),
)


def _counts(said: str) -> set[int]:
    return {int(n) for pattern in HELD_SAID for n in pattern.findall(said)}


def test_home_the_clock_hero_and_every_held_page_give_one_count(reader):
    # Home and Scope home print no held count of their own today; whatever they name of held
    # positions is the one set, in its own words. Scope home names the clock hero's held block.
    for path in ("/", "/mirror"):
        home = plain(reader.get(path).text)
        assert _counts(home) <= {HELD}, path
        assert "overnight" not in home.lower(), path
    assert "Held past the day" in plain(reader.get("/mirror").text)
    for path in (
        "/mirror/chapter/1",  # the money card: "Held past the day: N positions, net ..."
        "/mirror/fact/money",
        "/mirror/chapter/2",
        "/mirror/fact/clock",
        "/process",
    ):
        assert _counts(plain(reader.get(path).text)) == {HELD}, path
    numbers = reader.get("/numbers").text
    basis = plain(re.search(r'<p class="body-small numbers__basis">These.*?</p>', numbers).group(0))
    assert f"Held past the day: {HELD} positions" in basis
    shape = plain(section(numbers, 'id="overnight"'))
    assert shape.startswith("Held past the day")
    assert f"Held past the day {HELD} " in shape and f"Closed the same day {SAME_DAY} " in shape
    hero = reader.get("/scope/hero/clock").text
    block = plain(section(hero, 'data-hero-block="overnight"'))
    assert block.startswith("Held past the day")
    assert re.search(rf"Held past the day: [^.]* across {HELD} trades\b", block)
    assert re.search(rf"Closed the same day: [^.]* across {SAME_DAY} trades\b", block)
    for said in (block, shape):
        assert "overnight" not in said.lower()
        assert "counted apart" not in said


def test_the_clock_hero_says_a_part_against_the_whole(reader):
    # Under the TATASTEEL book alone the hero shows s1 of the four: "1 of your 4".
    r = reader.get(
        "/mirror/filter",
        params={"period": "all", "book": "Stocks and ETFs", "next": "/scope/hero/clock"},
        follow_redirects=False,
    )
    assert r.status_code in (302, 303)
    block = plain(section(reader.get("/scope/hero/clock").text, 'data-hero-block="overnight"'))
    # Stocks and ETFs holds s1 and s2: 2 of the 4.
    assert "2 of your 4 positions held past the day" in block
    numbers = plain(section(reader.get("/numbers").text, 'id="overnight"'))
    assert "2 of your 4 positions held past the day" in numbers


def test_on_the_whole_record_no_part_is_said(reader):
    block = plain(section(reader.get("/scope/hero/clock").text, 'data-hero-block="overnight"'))
    assert " of your " not in block
