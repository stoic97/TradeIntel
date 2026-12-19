"""TICKET-1204: two lines that read wrong on the trader's-eye read.

Gate (approved by rikk, as founder, 13 Dec 2026; both lines are D9-signed on the ticket):
1. Not-ready page, a quantity that is not whole lots (1103): the sentence naming his file is no
   longer followed by "This is our gap, not a problem with your file.", which contradicts it.
   "Nothing has been discarded." stays. The lot-data case (1164, 1198) keeps the gap line,
   because there the gap really is ours.
2. Budget page: a number recorded after the date it starts from no longer says "about a period
   that had already passed". It says which period, from the From date to the day he recorded
   it, and why that matters: it covers trades he had already taken.
3. Rendered: both pages' words as signed.

The files are hand-made: a share option the profile gives a lot of 500, traded 10 at a time
(not whole lots), and a NIFTY contract expiring 23 Jul 2020, older than the profile's series
(our lot data at fault).
"""

from __future__ import annotations

import re
from datetime import timedelta

import pytest

from services.production.api.routes_budget import _today
from services.production.mirror import loader
from tests.helpers import worlds
from tests.helpers.form_token import token_for
from tests.helpers.read_again import HEADER, send, words

HEADING = "Your record is not ready yet"
QUANTITY = (
    "Your file has RELIANCE in a quantity that is not a whole number of lots, so Scope "
    "can't read this upload yet."
)
MISSING = (
    "Scope is missing the lot size for NIFTY on the date of one of your trades, so it "
    "can't read this upload yet."
)
GAP = "This is our gap, not a problem with your file."
KEPT = "Nothing has been discarded."

OLD = "about a period that had already passed"


@pytest.fixture()
def quiet(client):
    """The signed-in client, but a server error comes back as a 500, as a trader would get it."""
    return worlds.quiet(client)


def _rows(name: str, day: str, quantity: int) -> bytes:
    lines = [HEADER]
    for time, side, value in (("09:30:00", "BUY", 25000), ("10:00:00", "SELL", 26000)):
        lines.append(
            f"{day},{time},{name},{side},INTRADAY,NSE,Derivative,{quantity},"
            f"{value / quantity:.2f},{value:.2f},Traded"
        )
    return "\n".join(lines).encode() + b"\n"


SHARE_OPTION = _rows("RELIANCE 26 FEB 2500 CALL", "2026-02-02", 10)


def _landed(client, response):
    return (
        client.get(response.headers["location"]) if response.status_code in (302, 303) else response
    )


def _not_ready(client, file: bytes) -> str:
    page = _landed(client, send(client, file, "first.csv"))
    assert page.status_code == 200
    found = re.search(r"<h1[^>]*>(.*?)</h1>", page.text, re.DOTALL)
    assert found and " ".join(found.group(1).split()) == HEADING
    return words(page.text)


# ---------- 1. the not-ready page ----------


def test_a_quantity_reads_its_sentence_then_nothing_discarded_and_no_gap_line(quiet):
    said = _not_ready(quiet, SHARE_OPTION)
    assert f"{QUANTITY} {KEPT}" in said
    assert GAP not in said
    assert "not a problem with your file" not in said


def test_the_same_quantity_on_home_and_the_record_page_has_no_gap_line(quiet):
    send(quiet, SHARE_OPTION, "first.csv")
    for path in ("/", "/mirror"):
        said = words(quiet.get(path, follow_redirects=True).text)
        assert f"{QUANTITY} {KEPT}" in said, path
        assert GAP not in said, path


def test_our_lot_data_at_fault_keeps_the_gap_line(quiet, monkeypatch):
    """Since TICKET-1286 a real upload's lot gap is sized in units, so the page is reached here
    by the loader raising the fault itself, as any future gap would."""
    send(quiet, SHARE_OPTION, "first.csv")

    def refuses(*_args, **_kwargs):
        raise loader.LotDataFault("lot data", instrument="NIFTY")

    monkeypatch.setattr(loader, "load_for", refuses)
    page = quiet.get("/", follow_redirects=True)
    found = re.search(r"<h1[^>]*>(.*?)</h1>", page.text, re.DOTALL)
    assert found and " ".join(found.group(1).split()) == HEADING
    assert f"{MISSING} {GAP} {KEPT}" in words(page.text)


# ---------- 2. the budget page ----------


def _budget(client, effective_from: str) -> str:
    csrf = token_for(client)
    client.post(
        "/budget",
        data={"value": "3000", "unit": "INR", "effective_from": effective_from, "csrf_token": csrf},
    )
    return " ".join(words(client.get("/budget").text).split())


def test_a_number_recorded_after_its_start_says_which_trades_it_covers(client):
    said = _budget(client, "2026-09-01")
    assert (
        "it covers trades you had already taken, from 01 Sep 2026 to the day you recorded it"
    ) in said
    assert OLD not in said


def test_a_number_from_today_says_nothing_of_trades_already_taken(client):
    said = _budget(client, _today().isoformat())
    assert "trades you had already taken" not in said
    assert OLD not in said


def test_the_new_line_is_said_from_the_day_before_today_too(client):
    day = _today() - timedelta(days=1)
    said = _budget(client, day.isoformat())
    assert "it covers trades you had already taken, from" in said
