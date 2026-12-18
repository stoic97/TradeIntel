"""TICKET-1113: a brokerage figure he sets per broker prices his record (gates 1-4).

Synthetic rows only, sent through the real upload route and the real /brokerage form.
Dhan: one round trip of made-up WIDGETOIL options on 1 Oct 2024 (the plan is flat Rs 20 per
executed order, one entry and one exit, so Rs 40 of brokerage). Groww: a made-up NIFTY option
and a made-up intraday share round trip on 13 Nov 2025 (the share plan has a Rs 5 minimum).
"""

from __future__ import annotations

import html
import re
from datetime import UTC, datetime
from decimal import Decimal as D

import pytest
from sqlalchemy import inspect, select, text

from services.production.api import charges_words as W
from services.production.ctr.intake import pipeline as pl
from services.production.db import models as m
from services.production.db.session import make_session
from tests.helpers.upload import CSRF, upload, upload_client, upload_engine

DHAN_HEADER = (
    "Date,Time,Name,Buy/Sell,Order,Exchange,Segment,Quantity/Lot,Trade Price,Trade Value,Status"
)
DHAN_ROWS = [
    DHAN_HEADER,
    "2024-10-01,10:00:00,WIDGETOIL 17 OCT 6950 CALL,BUY,INTRADAY,MCX,Commodity,100,52.00,5200.00,Traded",
    "2024-10-01,10:30:00,WIDGETOIL 17 OCT 6950 CALL,SELL,INTRADAY,MCX,Commodity,100,57.00,5700.00,Traded",
    "",
]


GROWW_HEADER = (
    "Stock name,Symbol,ISIN,Type,Quantity,Value,Exchange,Exchange Order Id,"
    "Execution date and time,Order status"
)
GROWW_ROWS = [
    GROWW_HEADER,
    "NIFTY 18 Nov 26000 Call,NIFTY25N1826000CE,,BUY,75,13000.00,NSE,1100000000000001,13-11-2025 10:00 AM,Executed",
    "NIFTY 18 Nov 26000 Call,NIFTY25N1826000CE,,SELL,75,13500.00,NSE,1100000000000002,13-11-2025 10:30 AM,Executed",
    "WIDGETCO LTD,WIDGETCO,INE000A01010,BUY,10,25000.00,NSE,1100000000000003,13-11-2025 11:00 AM,Executed",
    "WIDGETCO LTD,WIDGETCO,INE000A01010,SELL,10,25100.00,NSE,1100000000000004,13-11-2025 11:30 AM,Executed",
    "",
]
DHAN_FILE = "\n".join(DHAN_ROWS)
GROWW_FILE = "\n".join(GROWW_ROWS)


@pytest.fixture()
def engine():
    return upload_engine()


@pytest.fixture()
def client(engine):
    return upload_client(engine)


def words(page: str) -> str:
    page = re.sub(r"<(script|style|svg)\b.*?</\1>", " ", page, flags=re.DOTALL)
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", page)).split())


def put(client, content: str, name: str) -> int:
    response = upload(client, content=content.encode(), name=name)
    assert response.status_code in (302, 303), response.text[:300]
    found = re.search(r"/imports/(\d+)", response.headers["location"])
    if found:
        return int(found.group(1))
    # A clean first upload goes home, not to its import check: the import is the newest one.
    with make_session(client.app.state.engine) as sess:
        return sess.scalars(select(m.Import.id).order_by(m.Import.id.desc())).first()


def charges_page(client, import_id: int, **query):
    return client.get(f"/imports/{import_id}/charges", params=query)


def csrf_of(client, import_id: int) -> str:
    return CSRF.search(charges_page(client, import_id).text).group(1)


def post_brokerage(client, import_id: int, broker: str, per_order: str, csrf: str | None = None):
    return client.post(
        f"/imports/{import_id}/brokerage",
        data={
            "csrf_token": csrf if csrf is not None else csrf_of(client, import_id),
            "broker": broker,
            "per_order": per_order,
        },
        follow_redirects=False,
    )


def declarations(engine) -> list[tuple[str, str | None]]:
    """(broker, per_order) of every declaration, oldest first; none if there is no table yet."""
    if not inspect(engine).has_table("brokerage_declaration"):
        return []
    with engine.connect() as conn:
        return [
            (r[0], r[1])
            for r in conn.execute(
                text("select broker, per_order from brokerage_declaration order by id")
            )
        ]


def imports(engine) -> list[m.Import]:
    with make_session(engine) as sess:
        got = list(sess.scalars(select(m.Import).order_by(m.Import.id)))
        sess.expunge_all()
        return got


def brokerage_by_symbol(engine, import_id: int) -> dict[str, D]:
    with make_session(engine) as sess:
        out: dict[str, D] = {}
        for trip in sess.scalars(select(m.Trip).where(m.Trip.import_id == import_id)):
            out[trip.symbol] = sum(
                (
                    c.amount
                    for c in sess.scalars(
                        select(m.TripCharge).where(
                            m.TripCharge.trip_row_id == trip.id,
                            m.TripCharge.component == "BROKERAGE",
                        )
                    )
                ),
                D(0),
            )
        return out


def newest(engine) -> m.Import:
    return imports(engine)[-1]


def followed(client, response) -> str:
    assert response.status_code in (302, 303), response.text[:300]
    return client.get(response.headers["location"]).text


# ---- gate 1: the page


def test_the_page_names_each_plan_a_groww_record_uses_with_its_minimum(client):
    got = words(charges_page(client, put(client, GROWW_FILE, "groww.csv")).text)
    assert getattr(W, "HEADING", None) == "Your brokerage"
    assert "Your brokerage" in got
    assert (
        "Groww (options): ₹20 per executed order — their published plan, as it read on 14 Nov 2026."
    ) in got
    share_line = re.search(
        r"Groww \(intraday shares\):[^—]*— their published plan, as it read "
        r"on 14 Nov 2026\.",
        got,
    )
    assert share_line, got
    assert "at least ₹5" in share_line.group(0)
    assert "0.1%" in share_line.group(0)
    assert "2.5%" in share_line.group(0)
    assert "Your ₹ per executed order" in got
    assert (
        "It takes the place of the plan's ₹ per executed order wherever charges are counted, "
        "on old trades and new. Leave it empty to use the published plan."
    ) in got


def test_the_page_names_a_dhan_plan_and_names_no_broker_he_has_no_trades_with(client):
    got = words(charges_page(client, put(client, DHAN_FILE, "dhan.csv")).text)
    assert (
        "Dhan (options): ₹20 per executed order — their published plan, as it read on 14 Nov 2026."
    ) in got
    assert "Groww" not in got


# Source: TICKET-1113 comment 17737, D9 signed 1 Dec. These lines are typed out here on purpose,
# as the trader reads them, so a changed word in charges_words.py fails this test instead of
# moving the pin with it.
def test_the_signed_plan_line_reads_as_typed_for_groww_intraday_shares(client):
    got = words(charges_page(client, put(client, GROWW_FILE, "groww.csv")).text)
    assert (
        "Groww (intraday shares): ₹20 per executed order, or 0.1% of the order's value "
        "if that is lower, and at least ₹5 (never more than 2.5% of the order's value) "
        "— their published plan, as it read on 14 Nov 2026."
    ) in got


@pytest.mark.parametrize(
    "kind_line",
    [
        "Groww (options): ₹20 per executed order",
        "Groww (intraday shares): ₹20 per executed order",
    ],
)
def test_the_signed_kind_sits_in_brackets_after_the_broker(client, kind_line):
    assert kind_line in words(charges_page(client, put(client, GROWW_FILE, "groww.csv")).text)


def test_the_signed_refusal_for_a_figure_that_is_not_rupees_reads_as_typed(client, engine):
    first = put(client, DHAN_FILE, "dhan.csv")
    response = post_brokerage(client, first, "dhan", "abc")
    assert response.status_code == 400
    assert (
        "That is not an amount in rupees. Nothing was saved. Leave it empty to use the "
        "published plan."
    ) in words(response.text)
    assert declarations(engine) == []


def test_the_signed_refusal_for_a_broker_not_in_his_record_reads_as_typed(client, engine):
    first = put(client, DHAN_FILE, "dhan.csv")
    response = post_brokerage(client, first, "groww", "5")
    assert response.status_code == 400
    assert "That broker is not in your record. Nothing was saved." in words(response.text)
    assert declarations(engine) == []


def test_the_form_is_a_plain_post_with_a_token_and_no_script(client):
    page = charges_page(client, put(client, DHAN_FILE, "dhan.csv")).text
    form = re.search(r'<form[^>]*action="/imports/\d+/brokerage"[^>]*>.*?</form>', page, re.DOTALL)
    assert form, "no brokerage form"
    assert 'method="post"' in form.group(0)
    assert 'name="csrf_token"' in form.group(0)
    assert "hx-" not in form.group(0) and "<script" not in form.group(0)


def test_a_post_without_the_token_writes_nothing(client, engine):
    first = put(client, DHAN_FILE, "dhan.csv")
    got = post_brokerage(client, first, "dhan", "10", csrf="forged")
    assert got.status_code == 403
    assert declarations(engine) == []
    assert len(imports(engine)) == 1


# ---- gate 2: saving


def test_a_figure_is_a_dated_declaration_and_a_new_reading_priced_at_it(client, engine):
    first = put(client, DHAN_FILE, "dhan.csv")
    before = newest(engine)
    assert brokerage_by_symbol(engine, first) == {"WIDGETOIL": D(40)}
    response = post_brokerage(client, first, "dhan", "12.50")
    assert declarations(engine) == [("dhan", "12.50")]
    after = newest(engine)
    assert after.id != before.id and after.version_no == before.version_no + 1
    assert after.snapshot_digest != before.snapshot_digest
    assert brokerage_by_symbol(engine, after.id) == {"WIDGETOIL": D(25)}
    assert brokerage_by_symbol(engine, first) == {"WIDGETOIL": D(40)}  # as it was
    shown = words(followed(client, response))
    assert (
        "Saved. Your charges are calculated again, with Dhan brokerage at ₹12.50 per "
        "executed order."
    ) in shown


def test_the_net_moves_by_the_brokerage_and_its_gst(client, engine):
    first = put(client, DHAN_FILE, "dhan.csv")
    post_brokerage(client, first, "dhan", "10")
    assert len(imports(engine)) == 2
    with make_session(engine) as sess:
        old, new = (
            sess.scalars(select(m.Trip.net).where(m.Trip.import_id == i.id)).one()
            for i in imports(engine)
        )
    assert new - old == D(20) * D("1.18")  # Rs 40 -> Rs 20 of brokerage, with 18% GST on it


def test_the_reading_says_what_priced_its_brokerage_his_declaration_or_the_plan():
    assert "own_by_broker" in pl.ChargesInput.__dataclass_fields__
    ctx = pl.ImportContext
    plain = pl.plan_import(
        DHAN_FILE,
        context=ctx(trader_id="t", source_account="A", code_version="t", charges=pl.ChargesInput()),
    )
    own = pl.plan_import(
        DHAN_FILE,
        context=ctx(
            trader_id="t",
            source_account="A",
            code_version="t",
            charges=pl.ChargesInput(
                own_by_broker={"dhan": D("12.50")},
                own_declared_at={"dhan": "2026-11-30T10:00:00+00:00"},
            ),
        ),
    )
    import json

    assert json.loads(plain.charges_provenance)["brokerage"]["dhan"] == {
        "plan": "Dhan",
        "read_on": "2026-11-14",
    }
    assert json.loads(own.charges_provenance)["brokerage"]["dhan"] == {
        "own": "12.50",
        "declared_at": "2026-11-30T10:00:00+00:00",
    }
    assert plain.digest() != own.digest()


def test_a_zero_is_a_figure_and_the_plan_stops_charging_its_flat_rupees(client, engine):
    first = put(client, DHAN_FILE, "dhan.csv")
    response = post_brokerage(client, first, "dhan", "0")
    assert declarations(engine) == [("dhan", "0")]
    assert brokerage_by_symbol(engine, newest(engine).id) == {"WIDGETOIL": D(0)}
    assert "with Dhan brokerage at ₹0 per executed order." in words(followed(client, response))


def test_his_figure_leaves_the_brokers_minimum_as_it_was(client, engine):
    first = put(client, GROWW_FILE, "groww.csv")
    post_brokerage(client, first, "groww", "0")
    got = brokerage_by_symbol(engine, newest(engine).id)
    assert got["WIDGETCO"] == D(10)  # the Rs 5 minimum on each of two orders
    assert got["NIFTY"] == D(0)  # the option plan has no minimum


# ---- the empty field


def test_an_empty_field_with_a_figure_in_force_clears_it_back_to_the_plan(client, engine):
    first = put(client, DHAN_FILE, "dhan.csv")
    post_brokerage(client, first, "dhan", "12.50")
    current = newest(engine)
    response = post_brokerage(client, current.id, "dhan", "")
    assert declarations(engine) == [("dhan", "12.50"), ("dhan", None)]  # the figure stays on record
    after = newest(engine)
    assert after.id != current.id
    assert brokerage_by_symbol(engine, after.id) == {"WIDGETOIL": D(40)}
    shown = words(followed(client, response))
    assert (
        "Saved. Your charges are calculated again, with Dhan brokerage from their published plan."
        in shown
    )


def test_an_empty_field_with_no_figure_in_force_writes_nothing(client, engine):
    first = put(client, DHAN_FILE, "dhan.csv")
    post_brokerage(client, first, "dhan", "")
    assert declarations(engine) == []
    assert len(imports(engine)) == 1
    post_brokerage(client, first, "dhan", "9")
    post_brokerage(client, newest(engine).id, "dhan", "")
    post_brokerage(client, newest(engine).id, "dhan", "")  # already cleared: nothing to clear
    assert declarations(engine) == [("dhan", "9"), ("dhan", None)]
    assert len(imports(engine)) == 3


@pytest.mark.parametrize("typed", ["-1", "-0.01", "abc", "1,5", "NaN", "Infinity"])
def test_a_figure_that_is_not_a_rupee_amount_is_refused_and_nothing_is_written(
    client, engine, typed
):
    first = put(client, DHAN_FILE, "dhan.csv")
    response = post_brokerage(client, first, "dhan", typed)
    assert response.status_code == 400
    assert "Your brokerage" in words(response.text)  # the form is shown again
    assert declarations(engine) == []
    assert len(imports(engine)) == 1


def test_a_broker_that_is_not_in_his_record_is_refused(client, engine):
    first = put(client, DHAN_FILE, "dhan.csv")
    assert post_brokerage(client, first, "groww", "5").status_code == 400
    assert declarations(engine) == []


# ---- gate 3: later uploads and re-reads


def test_a_later_upload_uses_his_figure_for_that_broker_only(client, engine):
    groww = put(client, GROWW_FILE, "groww.csv")
    post_brokerage(client, groww, "groww", "7")
    dhan = put(client, DHAN_FILE, "dhan.csv")
    assert brokerage_by_symbol(engine, dhan) == {"WIDGETOIL": D(40)}
    again = put(client, GROWW_FILE.replace("13-11-2025", "14-11-2025"), "groww2.csv")
    assert brokerage_by_symbol(engine, again)["NIFTY"] == D(14)  # 2 orders at Rs 7


def test_a_groww_figure_never_prices_a_dhan_trade():
    assert "own_by_broker" in pl.ChargesInput.__dataclass_fields__
    ctx = pl.ImportContext
    with_it = pl.plan_import(
        DHAN_FILE,
        context=ctx(
            trader_id="t",
            source_account="A",
            code_version="t",
            charges=pl.ChargesInput(own_by_broker={"groww": D(1)}),
        ),
    )
    without = pl.plan_import(
        DHAN_FILE,
        context=ctx(trader_id="t", source_account="A", code_version="t", charges=pl.ChargesInput()),
    )
    assert [t.fees for t in with_it.trips] == [t.fees for t in without.trips]
    assert "groww" not in with_it.charges_provenance.split('"brokerage"')[1].split("}")[0]


def test_each_declaration_stays_when_a_new_one_is_made(client, engine):
    first = put(client, DHAN_FILE, "dhan.csv")
    post_brokerage(client, first, "dhan", "15")
    post_brokerage(client, newest(engine).id, "dhan", "10")
    assert declarations(engine) == [("dhan", "15"), ("dhan", "10")]
    assert brokerage_by_symbol(engine, newest(engine).id) == {"WIDGETOIL": D(20)}


# ---- gate 4: delete my data


def test_deleting_his_data_removes_his_declarations(client, engine):
    first = put(client, DHAN_FILE, "dhan.csv")
    post_brokerage(client, first, "dhan", "15")
    assert declarations(engine) == [("dhan", "15")]
    token = CSRF.search(client.get("/account/delete").text).group(1)
    done = client.post(
        "/account/delete", data={"understood": "yes", "csrf_token": token}, follow_redirects=False
    )
    assert done.status_code in (200, 302, 303), done.text[:300]
    assert inspect(engine).has_table("brokerage_declaration")
    assert declarations(engine) == []


# ---- the seam with the demo carve-out


def test_the_demo_stays_gross_while_a_real_upload_is_priced_at_his_figure(client, engine):
    with make_session(engine) as sess:
        trader_id = sess.scalars(select(m.Trader.id)).one()
        sess.add(
            m.BrokerageDeclaration(
                trader_id=trader_id,
                broker="dhan",
                per_order=D("12.50"),
                declared_at=datetime.now(UTC),
            )
        )
        sess.commit()
    token = CSRF.search(client.get("/upload").text).group(1)
    demo = client.post("/upload/demo", data={"csrf_token": token}, follow_redirects=False)
    assert demo.status_code == 303, demo.text[:300]
    with make_session(engine) as sess:
        assert (
            sess.scalars(select(m.TripCharge).where(m.TripCharge.source == "calculated")).all()
            == []
        )
    real = put(client, DHAN_FILE, "dhan.csv")
    assert brokerage_by_symbol(engine, real) == {"WIDGETOIL": D(25)}
