"""TICKET-1382 gates 1 and 2: All my brokers prints its held line with held_not_counted.

The line under "Your result, all your brokers" takes its words from
``formatting.held_not_counted``, the one place they live, and reads exactly as it did before:
for one position held past the day and for several. Each case renders the real page through the
shared client, from two made-up brokers' records built with the shared trip builder; only which
records the page reads is set here, so the review is built and drawn as for any trader.
"""

from __future__ import annotations

import html as html_lib
import re
from pathlib import Path

import pytest

from services.production.api import all_brokers
from services.production.ctr.adapters import units
from services.production.mirror import across_brokers as ab
from tests.helpers.math_of_trading import make

TEMPLATE = Path("services/production/api/templates/all_brokers.html")
PAGE = "/mirror/all-brokers"
# What the page printed before this ticket, word for word (all_brokers.html on main).
BEFORE = {
    1: "1 position held past the day is not counted here.",
    3: "3 positions held past the day are not counted here.",
}


def _records(held: int) -> list[ab.BrokerRecord]:
    """Two made-up brokers: same-day trades in each, and ``held`` positions held overnight in
    the second."""
    first = make([100, -40], symbol="WIDGET", start_id=0)
    second = make([25], symbol="GADGET", start_id=10) + make(
        [30] * held, symbol="GIZMO", start_id=20, days_held=1
    )
    return [
        ab.BrokerRecord(key="dhan", name="Dhan", trips=tuple(first)),
        ab.BrokerRecord(key="zerodha", name="Zerodha", trips=tuple(second)),
    ]


def _held_line(page: str) -> str:
    found = re.search(r"</dl>\s*<p class=\"gross-line\">(.*?)</p>", page, flags=re.S)
    assert found, "the page prints a held line under Your result, all your brokers"
    return re.sub(r"\s+", " ", html_lib.unescape(re.sub(r"<[^>]+>", "", found.group(1)))).strip()


@pytest.mark.parametrize("held", sorted(BEFORE))
def test_the_held_line_reads_as_before(client, monkeypatch, held):
    monkeypatch.setattr(all_brokers, "records_for", lambda sess, trader: _records(held))
    monkeypatch.setattr(all_brokers, "unit_for", lambda sess, trader: units.TRADE)
    page = client.get(PAGE)
    assert page.status_code == 200
    assert _held_line(page.text) == BEFORE[held]


def test_the_template_calls_held_not_counted_for_its_held_line():
    source = TEMPLATE.read_text(encoding="utf-8")
    assert "{{ Figure(review.held, unit_noun())|count }} {{ held_not_counted(review.held) }}" in (
        source
    )
    assert "not counted here" not in source.lower()
