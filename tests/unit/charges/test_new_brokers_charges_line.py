"""TICKET-1282 gate 5: an Upstox, Angel One or Fyers upload is priced from its broker's preset,
and its charges line says what Dhan's says about orders.

None of the three files carries an order Scope can count, so each side of a trade is priced
as one executed order, as Dhan's is; the signed DHAN_ORDERS line (D9, 30 Nov) is as true of
them, and the page says it. Groww's file counts its orders, so its page does not.
"""

from __future__ import annotations

import json
import re

import pytest
from sqlalchemy import select

from scripts import (
    make_angelone_fixture,
    make_fyers_fixture,
    make_groww_fixture,
    make_upstox_fixture,
)
from services.production.api import charges_words
from services.production.ctr.intake import pipeline as pl
from services.production.db import models as m
from services.production.db.session import make_session
from tests.helpers.read_again import words
from tests.helpers.upload import upload, upload_client, upload_engine

FILES = {
    "upstox": (make_upstox_fixture.build(), "trade_report.xlsx"),
    "angelone": (make_angelone_fixture.build(), "Trades_History.xlsx"),
    "fyers": (make_fyers_fixture.build(), "tradebook.csv"),
}


@pytest.fixture()
def engine():
    return upload_engine()


@pytest.fixture()
def client(engine):
    return upload_client(engine)


def _upload(client, content: bytes, name: str) -> int:
    response = upload(client, content=content, name=name)
    assert response.status_code in (302, 303), response.text[:300]
    return int(re.search(r"/imports/(\d+)", response.headers["location"]).group(1))


NAMES = {"upstox": "Upstox", "angelone": "Angel One", "fyers": "Fyers"}


@pytest.mark.parametrize("broker", sorted(FILES))
def test_its_trades_are_priced_from_its_own_preset(broker):
    planned = pl.plan_import(
        pl.text_of(FILES[broker][0]),
        context=pl.ImportContext(
            trader_id="t", source_account="A", code_version="test", charges=pl.ChargesInput()
        ),
    )
    assert planned.trips and set(planned.trip_fees_source) == {"calculated"}
    provenance = json.loads(planned.charges_provenance or "{}")
    assert provenance["brokerage"] == {broker: {"plan": NAMES[broker], "read_on": "2026-12-18"}}
    assert provenance["orders_counted"] == {broker: "one per entry and one per exit"}


@pytest.mark.parametrize("broker", sorted(FILES))
def test_an_upload_stores_each_trades_calculated_charges(client, engine, broker):
    import_id = _upload(client, *FILES[broker])
    with make_session(engine) as sess:
        sources = set(
            sess.scalars(select(m.TripCharge.source).where(m.TripCharge.import_id == import_id))
        )
    assert sources == {"calculated"}


@pytest.mark.parametrize("broker", sorted(FILES))
def test_its_charges_line_says_more_orders_cost_more(client, broker):
    _upload(client, *FILES[broker])
    page = client.get("/mirror")
    assert page.status_code == 200
    assert charges_words.DHAN_ORDERS in words(page.text)


def test_a_groww_upload_counts_its_orders_and_does_not_say_it(client):
    _upload(client, make_groww_fixture.build(), "Order_History.xlsx")
    page = client.get("/mirror")
    assert page.status_code == 200
    assert charges_words.DHAN_ORDERS not in words(page.text)
