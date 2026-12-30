"""Account's "Your record" counts the record in the unit every other record page counts it in.

Found in UAT on staging, 29 Dec 2026: on a record read from Dhan's Global Transactions file
alone, /account's "Your record" said "N trades" while "What we read", Scope, Your process and
the charges page said "N contract-days" for the same count.

Gate 1: on a record counted in contract-days, the card names its count in contract-days, from
the unit words the other record pages use (``ctr.adapters.units``), never "trades".
Gate 2: on a TRADE_HISTORY record the card still says "trades".

The records are made up (tests/helpers/timeless_record.py), counted by hand from the rows:
[G] ``GLOBAL_TEXT``: 12 days x 3 contracts = 36 contract-days.
[T] ``FULL_TRADE_TEXT``: 12 days x 2 round trips = 24 trades.
"""

from __future__ import annotations

import html as html_lib
import re

from tests.helpers import timeless_record as TR
from tests.helpers.form_token import token_for
from tests.helpers.upload import upload_client


def _uploaded(engine, text: str):
    client = upload_client(engine)
    response = client.post(
        "/upload",
        data={"csrf_token": token_for(client), "broker": "dhan"},
        files=[("file", ("dhan.csv", text.encode(), "text/csv"))],
        follow_redirects=False,
    )
    assert response.status_code == 303
    return client


def _big(client) -> str:
    """The card's count line, as he reads it."""
    page = client.get("/account")
    assert page.status_code == 200
    found = re.search(r'<p class="ax-big">.*?</p>', page.text, re.S)
    assert found, "the Account page has Your record's count"
    text = re.sub(r"<[^>]+>", " ", found.group(0))
    return re.sub(r"\s+", " ", html_lib.unescape(text)).strip()


def test_a_global_only_record_is_counted_in_contract_days(engine):
    assert _big(_uploaded(engine, TR.GLOBAL_TEXT)) == "36 contract-days"  # [G]


def test_a_trade_history_record_is_still_counted_in_trades(engine):
    assert _big(_uploaded(engine, TR.FULL_TRADE_TEXT)) == "24 trades"  # [T]
