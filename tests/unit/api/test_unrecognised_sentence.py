"""TICKET-1508: the refusal of a file with no column to name as missing reads as a sentence.

The two headers are made up and carry a price, a quantity and a time, so none of the three can
be named, and the sentence falls back to its general words. Each test asks for the page's start
and those words, so that it cannot pass on some other refusal.
"""

from __future__ import annotations

import re
from html import unescape

import pytest

from tests.helpers.form_token import token_for


def said(html: str) -> str:
    main = html.split("<main", 1)[1].split("</main>", 1)[0]
    return " ".join(unescape(re.sub(r"<[^>]+>", " ", main)).split())


@pytest.mark.parametrize(
    ("broker", "header", "looks"),
    [
        # read on upload
        ("zerodha", b"Symbol,Price,Quantity,Trade Time", "a file we do not recognise"),
        # refused where he would have confirmed the columns
        ("kotak", b"Symbol,Price,Quantity,Trade Time,Realised P&L", "a profit-and-loss statement"),
    ],
)
def test_the_refusal_page_does_not_say_no_the(client, broker, header, looks):
    response = client.post(
        "/upload",
        data={"csrf_token": token_for(client), "broker": broker},
        files=[("file", ("made_up.csv", header + b"\nWIDGET,1,1,10:00:00\n", "text/csv"))],
        follow_redirects=True,
    )
    text = said(response.text)
    assert f"This looks like {looks}" in text
    assert "trade-level detail we need" in text
    assert "no the" not in text
