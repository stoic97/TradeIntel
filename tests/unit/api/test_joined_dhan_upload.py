"""TICKET-1317: both Dhan files dropped together are read as one record, not refused as
two brokers' files. The files are the made-up pair in tests/unit/intake/test_joined_dhan_record.py."""

from __future__ import annotations

from tests.helpers import worlds
from tests.helpers.form_token import token_for
from tests.unit.intake.test_joined_dhan_record import GLOBAL_TEXT, TRADE_TEXT


def test_both_dhan_files_dropped_together_are_not_refused_as_two_brokers(engine):
    client = worlds.client_of(worlds.TWO_TRADERS, engine)
    response = client.post(
        "/upload",
        data={"csrf_token": token_for(client), "broker": "dhan"},
        files=[
            ("file", ("TRADE_HISTORY_CSV_made_up.csv", TRADE_TEXT.encode(), "text/csv")),
            ("file", ("global.csv", GLOBAL_TEXT.encode(), "text/csv")),
        ],
        follow_redirects=False,
    )
    assert response.status_code == 303, response.text[:400]
