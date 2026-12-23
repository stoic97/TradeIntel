"""TICKET-1380: the Account page offered "Upload a tradebook" twice, a link in Your accounts beside
"Connect another broker" and a full-width button again under Your uploads.

Gate 1: the Account page offers "Upload a tradebook" once, on the rendered page.
Gate 2: "Connect another broker" is still offered.

The link in Your accounts stays; the button under Your uploads goes. The words are read from
their one source, your_accounts, so this never pins wording on its own.
"""

from __future__ import annotations

import html as html_lib
import re

from services.production.api import your_accounts as ya
from tests.helpers.kite_fake import SAME_DAY_AS_CONSOLE
from tests.helpers.upload import upload


def _account(client) -> str:
    page = client.get("/account")
    assert page.status_code == 200
    return page.text


def _offers(page: str, words: str) -> list[str]:
    """Every link or button on the page whose own text is ``words``."""
    found = re.findall(r"<(?:a|button)\b[^>]*>(.*?)</(?:a|button)>", page, flags=re.S)
    return [t for t in found if html_lib.unescape(re.sub(r"<[^>]+>", "", t)).strip() == words]


def _your_accounts(page: str) -> str:
    # The Account page as one story: the hero offers the upload and another broker, once.
    found = re.search(r'<section class="hs-ap on-navy ax-hero".*?</section>', page, flags=re.S)
    assert found, "no hero on /account"
    return found.group(0)


def test_with_nothing_uploaded_the_page_offers_the_upload_once(client):
    page = _account(client)
    assert len(_offers(page, ya.UPLOAD_A_TRADEBOOK)) == 1


def test_with_an_upload_the_page_offers_the_upload_once(client):
    upload(client, content=SAME_DAY_AS_CONSOLE.encode(), name="tradebook-ZZ0001.csv")
    page = _account(client)
    assert len(_offers(page, ya.UPLOAD_A_TRADEBOOK)) == 1


def test_the_one_upload_is_the_link_in_your_accounts(client):
    page = _account(client)
    assert len(_offers(_your_accounts(page), ya.UPLOAD_A_TRADEBOOK)) == 1
    assert "account__upload" not in page


def test_connect_another_broker_is_still_offered(client):
    page = _account(client)
    assert len(_offers(_your_accounts(page), ya.CONNECT_ANOTHER)) == 1
