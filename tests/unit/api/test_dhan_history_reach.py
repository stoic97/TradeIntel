"""Dhan's Trade History answers only recent trades. After a sync, Account's Dhan card and the page
the sync lands on name the earliest day Dhan gave; where no earlier upload covers the days before
it, one line points to Dhan's Global Transactions file for them. An empty older page ends the
fetch quietly, never as a failure.

Every file, fill and token here is made up; a fake Dhan stands in for Dhan.
"""

from __future__ import annotations

from markupsafe import escape

from services.production.api import dhan_reach, formatting
from tests.helpers.dhan_fake import CLEAN_AS_API, FakeDhan, made_up_token
from tests.helpers.dhan_joined_files import global_file
from tests.helpers.form_token import token_for
from tests.helpers.upload import upload

DHAN_ID = "1000000001"
EARLIEST = "2026-10-14"  # CLEAN_AS_API: four fills, all on 14 Oct 2026
SAID = dhan_reach.REACH.format(day=formatting.day(EARLIEST))
# As the page writes it, escaped.
EARLIER = str(escape(dhan_reach.EARLIER.format(day=formatting.day(EARLIEST))))

# One Global row on 16 Sep 2026, before the first day Dhan gives: WIDGETOIL 5000 CE (19 Nov), 100
# units bought 5200.00 and sold 5215.00, Dhan's charges 5.00 + 0.90 + 2.00 + 0.01 + 0.09 + 2.00 +
# 0.00 = 10.00.
GLOBAL = global_file(
    [
        ("16 Sep 2026 00:00:00", "OPT WIDGETOIL 19 Nov 2026 5000 CE", "MCX", "700001", "100",
         "5200.00", "100", "5215.00", "5.00", "0.90", "2.00", "0.01", "0.09", "2.00", "0.00",
         "5.00"),
    ]
)  # fmt: skip


def _connect_and_sync(client, fake: FakeDhan) -> str:
    """Connect, run the Syncing page's job, and return the page the sync lands on."""
    client.app.state.dhan_transport = fake
    answer = client.post(
        "/connect/dhan",
        data={
            "csrf_token": token_for(client),
            "client_id": DHAN_ID,
            "token": made_up_token(DHAN_ID),
            "agree": "yes",
        },
        follow_redirects=False,
    )
    assert answer.status_code == 303
    client.get("/connect/dhan/sync", follow_redirects=False)  # runs the job
    done = client.get("/connect/dhan/sync", follow_redirects=False)
    assert done.status_code == 303, done.text
    to = done.headers["location"]
    if to.startswith("/connect/dhan/synced"):
        to = "/?connected=dhan"
    return client.get(to).text


def test_after_a_sync_both_pages_name_the_earliest_day_and_the_way_to_earlier_years(client):
    landed = _connect_and_sync(client, FakeDhan(CLEAN_AS_API))
    account = client.get("/account").text
    for page in (landed, account):
        assert SAID in page
        assert EARLIER in page
        assert f'href="{escape(dhan_reach.EARLIER_HREF)}"' in page


def test_a_global_file_covering_earlier_days_hides_the_line_but_keeps_the_day(client):
    upload(client, content=GLOBAL.encode(), name="global.csv")
    landed = _connect_and_sync(client, FakeDhan(CLEAN_AS_API))
    account = client.get("/account").text
    for page in (landed, account):
        assert SAID in page
        assert EARLIER not in page


def test_an_empty_older_page_ends_the_fetch_quietly(client):
    """FakeDhan answers page 0 with the trades and page 1 empty, as Dhan does past its last page:
    the sync finishes, Account says Synced, never Sync failed or no trades."""
    landed = _connect_and_sync(client, FakeDhan(CLEAN_AS_API))
    account = client.get("/account").text
    assert "Sync failed" not in account
    assert "Synced" in account
    assert "had no trades" not in landed
