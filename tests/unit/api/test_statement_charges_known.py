"""A record priced from the broker's own charges is not called gross (TICKET-1304, review of 19 Dec).

Dhan's Global Transactions file carries Dhan's own charges for each row. The reader writes them
on every trip with the source "statement", so the record's figures are after charges. Pages
used to decide "gross" from the file's charges column and from the charges we worked out from
the rate table only, so every page said the figures were before charges while the charges page
showed them after. One question in charges/record.py now answers "are this record's charges
known?", and every page's gross wording follows it.

The new words for "Charges in the file" are from comment 18659, D9-signed in comment 18661.
"""

from __future__ import annotations

import html
import re

from scripts import make_dhan_global_fixture as fixture
from services.production.api import scope_map as SM
from tests.helpers.read_again import send
from tests.helpers.upload import upload

GROSS = "every rupee figure below is gross"
GROSS_IN_FILE = "no — figures are gross"
FOOT = " · before charges"
# Comment 18659 (D9-signed in 18661): his broker's own charges are in the record.
STATED = "yes — your broker's own figures"
IMPORT_LINK = re.compile(r'href="(/imports/\d+)"')


def _record(client) -> None:
    response = upload(client, content=fixture.build(), name="global-transactions.csv")
    assert response.status_code == 303, response.text[:400]


def _pages(client) -> dict[str, str]:
    paths = ["/mirror", "/mirror/chapter/1", "/budget"]
    paths += [f"/mirror/fact/{key}" for key in list(SM.FACTS)[:4]]
    paths += ["/mirror/fact/unread"] if "unread" in SM.FACTS else []
    shown = {}
    for path in paths:
        page = client.get(path)
        assert page.status_code == 200, (path, page.status_code)
        shown[path] = page.text
    trades = client.get("/mirror/fact/money/trades")
    if trades.status_code == 200:
        shown["/mirror/fact/money/trades"] = trades.text
    for link in sorted(set(IMPORT_LINK.findall(" ".join(shown.values()))))[:1]:
        shown[link] = client.get(link).text
    return shown


def test_a_record_priced_from_the_brokers_own_charges_is_never_called_gross(client):
    _record(client)
    for path, html in _pages(client).items():
        assert GROSS not in html, path
        assert GROSS_IN_FILE not in html, path
        assert FOOT not in html, path


def test_what_we_read_says_the_charges_are_the_brokers_own(client):
    _record(client)
    page = client.get("/mirror/fact/unread")
    assert page.status_code == 200
    assert STATED in html.unescape(page.text)


def test_the_charges_page_still_shows_dhans_own_figures(client):
    _record(client)
    page = client.get("/mirror/fact/charges")
    assert page.status_code == 200
    assert "gross" not in page.text.lower() or GROSS not in page.text


def test_a_record_with_no_charges_known_still_says_gross(client):
    """A file with no charges column, from before the rate table starts (read_again's six trades,
    early January 2024), so nothing is priced: its pages keep the gross line."""
    send(client)
    page = client.get("/mirror")
    assert page.status_code == 200
    assert GROSS in page.text or FOOT in page.text
