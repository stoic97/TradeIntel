"""TICKET-1289 gate 3: each broker's own review stays as it is on main.

A single-broker review's figures, drawn on this branch, are checked against the same review's
figures drawn on main before this ticket, committed in data/golden/single_broker_review_main.json.
Two single-broker records are drawn: a made-up Zerodha file uploaded, and Dhan connected through
the fake. Each page's figures (every rupee amount, count and rate in the order the page prints
them) must be the same as main's, figure for figure. Three stamps are left out, because they are
not figures of his record: the broker chip's "From your file of {date}" and "Fetched {date},
{time}" (the day the test runs), and the footer's "Scope version {sha}" (the commit drawing it).

This file imports nothing this ticket adds, so it runs unchanged on main. To take the snapshot
again, from a checkout of main:

    SINGLE_BROKER_SNAPSHOT_WRITE=1 uv run pytest -n 0 tests/unit/api/test_single_broker_review_on_main.py

Taken on main 2b189363 (21 Dec 2026). All of it is made-up data.
"""

from __future__ import annotations

import html as html_lib
import json
import os
import re
from pathlib import Path

import pytest

from tests.helpers.dhan_fake import CLEAN_AS_API, FakeDhan, made_up_token
from tests.helpers.form_token import token_for
from tests.helpers.upload import upload

SNAPSHOT = Path("data/golden/single_broker_review_main.json")
WRITE = os.environ.get("SINGLE_BROKER_SNAPSHOT_WRITE") == "1"

ZERODHA_HEADER = Path("data/fixtures/zerodha_tradebook_sample.csv").read_text().splitlines()[0]
# Made up, in the committed Zerodha fixture's layout: a NIFTY option round trip on 14 Oct 2026 and
# a BANKNIFTY option held overnight in November.
ZERODHA_FILE = (
    "\n".join(
        [
            ZERODHA_HEADER,
            "NIFTY26OCT24000CE,,2026-10-14,NFO,FO,,buy,false,65,100.00,41000001,1110000000000001,"
            "2026-10-14T11:00:00,2026-10-27",
            "NIFTY26OCT24000CE,,2026-10-14,NFO,FO,,sell,false,65,104.00,41000002,1110000000000002,"
            "2026-10-14T12:30:00,2026-10-27",
            "BANKNIFTY26NOV52000PE,,2026-11-10,NFO,FO,,buy,false,30,170.00,41000003,1110000000000003,"
            "2026-11-10T11:00:00,2026-11-24",
            "BANKNIFTY26NOV52000PE,,2026-11-11,NFO,FO,,sell,false,30,155.00,41000004,1110000000000004,"
            "2026-11-11T14:00:00,2026-11-24",
        ]
    ).encode()
    + b"\n"
)
CLIENT_ID = "1000000001"

# The chip's stamps carry the day the test runs, and the footer's the commit drawing the page;
# none is a figure of his record.
STAMPS = re.compile(
    r"From your file of \d{1,2} \w{3} \d{4}"
    r"|Fetched \d{1,2} \w{3} \d{4}, \d{2}:\d{2}"
    r"|Scope version [0-9a-z]+"
)
FIGURE = re.compile(r"[−-]?₹?\d[\d,]*(?:\.\d+)?%?")


def _figures(html: str) -> list[str]:
    html = re.sub(r"<(script|style)\b.*?</\1>", " ", html, flags=re.S)
    # What each dial wedge opens, said again for a screen reader in the list under the dial: the
    # names of the screen's blocks ("Your first 30 minutes"), not figures of his record.
    html = re.sub(r'<span class="visually-hidden home-groups__opens">.*?</span>', " ", html)
    text = re.sub(r"\s+", " ", html_lib.unescape(re.sub(r"<[^>]+>", " ", html)))
    return FIGURE.findall(STAMPS.sub(" ", text))


def _review(client) -> list[str]:
    page = client.get("/mirror")
    assert page.status_code == 200
    figures = _figures(page.text)
    assert figures, "the review prints figures"
    return figures


def _check(name: str, figures: list[str]) -> None:
    taken = json.loads(SNAPSHOT.read_text(encoding="utf-8")) if SNAPSHOT.exists() else {}
    if WRITE:
        taken[name] = figures
        SNAPSHOT.write_text(json.dumps(taken, ensure_ascii=False, indent=1) + "\n", "utf-8")
        pytest.skip("snapshot written; commit it only from a checkout of main")
    assert figures == taken[name], f"{name}: a single-broker review's figures differ from main's"


def test_a_zerodha_files_own_review_is_the_same_as_on_main(client, engine):
    assert upload(client, content=ZERODHA_FILE, name="zerodha.csv").status_code in (200, 303)
    _check("zerodha_file", _review(client))


def test_a_connected_dhans_own_review_is_the_same_as_on_main(client, engine):
    client.app.state.dhan_transport = FakeDhan(CLEAN_AS_API)
    answer = client.post(
        "/connect/dhan",
        data={
            "csrf_token": token_for(client),
            "client_id": CLIENT_ID,
            "token": made_up_token(CLIENT_ID),
            "agree": "yes",
        },
        follow_redirects=False,
    )
    assert answer.status_code == 303
    assert client.get(answer.headers["location"]).status_code == 200
    _check("dhan_connected", _review(client))
