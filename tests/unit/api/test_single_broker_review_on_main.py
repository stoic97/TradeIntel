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

TICKET-1413 adds one figure to the Zerodha file's review, on purpose: the file has no charges
column, so its result before the calculated charges is now one tap from the headline. That figure
was put into the snapshot by hand, from the working below, not by taking the snapshot again. The
connected Dhan's figures did not move.

The Zerodha file worked by hand. NSE options, so every rate is on the premium, from rates.yaml at
October and November 2026: exchange 0.000355299 and IPFT 0.000000001 both sides (from 1 Mar 2026),
SEBI 0.000001 both sides, stamp 0.00003 on the buy, STT 0.0015 on the sell (from 1 Apr 2026), GST
0.18 on exchange + IPFT + SEBI + brokerage. Zerodha's published plan in brokerage.yaml: Rs 20 per
executed order for an option.

NIFTY call, 65 bought at 100.00 and sold at 104.00, before charges +260:
    buy 6,500:  2.3094435 + 0.0000065 + 0.0065 + 0.195 + 20
                + GST 0.18 x 22.31595 (4.016871)                           = 26.527821
    sell 6,760: 2.40182124 + 0.00000676 + 0.00676 + 10.14 + 20
                + GST 0.18 x 22.408588 (4.03354584)                        = 36.58213384
    charges 63.10995484, after charges +196.89004516
BANKNIFTY put, 30 bought at 170.00 and sold at 155.00, before charges -450:
    buy 5,100:  1.8120249 + 0.0000051 + 0.0051 + 0.153 + 20
                + GST 0.18 x 21.81713 (3.9270834)                          = 25.8972134
    sell 4,650: 1.65214035 + 0.00000465 + 0.00465 + 6.975 + 20
                + GST 0.18 x 21.656795 (3.8982231)                         = 32.5300181
    charges 58.4272315, after charges -508.4272315

Before charges -190. Charges 121.53718634. After charges -311.53718634.
The page rounds each rupee figure once, half away from zero: -190 and -312 (.537 is past half),
and the charges are Before less After as printed, -190 - (-312) = 122 (121.537 rounds to 122 too).
Each trade is on its own day, so each day prints its trade: NIFTY +196.89 is +197, BANKNIFTY's
day -508.43 is -508. Printed as parts of the result -312 (held past the day and closed the same
day; the two books under Other options), each rounds to -508 and +197 = -311, a rupee short, so
the part whose rounding moved it furthest the other way gives one: BANKNIFTY (-508.43 went up
by 0.43, NIFTY's +196.89 by 0.11) prints -509, and -509 + 197 = -312.
Changed by hand in the snapshot, from this working, for the rounding: -311 is -312, 121 is 122,
and BANKNIFTY's part -508 is -509 (held past the day, and its book row twice); its worst day
stays -508; "39 of every 100" holds (122 x 100 / 312 = 39.1).

Scope's first page as one story (rikk, 26 Dec 2026) changes both reviews' first page on purpose,
so the snapshot was taken again on that branch, every new figure read against the working above:
Where the money went prints Before charges -190, Charges -121 and the result -311 (-190 - 121 =
-311), and "Charges took 121, 39 of every 100 rupees you lost" (121 x 100 / 311 = 38.9, to the
nearest 39). The connected Dhan's: -73 after 118 of charges, so +45 before them (-73 + 118).
"""

from __future__ import annotations

import html as html_lib
import json
import os
import re
from collections import Counter
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import select

from services.production.db import models as m
from services.production.db.session import make_session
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
    # The same figures as main's, each as often. Not in main's order: the card's "How it's worked
    # ›" opener (29 Dec 2026) sits on its heading's line and holds what "How the charges were
    # counted" held at the card's foot, so those lines' figures now come first; none changed.
    assert Counter(figures) == Counter(taken[name]), (
        f"{name}: a single-broker review's figures differ from main's"
    )


def test_a_zerodha_files_own_review_is_the_same_as_on_main(client, engine):
    assert upload(client, content=ZERODHA_FILE, name="zerodha.csv").status_code in (200, 303)
    _check("zerodha_file", _review(client))


def test_the_zerodha_files_result_is_the_hand_worked_one(client, engine):
    """The working is in this file's docstring, from the rate table and Zerodha's plan."""
    assert upload(client, content=ZERODHA_FILE, name="zerodha.csv").status_code in (200, 303)
    with make_session(engine) as sess:
        trips = sess.scalars(select(m.Trip)).all()
        assert sum((t.gross for t in trips), Decimal(0)) == Decimal(-190)
        assert sum((t.fees for t in trips), Decimal(0)) == Decimal("121.53718634")
        assert sum((t.net for t in trips), Decimal(0)) == Decimal("-311.53718634")
    page = client.get("/mirror").text
    for figure in ("₹122", "−₹190", "−₹312"):
        assert figure in _figures(page)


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
