"""A contract with no known lot is sized in units, never refused [TICKET-1286, gate 3 and 4].

Ruling on the ticket (rikk, as founder, 18 Dec 2026): anything without a known lot is shown in
units with one plain line, never as an error. Gate 3: "1,200 units" wherever lots would be
printed, and the line "Lots for this contract aren't known yet, so its size is in units." Gate
4: no lots figure moves for a trade whose lot was already known.

Everything here is made up: a share option with no profile of its own (INFY, 1,200 units a
trade), and a NIFTY contract expiring before every entry the profile states (Dec 2014, 75 units
a trade). Hand arithmetic for the lots figures: known trades of 1 and 3 lots average 2, their
lower middle is 1, and the units trade is in neither.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from decimal import Decimal

import pytest
from sqlalchemy import select

from services.production.api import scope_map as S
from services.production.ctr.adapters import dhan_tradebook
from services.production.db import models as m
from services.production.db.session import make_session
from services.production.mirror import loader
from services.production.mirror import metrics as mx
from services.production.rules import adherence
from services.shared.schemas import scope_v1 as s
from tests.helpers.trade_rows import text
from tests.helpers.upload import CSRF, upload, upload_client, upload_engine

LINE = "Lots for this contract aren't known yet, so its size is in units."
UNITS = "units"  # how a trip says its lot is not known (``metrics.LOT_IN_UNITS``)
NOT_READY = "Your record is not ready yet"


@pytest.fixture()
def engine():
    return upload_engine()


@pytest.fixture()
def client(engine):
    return upload_client(engine)


def _row(day, clock, name, side, qty, price="10.00"):
    value = Decimal(price) * qty
    return f"{day},{clock},{name},{side},INTRADAY,NSE,Derivative,{qty},{price},{value:.2f},Traded"


def _file(name: str, qty: int, day: str, next_day: str) -> bytes:
    """Two round trips a day on two days, so the first day has a Journal."""
    rows = []
    for d in (day, next_day):
        rows += [
            _row(d, "09:30:00", name, "BUY", qty),
            _row(d, "09:40:00", name, "SELL", qty, "11.00"),
            _row(d, "10:00:00", name, "BUY", qty),
            _row(d, "10:10:00", name, "SELL", qty, "9.50"),
        ]
    return ("\n".join([",".join(dhan_tradebook.HEADER), *rows]) + "\n").encode()


# A stock option with no profile of its own.
NO_PROFILE = ("INFY 26 FEB 1500 CALL", 1200, "2026-02-02", "2026-02-03", "1,200 units")
# A NIFTY contract that expires before the earliest entry its profile states.
BEFORE_EVERY_ENTRY = ("NIFTY 24 DEC 8000 CALL", 75, "2014-12-01", "2014-12-02", "75 units")
CASES = [
    pytest.param(*NO_PROFILE, id="stock-option-without-a-profile"),
    pytest.param(*BEFORE_EVERY_ENTRY, id="date-outside-every-entry"),
]


def _trips(engine):
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader)).one()
        trips, _ = loader.load_for(sess, trader)
    return trips


def _journal_page(client, engine, day: str) -> str:
    with make_session(engine) as sess:
        journal = sess.scalars(
            select(m.Journal)
            .where(m.Journal.period_start == day)
            .order_by(m.Journal.version_no.desc())
        ).first()
        assert journal is not None, "the made-up day has a Journal"
        journal_id = journal.id
    page = client.get(f"/journals/{journal_id}").text
    if "Do you remember this day?" in page:  # an old day asks first, and he says yes
        client.post(
            f"/journals/{journal_id}/remember",
            data={"answer": "yes", "csrf_token": CSRF.search(page).group(1)},
        )
    # TICKET-1390: each trade is a row of the day's timeline, shown once the taps are skipped
    return client.get(f"/journals/{journal_id}?then=day").text


@pytest.mark.parametrize(("name", "qty", "day", "next_day", "said"), CASES)
def test_the_record_reads_with_the_trade_sized_in_units(
    client, engine, name, qty, day, next_day, said
):
    assert upload(client, content=_file(name, qty, day, next_day)).status_code == 303
    trips = _trips(engine)
    assert len(trips) == 4
    for trip in trips:
        assert trip.lot_read == UNITS
        assert getattr(trip, "units", None) == qty
        assert trip.lots == 0
        assert not mx.sized_in_lots(trip)
        view = S.trade(trip, 1)
        assert view["units"] == qty and view["lots"] is None


@pytest.mark.parametrize(("name", "qty", "day", "next_day", "said"), CASES)
def test_home_and_the_mirror_show_the_record_not_a_refusal(
    client, engine, name, qty, day, next_day, said
):
    assert upload(client, content=_file(name, qty, day, next_day)).status_code == 303
    for path in ("/", "/mirror"):
        page = client.get(path, follow_redirects=True)
        assert page.status_code == 200, path
        words = text(page.text)
        assert NOT_READY not in words, path
        assert "missing the lot size" not in words, path
        assert "whole number of lots" not in words, path


@pytest.mark.parametrize(("name", "qty", "day", "next_day", "said"), CASES)
def test_the_journal_card_says_units_and_the_one_line(
    client, engine, name, qty, day, next_day, said
):
    assert upload(client, content=_file(name, qty, day, next_day)).status_code == 303
    page = _journal_page(client, engine, day)
    cards = [c.split("</li>", 1)[0] for c in re.split(r'<li class="jx-tl__trade"', page)[1:]]
    assert len(cards) == 2
    for card in cards:
        head = text(re.search(r'jx-tl__meta">(.*?)</p>', card, re.DOTALL).group(1))
        head = "· " + head
        assert f"· {said}" in head, head
        assert " lot" not in head and "Qty" not in head, head
        assert LINE in text(card)
    assert text(page).count(LINE) == 2
    # The negative space: no refusal, no exception text, no lot data named.
    for leak in (
        NOT_READY,
        "missing the lot size",
        "expiry_",
        "no_entry",
        "LotMiss",
        "NSE:",
        "FAOP",
    ):
        assert leak not in page, leak


def test_a_trade_whose_lot_is_known_says_lots_and_not_the_line(client, engine):
    # A NIFTY 2024 weekly at 25 a lot: 50 units = 2 lots (NSE/FAOP/61415).
    content = _file("NIFTY 6 JUN 22000 CALL", 50, "2024-06-03", "2024-06-04")
    assert upload(client, content=content).status_code == 303
    page = _journal_page(client, engine, "2024-06-03")
    assert "· 2 lots" in text(page)
    assert LINE not in text(page) and " units" not in text(page)


# ---------- gate 4: the lots figures count only trades whose lot is known ----------


def _trip(trip_id: str, lots: int, *, units: int | None = None) -> mx.Trip:
    at = datetime(2026, 2, 2, 4, int(trip_id), tzinfo=UTC)
    return mx.Trip(
        trip_id=trip_id,
        symbol="WIDGET",
        trading_day="2026-02-02",
        entry_ts=at,
        exit_ts=at,
        holding_seconds=60,
        net=Decimal(-100),
        lots=lots,
        risk_unit_source=s.RiskUnitSourceV1.PREMIUM_PAID,
        lot_read=UNITS if units is not None else "contract",
        **({"units": units} if units is not None else {}),
    )


def _known() -> list[mx.Trip]:
    return [_trip("1", 1), _trip("2", 3)]


def _with_units() -> list[mx.Trip]:
    return [*_known(), _trip("3", 0, units=1200)]


def test_average_and_usual_lots_leave_a_units_trade_out():
    # (1 + 3) / 2 = 2; the lower middle of [1, 3] is 1. The units trade changes neither.
    known, with_units = _known(), _with_units()
    assert mx.average_lots(known).mean == mx.average_lots(with_units).mean == Decimal(2)
    assert mx.average_lots(with_units).total_lots == 4
    assert mx.usual_lots(known) == mx.usual_lots(with_units) == 1


def test_a_most_lots_rule_does_not_judge_a_trade_sized_in_units():
    class Rule:
        id = 1
        factor = "most_lots"
        value = 2
        declared_at = datetime(2026, 1, 1, tzinfo=UTC)
        applies_from = "2026-01-01"
        applies_to = None

    (counted,) = adherence.count([Rule()], _with_units())  # type: ignore[list-item]
    # Trade 1 (1 lot) kept, trade 2 (3 lots) broken, the units trade not judged.
    assert [(c.trip_id, c.kept) for c in counted.trades] == [("1", True), ("2", False)]
