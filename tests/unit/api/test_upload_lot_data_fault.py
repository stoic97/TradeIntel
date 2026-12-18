"""An upload Scope's own lot data cannot size lands on the not-ready page [TICKET-1198].

Found in train-4 UAT (1164, 18154): a NIFTY contract whose lot the profile cannot name (a
by-expiry miss) is also a gap in the instrument's profile, so the Journal step swallowed it
and the upload landed on the "What we read" review page, listing the trade's date and
linking to "See your record", with no sentence. A quantity that is not whole lots (1103)
already reached the not-ready page from the upload itself.

The upload route now takes both down that one path: the signed sentence (1164, 18032) and
the gap line, with no date, quantity or lot, and no "See your record". Home and the record
page say what they said before. The file is hand-made: a NIFTY contract expiring on
24 Dec 2014, older than the series the profile states, traded 75 units at a time.

TICKET-1286 (gate 3) replaced that path: a contract whose lot is not known is sized in units,
so the upload, Home and the record read it, and none of them is the not-ready page. A quantity
that is not whole lots of a known lot still lands there.
"""

from __future__ import annotations

import re

import pytest

from tests.helpers import worlds
from tests.helpers.read_again import HEADER, send, words


@pytest.fixture()
def client(client):
    """The signed-in client, but a server error comes back as a 500, as a trader would get it."""
    return worlds.quiet(client)


HEADING = "Your record is not ready yet"
OUR_GAP = "This is our gap, not a problem with your file. Nothing has been discarded."
MISSING = (
    "Scope is missing the lot size for {} on the date of one of your trades, so it "
    "can't read this upload yet."
)
QUANTITY = (
    "Your file has {} in a quantity that is not a whole number of lots, so Scope "
    "can't read this upload yet."
)


def _rows(name: str, day: str, quantity: int) -> bytes:
    lines = [HEADER]
    for time, side, value in (("09:30:00", "BUY", 25000), ("10:00:00", "SELL", 26000)):
        lines.append(
            f"{day},{time},{name},{side},INTRADAY,NSE,Derivative,{quantity},"
            f"{value / quantity:.2f},{value:.2f},Traded"
        )
    return "\n".join(lines).encode() + b"\n"


OLD_NIFTY = _rows("NIFTY 24 DEC 8000 CALL", "2014-12-01", 75)
SHARE_OPTION = _rows("RELIANCE 26 FEB 2500 CALL", "2026-02-02", 10)


def _heading(text: str) -> str | None:
    found = re.search(r"<h1[^>]*>(.*?)</h1>", text, re.DOTALL)
    return " ".join(found.group(1).split()) if found else None


def _land(response, client):
    return (
        client.get(response.headers["location"]) if response.status_code in (302, 303) else response
    )


def _reads_the_record(response, where: str):
    assert response.status_code == 200, f"{where}: {response.status_code}"
    assert _heading(response.text) != HEADING, f"{where}: {_heading(response.text)!r}"
    said = words(response.text)
    assert MISSING.format("NIFTY") not in said, where
    assert "whole number of lots" not in said, f"{where}: blames his quantity"


def test_an_upload_with_no_lot_for_its_contract_is_read_in_units(client):
    landed = _land(send(client, OLD_NIFTY, "old_nifty.csv"), client)
    _reads_the_record(landed, "upload")


def test_an_htmx_upload_with_no_lot_for_its_contract_is_not_the_not_ready_page(client):
    csrf = re.search(r'name="csrf_token" value="([^"]+)"', client.get("/upload").text).group(1)
    response = client.post(
        "/upload",
        data={"csrf_token": csrf},
        files={"file": ("old_nifty.csv", OLD_NIFTY, "text/csv")},
        headers={"HX-Request": "true"},
        follow_redirects=False,
    )
    assert response.status_code in (200, 303), response.status_code
    assert _heading(response.text) != HEADING
    assert MISSING.format("NIFTY") not in words(response.text)


def test_home_and_the_record_page_read_the_record(client):
    send(client, OLD_NIFTY, "old_nifty.csv")
    _reads_the_record(client.get("/", follow_redirects=True), "home")
    _reads_the_record(client.get("/mirror"), "record")


def test_a_quantity_no_lot_divides_keeps_its_own_sentence_on_the_upload_route(client):
    landed = _land(send(client, SHARE_OPTION, "share_option.csv"), client)
    assert landed.status_code == 200
    assert _heading(landed.text) == HEADING
    said = words(landed.text)
    # His file holds the quantity, so the gap line is not said after it (TICKET-1204).
    assert f"{QUANTITY.format('RELIANCE')} Nothing has been discarded." in said
    assert "This is our gap" not in said
    assert "is missing the lot size" not in said
    assert "See your record" not in landed.text
