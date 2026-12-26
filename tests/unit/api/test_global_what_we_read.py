"""Dhan's Global Transactions file: "What we read" counts its record in contract-days.

The screen before it (the reading's own) says the record counts contract-days; "What we read"
said the same count in trades. Made-up rows from tests/helpers/dhan_global_share_rows.py.
"""

from __future__ import annotations

import re

from sqlalchemy import select

from scripts import make_dhan_global_fixture as fixture
from services.production.db import models as m
from services.production.db.session import make_session
from tests.helpers.dhan_global_share_rows import ALL_KINDS, POWER_DAY
from tests.helpers.upload import upload

COUNT_IN_TRADES = re.compile(r"(?<![\w-])\d[\d,]*\s+[Tt]rades?(?![\w-])")


def _review_page(client, rows) -> str:
    response = upload(client, content=fixture.build(rows=rows), name="global-transactions.csv")
    assert response.status_code == 303, response.text[:400]
    with make_session(client.app.state.engine) as sess:
        imp = sess.scalars(select(m.Import).order_by(m.Import.id.desc())).first()
        assert imp is not None
        import_id = imp.id
    page = client.get(f"/imports/{import_id}")
    assert page.status_code == 200
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", page.text))


def test_what_we_read_counts_a_global_record_in_contract_days(client):
    said = _review_page(client, ALL_KINDS)
    # The option, the future, the steel day and the ETF's held trip: 4 contract-days.
    assert "Contract-days rebuilt 4 contract-days" in said, said
    assert not COUNT_IN_TRADES.findall(said), COUNT_IN_TRADES.findall(said)


def test_what_we_read_says_the_rows_read_and_set_aside(client):
    said = _review_page(client, [*ALL_KINDS, POWER_DAY])
    assert "Rows we could read 6 rows" in said
    assert "Rows set aside 3 rows" in said, said  # the POWER day and Dhan's 2 lines
