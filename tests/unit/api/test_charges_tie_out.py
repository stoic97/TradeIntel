"""TICKET-1314: the charges tie-out and cost drag.

Where his broker's file states what it charged him (Dhan's Global Transactions today), the
charges page sets those figures beside the ones Scope works out from the published rate table,
charge by charge, with the difference; within one rupee a row reads "matches". Cost drag is
the period's charges for every hundred rupees of his result before charges.

Every expected figure below is worked by hand from the made-up rows, never read back from the
code. The words are pinned to the D9 request on the ticket and its signature.
"""

from __future__ import annotations

import hashlib
from decimal import Decimal
from pathlib import Path

from services.production.api import charges_view
from services.production.charges import tie_out as T
from services.production.charges import waterfall as W
from services.production.ctr.adapters import dhan_global
from tests.helpers.upload import upload

D = Decimal
FIXTURE = Path("data/fixtures/dhan_global_sample.csv")
TRADE_LEVEL = Path("data/fixtures/duplicates/clean.csv")  # made up; Dhan's trade-level shape

# D9: the request is comment 18631 on TICKET-1314, signed in 18632.
TITLE = "Your charges beside {broker}'s own"
INTRO = (
    "{broker}'s file states what it charged you. Here it is beside what Scope works out from "
    "the published rates, over every trade in the file."
)
COVERS = (
    "{broker}'s figures cover every row of the file, positions still open included; Scope's "
    "cover the trades it closed."
)
FROM_RATES = (
    "Scope works out your charges from the published rate table: your broker's file does not "
    "state them."
)
MATCHES = "matches"
DRAG = "Cost drag: {charges} in charges for every ₹100 of your result before charges."


# ---------- the broker's own figures, read from his file ----------

# The made-up fixture's rows 2 to 5 are read; row 6 (a share, a form not yet seen) and row 7
# (nothing bought or sold) are refused, so they are in no figure. Worked by hand:
#   Brokerage 40.00 + 20.00 + 20.00 + 40.00 = 120.00
#   GST        7.20 +  3.60 +  3.60 +  7.20 =  21.60
#   STT        7.15 +  0.00 +  9.38 +  0.70 =  17.23
#   SEBI       0.01 +  0.01 +  0.01 +  0.00 =   0.03
#   Stamp      0.20 +  0.27 +  0.00 +  0.04 =   0.51
#   Txn        2.44 +  1.20 +  1.00 +  0.50 =   5.14
#   Other      0.00 everywhere              =   0.00
FIXTURE_STATED = {
    "BROKERAGE": D("120.00"),
    "GST": D("21.60"),
    "STT": D("17.23"),
    "SEBI": D("0.03"),
    "STAMP": D("0.51"),
    "EXCHANGE": D("5.14"),
    "OTHER": D("0.00"),
}


def test_the_dhan_file_states_its_charges_and_only_the_rows_it_reads_count():
    content = FIXTURE.read_bytes()
    got = T.stated(dhan_global.FORMAT_ID, content, raw_hash=hashlib.sha256(content).hexdigest())
    assert got == FIXTURE_STATED


def test_a_format_that_states_no_charges_has_nothing_to_tie_out():
    assert T.stated("dhan_tradebook_v1", b"Date,Time\n", raw_hash="0" * 64) is None
    assert T.reader_for("zerodha_tradebook_v1") is None
    assert T.reader_for(dhan_global.FORMAT_ID).broker_name == "Dhan"


# ---------- the tie-out, row by row ----------


def test_each_row_sets_the_files_figure_beside_scopes_and_the_difference():
    stated = {
        "BROKERAGE": D("120.00"),
        "GST": D("21.60"),
        "STT": D("17.23"),
        "SEBI": D("0.03"),
        "STAMP": D("0.51"),
        "EXCHANGE": D("5.14"),
        "OTHER": D("0.00"),
    }
    ours = {
        "BROKERAGE": D("120.00"),  # equal
        "GST": D("22.10"),  # 0.50 under the file: within a rupee
        "STT": D("10.00"),
        "CTT": D("5.00"),  # STT and CTT are one row: 15.00 against 17.23
        "SEBI": D("0.03"),
        "STAMP": D("0.51"),
        "EXCHANGE": D("4.00"),
        "IPFT": D("0.10"),  # with exchange charges: 4.10 against 5.14
    }
    rows = {r.key: r for r in T.tie_out(stated, ours)}
    assert [r.key for r in T.tie_out(stated, ours)] == [
        "BROKERAGE",
        "STT",
        "EXCHANGE",
        "SEBI",
        "STAMP",
        "GST",
        "OTHER",
    ]
    assert (rows["BROKERAGE"].stated, rows["BROKERAGE"].ours, rows["BROKERAGE"].difference) == (
        D("120.00"),
        D("120.00"),
        D("0.00"),
    )
    assert rows["BROKERAGE"].matches
    # GST: file 21.60, Scope 22.10, difference file - Scope = -0.50, within a rupee.
    assert rows["GST"].difference == D("-0.50") and rows["GST"].matches
    # STT / CTT: file 17.23, Scope 10.00 + 5.00 = 15.00, difference 2.23: not within a rupee.
    assert (rows["STT"].ours, rows["STT"].difference, rows["STT"].matches) == (
        D("15.00"),
        D("2.23"),
        False,
    )
    # Exchange: file 5.14, Scope 4.00 + 0.10 = 4.10, difference 1.04: just over a rupee.
    assert (rows["EXCHANGE"].ours, rows["EXCHANGE"].difference, rows["EXCHANGE"].matches) == (
        D("4.10"),
        D("1.04"),
        False,
    )
    # Other charges have no rate of Scope's own: no figure, no difference, no "matches".
    assert rows["OTHER"].ours is None and rows["OTHER"].difference is None
    assert not rows["OTHER"].matches


def test_exactly_one_rupee_apart_still_matches():
    rows = {r.key: r for r in T.tie_out({"BROKERAGE": D("21.00")}, {"BROKERAGE": D("20.00")})}
    assert rows["BROKERAGE"].matches
    rows = {r.key: r for r in T.tie_out({"BROKERAGE": D("21.01")}, {"BROKERAGE": D("20.00")})}
    assert not rows["BROKERAGE"].matches


def test_a_row_neither_side_has_is_not_shown():
    keys = [r.key for r in T.tie_out({"BROKERAGE": D("1")}, {"BROKERAGE": D("1")})]
    assert keys == ["BROKERAGE"]


# ---------- cost drag ----------


def _wf(before: str, charges: str) -> W.Waterfall:
    step = W.Step("BROKERAGE", "Brokerage", D(charges), frozenset({"t1"}))
    return W.Waterfall(D(before), (step,), D(before) - D(charges), ("t1",), 0)


def test_cost_drag_is_charges_for_every_hundred_of_the_result_before_charges():
    # 300 of charges on 1,000 before charges: 300 / 1,000 x 100 = 30.
    assert charges_view.cost_drag(_wf("1000", "300")) == D("30")
    # A loss before charges: drag is on its size, -1,000 -> 1,000, so still 30.
    assert charges_view.cost_drag(_wf("-1000", "300")) == D("30")
    # 25 on 2,000: 25 / 2,000 x 100 = 1.25.
    assert charges_view.cost_drag(_wf("2000", "25")) == D("1.25")


def test_cost_drag_is_nothing_when_the_result_before_charges_is_zero():
    assert charges_view.cost_drag(_wf("0", "50")) is None
    assert charges_view.cost_drag(W.EMPTY) is None


# ---------- the page ----------


def _charges_page(client) -> str:
    response = client.get("/mirror/fact/charges")
    assert response.status_code == 200, response.status_code
    return response.text


def test_the_charges_page_sets_dhans_figures_beside_scopes(client):
    assert upload(client, FIXTURE, name="global.csv").status_code == 303
    html = _charges_page(client)
    assert TITLE.format(broker="Dhan") in html
    assert INTRO.format(broker="Dhan") in html
    assert COVERS.format(broker="Dhan") in html
    assert 'class="tie-out"' in html
    # The file's figures, worked by hand above, as the page prints rupees (whole rupees).
    assert "₹120" in html  # brokerage
    assert "STT / CTT" in html
    assert FROM_RATES not in html


def test_a_record_whose_file_states_no_charges_says_where_scopes_come_from(client):
    assert upload(client, TRADE_LEVEL).status_code == 303
    html = _charges_page(client)
    assert 'class="tie-out"' not in html
    assert FROM_RATES in html


def test_the_page_says_the_cost_drag(client):
    # The made-up Dhan file: -650.00 before charges, 164.51 in its own charges (worked above):
    # 164.51 / 650.00 x 100 = 25.309..., printed to the paisa as 25.31.
    assert upload(client, FIXTURE, name="global.csv").status_code == 303
    html = _charges_page(client)
    assert DRAG.format(charges="₹25.31") in html.replace('<span class="num">', "").replace(
        "</span>", ""
    )


def test_no_cost_drag_and_no_tie_out_without_a_record(client):
    html = client.get("/mirror/fact/charges").text
    assert "Cost drag:" not in html and 'class="tie-out"' not in html


def test_the_tie_out_names_no_cause():
    for words in (TITLE, INTRO, COVERS, FROM_RATES, MATCHES, DRAG):
        lowered = words.lower()
        for cause in ("because", "overcharg", "wrong", "mistake", "error", "should"):
            assert cause not in lowered, (cause, words)
