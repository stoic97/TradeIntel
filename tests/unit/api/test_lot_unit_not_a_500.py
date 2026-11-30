"""A quantity that is not whole lots is a page, not a 500 [TICKET-1103].

The loader refuses a quantity no lot size divides (MisdeclaredQuantityUnit) and an
instrument with no profile (UnknownInstrument). The Mirror, the budget, the factors and
the reveal already turn that into the "record is not ready" page; the other routes let it
out as a bare 500. The file below is synthetic: one share-option the profile gives a lot
of 500 on that date, traded 10 units at a time, so the count is not whole lots.

Every route that reads his record says the same thing when it cannot: the "not ready" page
with its heading and the signed sentence for a quantity, never the exception's own text
(TICKET-1103 review, 30 Nov). A status that is merely not 500 would pass a blank page.
"""

from __future__ import annotations

import re

import pytest
from fastapi.testclient import TestClient

from tests.helpers.read_again import HEADER, send, words
from tests.helpers.upload import CSRF


@pytest.fixture()
def client(client):
    """The signed-in client, but a server error comes back as a 500, as a trader would get it."""
    quiet = TestClient(client.app, raise_server_exceptions=False)
    quiet.cookies.update(client.cookies)
    return quiet


NAME = "RELIANCE 26 FEB 2500 CALL"


def _row(day: str, time: str, side: str, value: int) -> str:
    return (f"{day},{time},{NAME},{side},INTRADAY,NSE,Derivative,10,{value / 10:.2f},"
            f"{value:.2f},Traded")


FILE = "\n".join([
    HEADER,
    _row("2026-02-02", "09:30:00", "BUY", 25000),
    _row("2026-02-02", "10:00:00", "SELL", 26000),
]).encode() + b"\n"

SECOND = "\n".join([
    HEADER,
    _row("2026-02-02", "09:30:00", "BUY", 25000),
    _row("2026-02-02", "10:00:00", "SELL", 26000),
    _row("2026-02-03", "09:30:00", "BUY", 25000),
    _row("2026-02-03", "10:00:00", "SELL", 26500),
]).encode() + b"\n"


HEADING = "Your record is not ready yet"
SENTENCE = ("Your file gives a quantity that is not a whole number of lots, so Scope can't read "
            "this upload yet. Nothing was lost; your earlier reading still shows.")


def _heading(text: str) -> str | None:
    found = re.search(r"<h1[^>]*>(.*?)</h1>", text, re.DOTALL)
    return " ".join(found.group(1).split()) if found else None


def _not_ready(response, where: str = "") -> None:
    """200, the page's own heading, the signed sentence, and nothing of the file."""
    assert response.status_code == 200, f"{where}: {response.status_code}"
    assert _heading(response.text) == HEADING, where
    said = words(response.text)
    assert SENTENCE in said, where
    for leaked in ("RELIANCE", "lot size", "units of", "whole number of lots at any"):
        assert leaked not in said, f"{where}: {leaked}"


def _land(response, client):
    return client.get(response.headers["location"]) if response.status_code in (302, 303) else response


def test_an_upload_of_a_misdeclared_quantity_says_so_in_signed_words(client):
    _not_ready(_land(send(client, FILE, "first.csv"), client), "upload")


def test_the_review_after_an_earlier_import_says_so_in_signed_words(client):
    """The review page's 'what moved' re-reads both imports; it is one of the handled sites."""
    send(client, FILE, "first.csv")
    response = send(client, SECOND, "second.csv")
    _not_ready(_land(response, client), "review with an earlier import")


@pytest.mark.parametrize("path", [
    "/", "/journals", "/journals/catch-up", "/eligibility", "/replay", "/rules", "/rules/click",
    "/budget", "/challenge", "/mirror",
])
def test_each_page_that_reads_his_record_says_so_in_signed_words(client, path):
    send(client, FILE, "first.csv")
    _not_ready(client.get(path, follow_redirects=True), path)


def test_posting_a_pre_trade_note_says_so_in_signed_words(client):
    send(client, FILE, "first.csv")
    csrf = CSRF.search(client.get("/rules/set?factor=most_trades").text).group(1)
    response = client.post("/rules/click", data={"book": "x", "reason": "x", "csrf_token": csrf})
    _not_ready(response, "POST /rules/click")


def test_posting_a_budget_says_so_in_signed_words(client):
    send(client, FILE, "first.csv")
    csrf = CSRF.search(client.get("/rules/set?factor=most_trades").text).group(1)
    response = client.post("/budget", data={"value": "1", "unit": "percent",
                                            "effective_from": "2026-02-02", "csrf_token": csrf})
    _not_ready(response, "POST /budget")


# An instrument the profiles do not carry: the other exception the handler turns into a page.
UNKNOWN = (f"{HEADER}\n"
           "2026-02-02,09:30:00,ZZQUUX 26 FEB 100 CALL,BUY,INTRADAY,NSE,Derivative,10,2500.00,25000.00,Traded\n"
           "2026-02-02,10:00:00,ZZQUUX 26 FEB 100 CALL,SELL,INTRADAY,NSE,Derivative,10,2600.00,26000.00,Traded\n"
           ).encode()


@pytest.mark.parametrize("path", ["/", "/rules", "/mirror"])
def test_an_unknown_instrument_is_the_not_ready_page_without_its_text(client, path):
    send(client, UNKNOWN, "unknown.csv")
    response = client.get(path, follow_redirects=True)
    assert response.status_code == 200, path
    assert _heading(response.text) == HEADING, path
    said = words(response.text)
    for leaked in ("ZZQUUX", "no instrument profile", "NSE:", "multiplier"):
        assert leaked not in said, f"{path}: {leaked}"
