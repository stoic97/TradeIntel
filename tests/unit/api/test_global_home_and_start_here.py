"""A Global-only record's Home says the money line, and Start here counts contract-days.

Found by the automated pre-check of staging on 28 Dec 2026, against gate 4 of Scope's first
page: on a record read from Dhan's Global Transactions file alone (one line per contract per
day, no times) Home had no "Charges took ₹C of your ₹R result ›" line, and Start here framed
its two sides as "Your days by how many trades you took" though every count under it says
contract-days.

Know your numbers is left off such a record on purpose (its batting average, best trade and
losing run need single trades), so the money line is said on its own. The records are made up
(tests/helpers/timeless_record.py); every figure was worked by hand before the run:

[G] ``GLOBAL_TEXT``: 12 days x 3 contract-days, each 10.00 in charges.
      charges      36 x 10.00                      = 360.00, printed ₹360
      before them  12 x (650 + 325 - 600)          = 4,500.00
      the result   4,500.00 - 360.00               = 4,140.00, printed +₹4,140
    Home's line: "Charges took ₹360 of your +₹4,140 result ›".

[B] ``BUSY_GLOBAL_TEXT``: 90 days, 30 each of one, two and three contract-days, so Start here's
    group is Behaviour, its frame the groups of days by how many contracts were traded on each.
"""

from __future__ import annotations

import re

import pytest

from tests.helpers import timeless_record as TR
from tests.helpers.form_token import token_for
from tests.helpers.read_again import words
from tests.helpers.upload import upload_client

LINE = re.compile(r'<a class="hs-spot[^"]*" href="([^"]+)">(.*?)</a>', re.S)


def _global_only(engine, text: str):
    client = upload_client(engine)
    response = client.post(
        "/upload",
        data={"csrf_token": token_for(client), "broker": "dhan"},
        files=[("file", ("global.csv", text.encode(), "text/csv"))],
        follow_redirects=False,
    )
    assert response.status_code == 303
    return client


@pytest.fixture()
def global_only(engine):
    return _global_only(engine, TR.GLOBAL_TEXT)


@pytest.fixture()
def busy(engine):
    return _global_only(engine, TR.BUSY_GLOBAL_TEXT)


def _lead(html: str) -> str:
    start = html.index('<section class="home-lead"')
    return html[start : html.index("</section>", start)]


# ---------- gate 1: Home's money line on a Global-only record ----------


def test_a_global_only_home_says_the_money_line_into_where_the_money_went(global_only):
    html = global_only.get("/").text
    line = LINE.search(html)
    assert line is not None
    assert line[1] == "/mirror#money"
    assert words(line[2]) == "Charges took ₹360 of your +₹4,140 result ›"  # [G]


def test_the_money_line_stands_on_its_own_without_know_your_numbers(global_only):
    html = global_only.get("/").text
    assert "Know your numbers" not in html  # left off a timeless record on purpose
    assert 'id="hs-numbers"' not in html
    assert len(LINE.findall(html)) == 1


# ---------- gate 2: Start here counts the record's unit ----------


def test_start_here_frames_a_global_record_s_days_in_contract_days(busy):
    said = words(_lead(busy.get("/mirror").text))
    assert "Your days by how many contracts you traded" in said
    assert "contract-days you took" not in said
    assert "trade" not in said.replace("contract-day", "").replace("contracts you traded", "")


def test_the_screen_start_here_opens_heads_its_block_in_contract_days(busy):
    said = words(busy.get("/scope/hero/behaviour").text)
    assert "Your days by how many contracts you traded" in said
    assert "how many trades you took" not in said
    assert "contract-days you took" not in said


def test_your_numbers_heads_its_groups_of_days_in_contract_days(busy):
    said = words(busy.get("/numbers").text)
    assert "Your days by how many contracts you traded" in said
    assert "how many trades you took" not in said
    assert "contract-days you took" not in said
