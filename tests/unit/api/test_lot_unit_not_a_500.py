"""A quantity that is not whole lots is a page, not a 500 [TICKET-1103].

The loader refuses a quantity no lot size divides (MisdeclaredQuantityUnit) and an
instrument with no profile (UnknownInstrument). The Mirror, the budget, the factors and
the reveal already turn that into the "record is not ready" page; the other routes let it
out as a bare 500. The file below is synthetic: one share-option the profile gives a lot
of 500 on that date, traded 10 units at a time, so the count is not whole lots.

Every route that reads his record says the same thing when it cannot: the "not ready" page
with its heading and the signed words for a quantity, never the exception's own text
(TICKET-1103, the 30 Nov 14:30 ruling). The signed-in page names the instrument, his own data,
from a field on the exception; the quantity, date and lot size stay off it. No route shows an
earlier reading after an unreadable upload, so no page says one does. A status that is merely
not 500 would pass a blank page.
"""

from __future__ import annotations

import re

import pytest
from fastapi.testclient import TestClient

from services.production.ctr.profiles import registry as profiles
from services.production.mirror import loader
from tests.helpers.form_token import token_for
from tests.helpers.read_again import HEADER, send, words
from tests.helpers.upload import _two_days


@pytest.fixture()
def client(client):
    """The signed-in client, but a server error comes back as a 500, as a trader would get it."""
    quiet = TestClient(client.app, raise_server_exceptions=False)
    quiet.cookies.update(client.cookies)
    return quiet


NAME = "RELIANCE 26 FEB 2500 CALL"


def _row(day: str, time: str, side: str, value: int) -> str:
    return (
        f"{day},{time},{NAME},{side},INTRADAY,NSE,Derivative,10,{value / 10:.2f},{value:.2f},Traded"
    )


FILE = (
    "\n".join(
        [
            HEADER,
            _row("2026-02-02", "09:30:00", "BUY", 25000),
            _row("2026-02-02", "10:00:00", "SELL", 26000),
        ]
    ).encode()
    + b"\n"
)

SECOND = (
    "\n".join(
        [
            HEADER,
            _row("2026-02-02", "09:30:00", "BUY", 25000),
            _row("2026-02-02", "10:00:00", "SELL", 26000),
            _row("2026-02-03", "09:30:00", "BUY", 25000),
            _row("2026-02-03", "10:00:00", "SELL", 26500),
        ]
    ).encode()
    + b"\n"
)


HEADING = "Your record is not ready yet"
NAMED = (
    "Your file has {} in a quantity that is not a whole number of lots, so Scope can't "
    "read this upload yet."
)
# His file holds the quantity, so the gap line is not said after it (TICKET-1204).
KEPT = "Nothing has been discarded."
GAP = "This is our gap, not a problem with your file."
# Not true of a quantity: no earlier reading shows, and the instrument is one Scope carries.
NOT_SAID = ("earlier reading", "does not yet carry", "as soon as the instrument is added")


def _heading(text: str) -> str | None:
    found = re.search(r"<h1[^>]*>(.*?)</h1>", text, re.DOTALL)
    return " ".join(found.group(1).split()) if found else None


def _not_ready(response, where: str = "") -> None:
    """200, the page's own heading, the signed sentence and "Nothing has been discarded.", and only the instrument of the file."""
    assert response.status_code == 200, f"{where}: {response.status_code}"
    assert _heading(response.text) == HEADING, where
    said = words(response.text)
    assert f"{NAMED.format('RELIANCE')} {KEPT}" in said, where
    assert GAP not in said, where
    for absent in NOT_SAID:
        assert absent not in said, f"{where}: {absent}"
    for leaked in (
        "NSE:",
        "2500",
        "lot size",
        "units of",
        "at any lot size",
        "2026-02-02",
        "02 Feb",
        "2 Feb",
    ):
        assert leaked not in said, f"{where}: {leaked}"
    assert not re.search(r"\b(10|500)\b", said), f"{where}: the quantity or the lot size"


def _land(response, client):
    return (
        client.get(response.headers["location"]) if response.status_code in (302, 303) else response
    )


def test_an_upload_of_a_misdeclared_quantity_says_so_in_signed_words(client):
    _not_ready(_land(send(client, FILE, "first.csv"), client), "upload")


def test_the_review_after_an_earlier_import_says_so_in_signed_words(client):
    """The review page's 'what moved' re-reads both imports; it is one of the handled sites."""
    send(client, FILE, "first.csv")
    response = send(client, SECOND, "second.csv")
    _not_ready(_land(response, client), "review with an earlier import")


@pytest.mark.parametrize(
    "path",
    [
        "/",
        "/journals",
        "/journals/catch-up",
        "/eligibility",
        "/replay",
        "/rules",
        "/rules/click",
        "/budget",
        "/challenge",
        "/mirror",
    ],
)
def test_each_page_that_reads_his_record_says_so_in_signed_words(client, path):
    send(client, FILE, "first.csv")
    _not_ready(client.get(path, follow_redirects=True), path)


def test_posting_a_pre_trade_note_says_so_in_signed_words(client):
    send(client, FILE, "first.csv")
    csrf = token_for(client)
    response = client.post("/rules/click", data={"book": "x", "reason": "x", "csrf_token": csrf})
    _not_ready(response, "POST /rules/click")


def test_posting_a_budget_says_so_in_signed_words(client):
    send(client, FILE, "first.csv")
    csrf = token_for(client)
    response = client.post(
        "/budget",
        data={"value": "1", "unit": "percent", "effective_from": "2026-02-02", "csrf_token": csrf},
    )
    _not_ready(response, "POST /budget")


def test_after_a_good_upload_the_bad_one_is_the_record_and_no_page_claims_an_earlier_reading(
    client,
):
    send(client, _two_days(), "good.csv")
    send(client, FILE, "bad.csv")
    for path in ("/", "/mirror", "/journals", "/journals/1"):
        _not_ready(client.get(path, follow_redirects=True), path)


def test_the_instrument_comes_from_the_field_never_from_the_exceptions_text(client, monkeypatch):
    def refuses(*_args, **_kwargs):
        raise loader.MisdeclaredQuantityUnit("SECRETTEXT of 999", instrument="WIDGETOIL")

    monkeypatch.setattr(loader, "load_for", refuses)
    said = words(client.get("/rules").text)
    assert NAMED.format("WIDGETOIL") in said
    assert "SECRETTEXT" not in said and "999" not in said


# An instrument the profiles do not carry: the other exception the handler turns into a page.
# Since TICKET-1286 one on an exchange Scope has a clock for is read, sized in units
# (tests/unit/mirror/test_lots_in_units.py); the page stays for an exchange with no clock at
# all, which the tests below stand in for by lending none.
UNKNOWN = (
    f"{HEADER}\n"
    "2026-02-02,09:30:00,ZZQUUX 26 FEB 100 CALL,BUY,INTRADAY,NSE,Derivative,10,2500.00,25000.00,Traded\n"
    "2026-02-02,10:00:00,ZZQUUX 26 FEB 100 CALL,SELL,INTRADAY,NSE,Derivative,10,2600.00,26000.00,Traded\n"
).encode()


@pytest.mark.parametrize("path", ["/", "/rules", "/mirror"])
def test_an_unknown_instrument_is_the_not_ready_page_without_its_text(client, monkeypatch, path):
    monkeypatch.setattr(profiles, "exchange_timezone", lambda *_args: None)
    send(client, UNKNOWN, "unknown.csv")
    response = client.get(path, follow_redirects=True)
    assert response.status_code == 200, path
    assert _heading(response.text) == HEADING, path
    said = words(response.text)
    for leaked in ("ZZQUUX", "no instrument profile", "NSE:", "multiplier"):
        assert leaked not in said, f"{path}: {leaked}"
    assert "as soon as the instrument is added" in said, path
    assert "whole number of lots" not in said and "earlier reading" not in said, path
