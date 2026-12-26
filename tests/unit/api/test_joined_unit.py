"""TICKET-1456: what a record counts is decided from its days, in one place.

On staging a Global Transactions file and a TRADE_HISTORY file covering every one of its days
were read together, yet every page said "…so Scope counts contract-days here" and Home said
"contract-days a day". The record's own unit was trades; reading his earlier reading (the
Global file alone, to compare against) made that reading's unit the page's. And a record that
mixes the two counted contract-days everywhere, though only its Global days are.

The unit is now decided by ``outcomes.unit_of`` from the record's days (a day whose lines have
no times is a day-level day, ``mx.timeless``): none, trades; all, contract-days; some, trades,
with one line naming those days. The records are made up (tests/helpers/timeless_record.py).
"""

from __future__ import annotations

import re

import pytest
from sqlalchemy import select

from services.production.ctr.adapters import units
from services.production.ctr.intake import outcomes
from services.production.db import models as m
from services.production.db.session import make_session
from services.production.mirror import loader
from tests.helpers import timeless_record as TR
from tests.helpers.form_token import token_for
from tests.helpers.upload import upload_client

GLOBAL_LINE = units.CONTRACT_DAY.line  # D9-signed on 1304: a Global-only record keeps it
BANNER = "not each trade or its time."  # the Global-only record's banner (1464)
UNIT_LINE = re.compile(r'<p class="demo-line unit-line"[^>]*>(.*?)</p>', re.DOTALL)
COUNTING = ("/", "/mirror", "/mirror/fact/busiest", "/mirror/fact/held", "/numbers")


def _upload(client, files: list[tuple[str, str]]):
    response = client.post(
        "/upload",
        data={"csrf_token": token_for(client), "broker": "dhan"},
        files=[("file", (name, body.encode(), "text/csv")) for name, body in files],
        follow_redirects=False,
    )
    assert response.status_code == 303, response.text[:400]
    return client


def _lines(html: str) -> list[str]:
    return [
        re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", line)).strip()
        for line in UNIT_LINE.findall(html)
    ]


def _unit(engine) -> units.Unit:
    with units.counting(units.TRADE), make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader).where(m.Trader.login_id == "rikk")).one()
        _trips, imp = loader.load_for(sess, trader)
        return outcomes.unit_of(imp)


@pytest.fixture()
def covered_one_after_the_other(engine):
    """The Global file first, then a TRADE_HISTORY file with every one of its 12 days."""
    client = _upload(upload_client(engine), [("global.csv", TR.GLOBAL_TEXT)])
    return _upload(client, [("TRADE_HISTORY_CSV_made_up.csv", TR.FULL_TRADE_TEXT)])


@pytest.fixture()
def mixed(engine):
    """6 to 9 Apr from the trade-level file; the other 8 days only in Global."""
    return _upload(
        upload_client(engine),
        [("TRADE_HISTORY_CSV_made_up.csv", TR.MIXED_TRADE_TEXT), ("global.csv", TR.GLOBAL_TEXT)],
    )


# ---------- gate 1: every day from the trade-level file reads as single trades ----------


def test_a_joined_record_covering_every_day_has_no_contract_days_banner(
    covered_one_after_the_other,
):
    for path in COUNTING:
        html = covered_one_after_the_other.get(path).text
        assert _lines(html) == [], (path, _lines(html))
        assert "contract-day" not in html, path


def test_home_says_trades_a_day_on_it(covered_one_after_the_other):
    html = covered_one_after_the_other.get("/").text
    # 12 days, 2 round trips a day: the median day has 2 trades.
    assert re.search(r'hs-id__value">2</span><span class="hs-id__label">trades a day', html)


def test_its_unit_is_trades(covered_one_after_the_other, engine):
    assert _unit(engine) is units.TRADE


# ---------- gate 2: a record with some Global-only days says so once, naming them ----------


def test_a_mixed_record_names_its_global_days_once(mixed):
    for path in COUNTING:
        lines = _lines(mixed.get(path).text)
        # 10, 13, 14, 15, 16, 17, 20 and 21 Apr: 8 days only in Global.
        assert lines == [
            f"{len(TR.DAYS) - len(TR.TIMED_DAYS)} days come from your Global Transactions file, "
            "one line per contract per day, so Scope counts contract-days on those days."
        ], (path, lines)
        assert GLOBAL_LINE not in mixed.get(path).text, path


def test_a_mixed_record_counts_trades_not_contract_days(mixed, engine):
    unit = _unit(engine)
    assert (unit.one, unit.many) == ("trade", "trades")
    assert unit.days == len(TR.DAYS) - len(TR.TIMED_DAYS)
    assert not unit.single_trades  # its Global days' lines are no single trades


def test_one_global_day_is_said_in_the_singular(engine):
    # The trade-level file covers every day but the last, 21 Apr: one day only in Global.
    client = _upload(
        upload_client(engine),
        [
            ("TRADE_HISTORY_CSV_made_up.csv", TR.trade_text(TR.DAYS[:-1])),
            ("global.csv", TR.GLOBAL_TEXT),
        ],
    )
    assert _lines(client.get("/mirror").text) == [
        "1 day comes from your Global Transactions file, one line per contract per day, so Scope "
        "counts contract-days on that day."
    ]


# ---------- gate 3: a Global-only record is unchanged ----------


def test_a_global_only_record_keeps_its_banner_and_contract_days(engine):
    client = _upload(upload_client(engine), [("global.csv", TR.GLOBAL_TEXT)])
    assert _unit(engine) is units.CONTRACT_DAY
    for path in COUNTING:
        lines = _lines(client.get(path).text)
        # TICKET-1464: the file's banner says it in the line's place, once on every page.
        assert len(lines) == 1 and BANNER in lines[0], (path, lines)
    assert "contract-days a day" in client.get("/").text


# ---------- gate 4: one place, from the record's days and not the reader's name ----------


def test_the_unit_is_read_from_the_days_not_the_readers_name(engine):
    """A Dhan sync writes its trades as the trade-level file's rows (accounts.dhan_trades), so
    its record can carry Global days under another reader's name: the days decide."""
    _upload(upload_client(engine), [("global.csv", TR.GLOBAL_TEXT)])
    with make_session(engine) as sess:
        # Import rows are insert-only: the same record again, under the trade-level reader's
        # name, as a new reading with the same trades.
        old = sess.scalars(select(m.Import)).one()
        new = m.Import(
            **{
                c.key: getattr(old, c.key)
                for c in m.Import.__table__.columns
                if c.key not in ("id", "adapter_id")
            },
            adapter_id="dhan_tradebook_v1",
        )
        sess.add(new)
        sess.flush()
        for trip in sess.scalars(select(m.Trip).where(m.Trip.import_id == old.id)).all():
            row = {c.key: getattr(trip, c.key) for c in m.Trip.__table__.columns if c.key != "id"}
            sess.add(m.Trip(**{**row, "import_id": new.id}))
        sess.flush()
        assert outcomes.unit_of(new) is units.CONTRACT_DAY


def test_the_process_page_reads_its_own_records_unit_beside_an_earlier_one(
    covered_one_after_the_other,
):
    """/process sets the Global reading beside this one: its unit must not become the page's."""
    html = covered_one_after_the_other.get("/process").text
    assert "contract-day" not in html


def test_the_every_broker_page_reads_the_unit_from_each_records_days(mixed, engine):
    from services.production.api import all_brokers

    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader).where(m.Trader.login_id == "rikk")).one()
        # 8 of the record's 12 days are Global's: the page across brokers says contract-days.
        assert all_brokers.unit_for(sess, trader) is units.CONTRACT_DAY
