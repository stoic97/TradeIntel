"""TICKET-1136: each worst day says the run page's sentences where the list shows it.

The five worst days are each a collapsed ``<details>``; only its ``<summary>`` shows until the
day is tapped. The run page's sentences (switched between calls and puts, size after losses,
back in within 2 minutes) were drawn after the summary, inside the collapsed part, so the list
showed only "First trade ..., then N more trades; M lost." These tests read the sentences off
the summary of each day on the rendered page, and check that a sentence which does not hold for
a day leaves no line, empty or zero, behind.

Every trade here is made up and every figure is worked by hand below. The record is put behind
the route in place of the demo file's trades.
"""

from __future__ import annotations

import html as html_lib
import re
from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

from services.production.api.app import create_app
from services.production.mirror import loader
from services.production.mirror import metrics as mx
from services.shared.schemas import scope_v1 as s
from tests.helpers.upload import CSRF, sign_up

IST = ZoneInfo("Asia/Kolkata")
D = Decimal


def trip(tid: str, opened: str, closed: str, net: int, side: str, quantity: int = 75) -> mx.Trip:
    entry = datetime.fromisoformat(opened).replace(tzinfo=IST)
    leave = datetime.fromisoformat(closed).replace(tzinfo=IST)
    line = mx.TradeLine(
        "NIFTY",
        "OPT",
        "Buy",
        quantity,
        D(100),
        D(100),
        D(net),
        strike=D(24000),
        option_type=side,
        entry_ts=entry,
    )
    return mx.Trip(
        trip_id=tid,
        symbol="NIFTY",
        trading_day=entry.date().isoformat(),
        entry_ts=entry,
        exit_ts=leave,
        holding_seconds=int((leave - entry).total_seconds()),
        net=D(net),
        lots=quantity // 75,
        risk_unit_source=s.RiskUnitSourceV1.PREMIUM_PAID,
        is_option=True,
        lines=(line,),
    )


def plain(fragment: str) -> str:
    return re.sub(r"\s+", " ", html_lib.unescape(re.sub(r"<[^>]+>", " ", fragment))).strip()


# Five made-up days, all NIFTY options, so all five are the five worst days. In the order opened:
#
# 16 Mar (net -300), the worst day:
#   a1 CE 1 lot  09:00-09:05 -100
#   a2 PE 1 lot  09:06-09:10 -100   back in 60 s after a1 closed; a switch (CE -> PE)
#   a3 CE 3 lots 09:11-09:20 -100   back in 60 s after a2 closed; a switch (PE -> CE);
#                                   size 75 -> 225, straight after 2 losses
#   Switches 2; size tripled after two losses (75 -> 225); back in within 2 minutes 2 of 2.
#
# 17 Mar (net -200): one switch and nothing else.
#   b1 CE 1 lot 09:00-09:10 -100
#   b2 PE 1 lot 10:00-10:10 -100    a switch (CE -> PE); back in after 50 minutes, not within 2;
#                                   same size, so no size step
#   Switches 1 ("once"); no size line; no back-in line (0 within 2 minutes says nothing).
#
# 18, 19, 20 Mar (net -50 each): one call each. No switch, no size step, no re-entry.
RECORD = [
    trip("a1", "2026-03-16T09:00", "2026-03-16T09:05", -100, "CE"),
    trip("a2", "2026-03-16T09:06", "2026-03-16T09:10", -100, "PE"),
    trip("a3", "2026-03-16T09:11", "2026-03-16T09:20", -100, "CE", quantity=225),
    trip("b1", "2026-03-17T09:00", "2026-03-17T09:10", -100, "CE"),
    trip("b2", "2026-03-17T10:00", "2026-03-17T10:10", -100, "PE"),
    trip("c1", "2026-03-18T09:00", "2026-03-18T09:10", -50, "CE"),
    trip("d1", "2026-03-19T09:00", "2026-03-19T09:10", -50, "CE"),
    trip("e1", "2026-03-20T09:00", "2026-03-20T09:10", -50, "CE"),
]

SWITCH_TWICE = "You switched between calls and puts 2 times."
SWITCH_ONCE = "You switched between calls and puts once."
SIZE = "After two losses you tripled your size (75 → 225)."
BACK_IN = "2 of 2 times, you were back in within 2 minutes."


@pytest.fixture()
def worst_days_page(engine, monkeypatch) -> str:
    """The worst-days page, read from RECORD in place of the demo file's trades."""
    client = sign_up(TestClient(create_app()), engine, "D-9", "worstsentences")
    client.post(
        "/upload/demo", data={"csrf_token": CSRF.search(client.get("/upload").text).group(1)}
    )
    real = loader.load_for
    monkeypatch.setattr(loader, "load_for", lambda sess, trader: (RECORD, real(sess, trader)[1]))
    response = client.get("/mirror/fact/worst-days")
    assert response.status_code == 200
    return response.text


def block_of(page: str, iso: str) -> str:
    m = re.search(rf'<details class="day-block" id="day-{iso}">.*?</details>', page, re.DOTALL)
    assert m, f"no block for {iso}"
    return m.group(0)


def summary_of(page: str, iso: str) -> str:
    """What the list shows of a day before it is tapped: its <summary>."""
    m = re.search(r"<summary[^>]*>.*?</summary>", block_of(page, iso), re.DOTALL)
    assert m, f"no summary for {iso}"
    return m.group(0)


def test_all_five_worst_days_are_on_the_page(worst_days_page):
    for iso in ("2026-03-16", "2026-03-17", "2026-03-18", "2026-03-19", "2026-03-20"):
        block_of(worst_days_page, iso)


def test_the_worst_day_shows_its_three_run_page_sentences_without_a_tap(worst_days_page):
    shown = plain(summary_of(worst_days_page, "2026-03-16"))
    assert SWITCH_TWICE in shown
    assert SIZE in shown
    assert BACK_IN in shown


def test_a_day_with_a_switch_alone_shows_only_the_switch(worst_days_page):
    shown = plain(summary_of(worst_days_page, "2026-03-17"))
    assert SWITCH_ONCE in shown
    assert "your size" not in shown
    assert "back in within" not in shown


def test_each_sentence_is_said_once_per_day(worst_days_page):
    block = plain(block_of(worst_days_page, "2026-03-16"))
    assert block.count(SWITCH_TWICE) == 1
    assert block.count(SIZE) == 1
    assert block.count(BACK_IN) == 1


@pytest.mark.parametrize("iso", ["2026-03-18", "2026-03-19", "2026-03-20"])
def test_a_day_where_no_sentence_holds_shows_no_line(worst_days_page, iso):
    block = block_of(worst_days_page, iso)
    assert "day-block__story" not in block
    text = plain(block)
    assert "switched between calls and puts" not in text
    assert "your size" not in text
    assert "back in within" not in text


def test_no_story_line_on_the_page_is_empty_or_zero(worst_days_page):
    for line in re.findall(
        r'<(?:p|span) class="mirror[^"]*">(.*?)</(?:p|span)>', worst_days_page, re.DOTALL
    ):
        said = plain(line)
        if "switched" in said or "your size" in said or "back in within" in said:
            assert said, "an empty story line"
            assert not said.startswith("0 of"), said
            assert " 0 times" not in said, said
    for block in re.findall(r'<details class="day-block".*?</details>', worst_days_page, re.DOTALL):
        if "day-block__story" in block:
            text = plain(block)
            assert any(
                w in text for w in ("switched between calls", "your size", "back in within")
            ), "a story block with no sentence in it"
