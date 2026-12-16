"""TICKET-1030 gate line 3: "After two straight losses" leads with the averages it already prints,
then its honest line, and its headline figure is the after-two-losses group (with 1025 gate 5).

Read off the served pages of a made-up record, worked by hand below.
"""

from __future__ import annotations

import os
import re
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from services.production.api import routes_upload
from services.production.api.app import create_app
from services.production.db.session import make_engine, run_migrations
from tests.helpers.scope_chapters import readable
from tests.helpers.upload import DUPES, sign_up, upload

# One day, 2 Nov 2026: six round trips of one MCX call, 100 a lot, each bought at ₹50.00, opened
# 20 minutes apart and closed 10 minutes later, none open when the next starts. Kept gross, as the
# sample tradebook is (routes_upload._charges_for returns None), so each result is the price move.
# Results in order: −100, −200, +300, −50, −151, −25.
#
# Opened once at least two earlier trades that day had closed: the 3rd to the 6th, 4 trades.
# Of those, right after two losses in a row:
#   3rd (+300): the 1st and 2nd both lost            -> yes
#   4th (−50):  the 2nd lost, the 3rd made money      -> no
#   5th (−151): the 3rd made money                    -> no
#   6th (−25):  the 4th and 5th both lost             -> yes
# The after-two-losses group: 2 trades, averaging (300 − 25) / 2 = +137.5.
# The other trades after two had closed: 2, averaging (−50 − 151) / 2 = −100.5.
# Six trades are under B2's minimum, so the finding sentence is off: the honest line shows.
NETS = (-100, -200, 300, -50, -151, -25)

HEADLINE = "2 trades"  # the group, not the 4 opened after two closes
AVERAGES = (
    "After two straight losses you averaged +₹137.5 a trade; "
    "on your other trades after two had closed, −₹100.5."
)
HONEST = "No difference we can stand behind."


def _tradebook() -> bytes:
    header = (DUPES / "clean.csv").read_text().splitlines()[0]
    rows = []
    for i, net in enumerate(NETS):
        opened = 9 * 60 + 15 + 20 * i
        sell = Decimal("50.00") + Decimal(net) / 100
        for minutes, side, price in (
            (opened, "BUY", Decimal("50.00")),
            (opened + 10, "SELL", sell),
        ):
            rows.append(
                f"2026-11-02,{minutes // 60:02d}:{minutes % 60:02d}:00,WIDGETOIL 19 NOV 5000 CALL,"
                f"{side},INTRADAY,MCX,Commodity,100,{price:.2f},{price * 100:.2f},Traded"
            )
    return ("\n".join([header, *rows]) + "\n").encode()


@pytest.fixture()
def client(monkeypatch):
    monkeypatch.setattr(routes_upload, "_charges_for", lambda *_args: None)
    engine = make_engine(os.environ["SCOPE_DB"])
    run_migrations(engine)
    c = sign_up(TestClient(create_app()), engine, "S-1", "headlinereader")
    assert upload(c, content=_tradebook()).status_code == 303
    return c


def test_the_down_page_opens_with_the_group_then_the_averages_then_the_honest_line(client):
    page = client.get("/mirror/fact/down").text
    hero = re.search(
        r'<div class="fact__figure"><span class="num num--hero">(.*?)</span></div>', page, re.DOTALL
    )
    assert hero, "the page has no headline figure"
    assert readable(hero[1]) == HEADLINE
    head = readable(page)
    assert head.index(HEADLINE) < head.index(AVERAGES) < head.index(HONEST)


def test_the_card_and_the_nav_show_the_same_headline_as_the_page(client):
    chapter = client.get("/mirror/chapter/3").text
    card = chapter.split('<span class="story-card__num">1</span>')[1]
    assert readable(re.search(r'class="story-card__figure">(.*?)</span>', card)[1]) == HEADLINE
    assert readable(card).index(AVERAGES) < readable(card).index(HONEST)
    page = readable(client.get("/mirror/fact/down").text)
    assert f"{HEADLINE} right after two losses" in page  # All pages: the chapter wedge, read aloud
    assert "4 trades right after two losses" not in page
