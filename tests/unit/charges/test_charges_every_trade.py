"""The charges page counts every closed trade: Before and After charges hold the trades the rate
table can't price, with no charge taken off them, so After charges is Scope's result and Home's
Net P&L. The page says how many trades have no calculated charge.

Money figures count every closed trade (definitions §1). A trade the rate table can't price (one
dated before the table starts) has no calculated charge, so its result after charges is its
result before them.

Every record here is made up. Every figure was worked by hand before the run, never taken from
the program's output. A rupee figure is cut toward zero once, as every rupee figure is.

Record A, three priced trades and one the table can't price:

    c1  02 Mar  gross  +500.00  Brokerage 20.00  STT 12.45  GST 3.60  = 36.05  net +463.95
    c2  03 Mar  gross  -200.00  Brokerage 20.00  STT  4.98  GST 3.60  = 28.58  net -228.58
    c3  04 Mar  gross  +150.00  Brokerage 20.00  STT  3.73  GST 3.60  = 27.33  net +122.67
    u1  05 Mar  gross   +90.50  no calculated charge                           net  +90.50

    Before charges  500 - 200 + 150 + 90.50 = 540.50            printed +₹540
    Charges         36.05 + 28.58 + 27.33   =  91.96
    After charges   540.50 - 91.96          = 448.54            printed +₹448
    The nets added up: 463.95 - 228.58 + 122.67 + 90.50 = 448.54, the same figure.

    Leaving u1 out (the bug): Before 450.00, After 450.00 - 91.96 = 358.04, printed +₹358,
    ₹90 away from Home's Net P&L.

    Printed lines: the charges in all as printed are 540 - 448 = 92. The lines, largest first:
    Brokerage 60.00 (cut 60), STT 21.16 (cut 21, remainder .16), GST 10.80 (cut 10, remainder
    .80). The cuts come to 91, one short, so GST (.80) takes the rupee: 60, 21, 11 = 92, and
    540 - 92 = 448.

Record B, stored through the import: the same WIDGETOIL option trade on 30 Sep 2024 (before the
rate table starts, so not priced), 1 Oct and 2 Oct 2024 (priced, 55.595178 each; worked in
test_charges_waterfall.py). Gross 500 a trade:

    Before charges  3 x 500                     = 1,500.00      printed +₹1,500
    Charges         2 x 55.595178               =   111.190356
    After charges   1,500 - 111.190356          = 1,388.809644  printed +₹1,388
    The nets: 2 x 444.404822 + 500 = 1,388.809644, the same figure.
"""

from __future__ import annotations

import re
from decimal import Decimal as D

from sqlalchemy import select

from services.production.api import charges_view as CV
from services.production.api import formatting
from services.production.api import home_groups as HG
from services.production.api import home_progress as HP
from services.production.api import scope_facts as SF
from services.production.charges import waterfall as W
from services.production.ctr.intake import pipeline as pl
from services.production.db import models as m
from services.production.db.session import make_session
from tests.helpers.back_in_b1 import trip
from tests.unit.charges.test_charges_waterfall import client, dhan, engine, store  # noqa: F401

PRICED = {
    "c1": ("2026-03-02", "500.00", ("20.00", "12.45", "3.60"), "463.95"),
    "c2": ("2026-03-03", "-200.00", ("20.00", "4.98", "3.60"), "-228.58"),
    "c3": ("2026-03-04", "150.00", ("20.00", "3.73", "3.60"), "122.67"),
}
PARTS = ("BROKERAGE", "STT", "GST")
TRIPS = [trip(k, day, "09:20", "09:30", net) for k, (day, _g, _p, net) in PRICED.items()] + [
    trip("u1", "2026-03-05", "09:20", "09:30", "90.50")
]
ENTRIES = [
    W.TripCharge(k, day, D(gross), "calculated", dict(zip(PARTS, map(D, parts), strict=True)))
    for k, (day, gross, parts, _n) in PRICED.items()
] + [W.TripCharge("u1", "2026-03-05", D("90.50"), "none", {})]


def _page():
    wf = W.build(ENTRIES, TRIPS)
    return wf, CV.view(wf, SF.record_context(TRIPS, wf))


def test_before_charges_counts_every_closed_trade():
    wf, got = _page()
    assert wf.before == D("540.50")
    assert formatting.rupees(got["before"]) == "+₹540"


def test_after_charges_counts_the_trade_with_no_charge_as_it_is():
    wf, got = _page()
    assert wf.after == D("448.54")
    assert formatting.rupees(got["after"]) == "+₹448"


def test_after_charges_is_scope_s_result_and_home_s_net():
    _wf, got = _page()
    home = formatting.rupees(HP.kpis(TRIPS)["net"])
    ctx = SF.record_context(TRIPS, W.build(ENTRIES, TRIPS))
    dial = HG.view([], ctx["share"].total, gross=False)["centre"]["figure"]
    assert formatting.rupees(got["after"]) == home == dial == "+₹448"


def test_the_page_counts_the_trade_with_no_calculated_charge():
    wf, got = _page()
    assert len(wf.included) == 3
    assert got["left_out"] == 1


def test_the_printed_lines_add_up_with_the_uncharged_trade_in():
    _wf, got = _page()
    lines = [int(r["stepped"]) for r in got["rows"]]
    assert lines == [-60, -21, -11]  # worked by hand above
    before, after = (int(formatting.whole(got[k])) for k in ("before", "after"))
    assert (before, after) == (540, 448)
    assert before + sum(lines) == after
    assert got["total"] == 92


def test_each_trade_s_charges_are_still_over_the_priced_trades_only():
    wf, _got = _page()
    # 91.96 over the three priced trades, not over four
    assert wf.per_trade == D("91.96") / 3


# ---------- through the import and the page ----------


def _text(client) -> str:  # noqa: F811
    html = client.get("/mirror/fact/charges").text
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", html))


def test_the_page_prints_every_trade_and_says_how_many_have_no_charge(client, engine):  # noqa: F811
    imp_id = store(engine, dhan("2024-09-30", "2024-10-01", "2024-10-02"), pl.ChargesInput())
    text = _text(client)
    assert "Before charges +₹1,500" in text
    assert "After charges +₹1,388" in text
    assert (
        "1 trade has no calculated charge: Before and After charges count it with no charge "
        "taken off."
    ) in text
    from services.production.mirror import loader

    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader)).first()
        trips, _ = loader.load_for(sess, trader, sess.get(m.Import, imp_id))
    assert formatting.rupees(HP.kpis(trips)["net"]) == "+₹1,388"


def test_the_words_for_more_than_one_trade(client, engine):  # noqa: F811
    store(engine, dhan("2024-09-27", "2024-09-30", "2024-10-01"), pl.ChargesInput())
    text = _text(client)
    assert (
        "2 trades have no calculated charge: Before and After charges count them with no charge "
        "taken off."
    ) in text


def test_home_s_each_trade_before_charges_is_over_the_priced_trades_only():
    """Home's "a trade" line sets each priced trade's charges beside its own result before them.

    Thirty priced trades with 1,000.00 before charges, and one with no charge at +90.00:
    Before charges 1,090.00, but each priced trade made 1,000.00 / 30 before charges, not
    1,090.00 / 30.
    """
    from services.production.api import home_money

    steps = (W.Step("BROKERAGE", "Brokerage", D(600), frozenset({"p0"})),)
    wf = W.Waterfall(
        D("1090.00"), steps, D("490.00"), tuple(f"p{i}" for i in range(30)), 1, D("90.00")
    )
    assert home_money.a_trade(wf)["before"] == D("1000.00") / 30
