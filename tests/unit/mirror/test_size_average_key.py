"""TICKET-1213: on "Your size after a loss", the line beside the counts is a key, not a figure.

Found in train-4 UAT: "| the average, from 30 trades" sat next to "After a loss 27" and "After a
win 3", and read as if 30 were a third count. The 30 is the fewest trades a group needs before
its average is drawn (r2_shuffle.MIN_GROUP). The legend now has a key of its own for the tick
(a tick swatch, "Average lots, drawn once a group has 30 trades") and, when a row is hatched,
one for the hatching. The minimum on the page is read from the constant, not typed.

Population check, worked on the made-up records below: a group's count in the legend, in the
counted line and in the table is the same list of trades the chart draws a dot for, and the
average is over that list. Each day of the made-up records has two options trades: a first
trade (not in any group) and a second that follows it.
  loss day: -100 at 1 lot, then -100 at 2 lots   -> the second is after a loss, 2 lots
  win day:  +100 at 1 lot, then +100 at 3 lots   -> the second is after a win,  3 lots
So with 32 loss days and 31 win days: after a loss 32 trades, average 2; after a win 31 trades,
average 3. With 5 win days: after a win 5 trades, too few to average.
"""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from decimal import Decimal
from html.parser import HTMLParser
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

from services.production.api.app import create_app
from services.production.mirror import metrics as mx
from services.shared.conditions import r2_shuffle
from services.shared.schemas import scope_v1 as s
from tests.helpers import worlds
from tests.helpers.scope_facts import fact_page

IST = ZoneInfo("Asia/Kolkata")
OLD_LINE = "the average, from 30 trades"


def _trip(tid: str, day: str, opened: str, closed: str, net: str, lots: int) -> mx.Trip:
    entry = datetime.fromisoformat(f"{day}T{opened}:00").replace(tzinfo=IST)
    leave = datetime.fromisoformat(f"{day}T{closed}:00").replace(tzinfo=IST)
    return mx.Trip(
        trip_id=tid, symbol="WIDGET", trading_day=day, entry_ts=entry, exit_ts=leave,
        holding_seconds=int((leave - entry).total_seconds()), net=Decimal(net), lots=lots,
        risk_unit_source=s.RiskUnitSourceV1.PREMIUM_PAID, is_option=True,
        lines=(mx.TradeLine("WIDGET", "OPT", "Buy", lots, None, None, Decimal(net)),),
    )


def record(loss_days: int, win_days: int) -> list[mx.Trip]:
    trips, day = [], date(2026, 1, 1)
    for kind, days, net, second_lots in (("l", loss_days, "-100", 2), ("w", win_days, "100", 3)):
        for i in range(days):
            day += timedelta(days=1)
            d = day.isoformat()
            trips.append(_trip(f"{kind}{i}a", d, "09:15", "09:20", net, 1))
            trips.append(_trip(f"{kind}{i}b", d, "09:30", "09:40", net, second_lots))
    return trips


class Legend(HTMLParser):
    """The legend's items: for each direct child span, its swatch classes, its text, its links."""

    def __init__(self) -> None:
        super().__init__()
        self.items: list[dict] = []
        self._depth = 0  # 0 outside the legend; 1 in it; 2+ inside an item
        self._div = 0

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "div" and "legend" in (a.get("class") or "").split() and not self._depth:
            self._depth = 1
            return
        if not self._depth:
            return
        if tag == "span":
            if self._depth == 1:
                self.items.append({"swatch": [], "text": "", "links": 0})
            self._depth += 1
            cls = (a.get("class") or "").split()
            if "legend__swatch" in cls:
                self.items[-1]["swatch"] = cls
        elif tag == "a":
            self.items[-1]["links"] += 1

    def handle_endtag(self, tag):
        if not self._depth:
            return
        if tag == "span":
            self._depth -= 1
        elif tag == "div" and self._depth == 1:
            self._depth = 0

    def handle_data(self, data):
        if self._depth >= 2 and self.items:
            self.items[-1]["text"] += data


def legend_of(html: str) -> list[dict]:
    p = Legend()
    p.feed(html)
    for item in p.items:
        item["text"] = re.sub(r"\s+", " ", item["text"]).strip()
    return p.items


def plain(html: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", html))


def n(text: str) -> int:
    return int(text.replace(",", ""))


def counted_line(html: str) -> tuple[int, int]:
    """The two trade counts in the counted line under the title."""
    text = plain(html)
    loss = re.search(r"After a loss (?:you traded [\d.]+ lots on average \(([\d,]+) trades\)"
                     r"|you took ([\d,]+) trades?, too few to average)", text)
    win = re.search(r"; after a win, (?:[\d.]+ \(([\d,]+) trades\)|([\d,]+), too few to average)", text)
    assert loss and win, "the counted line states both groups"
    return n(loss.group(1) or loss.group(2)), n(win.group(1) or win.group(2))


def table_trades(html: str) -> list[int]:
    """The table's Trades column: the first number in each of its two rows."""
    table = re.search(r'<table class="table ch-table">.*?</table>', html, re.DOTALL).group(0)
    rows = [r for r in re.findall(r"<tr>.*?</tr>", table, re.DOTALL) if "<td" in r]
    return [n(re.search(r'<td class="table__num num">([\d,]+)</td>', r).group(1)) for r in rows]


def ticks(html: str) -> int:
    """How many average ticks the chart draws: the stroke part's moves."""
    got = re.search(r'class="chart__stroke"[^>]*\sd="([^"]*)"|\sd="([^"]*)"[^>]*class="chart__stroke"', html)
    return 0 if not got else (got.group(1) or got.group(2)).count("M")


def key_text() -> str:
    return f"Average lots, drawn once a group has {r2_shuffle.MIN_GROUP} trades"


def hatch_text() -> str:
    return f"Under {r2_shuffle.MIN_GROUP} trades: no average"


def group_items(items: list[dict]) -> list[dict]:
    return [i for i in items if i["text"].startswith(("After a loss", "After a win"))]


def key_items(items: list[dict]) -> list[dict]:
    return [i for i in items if i["text"] == key_text()]


# ---------- both groups at or over the minimum ----------

def test_the_old_line_is_gone_and_the_key_is_its_own_legend_item():
    html = fact_page("size", record(32, 31))
    assert OLD_LINE not in html
    items = legend_of(html)
    assert "|" not in " ".join(i["text"] for i in items), "no bar standing for the tick in the words"
    keys = key_items(items)
    assert len(keys) == 1, f"one key for the tick, in its own legend item; legend is {items}"
    assert "legend__swatch--tick" in keys[0]["swatch"], "the key shows the tick"
    assert keys[0]["links"] == 0
    assert len(group_items(items)) == 2 and len(items) == 3, "two group items, then the key"


def test_the_key_carries_no_figure_but_the_minimum_and_it_is_the_codes():
    items = legend_of(fact_page("size", record(32, 31)))
    keys = key_items(items)
    assert len(keys) == 1, f"one key for the tick; legend is {items}"
    text = keys[0]["text"]
    assert re.findall(r"\d[\d,]*", text) == [str(r2_shuffle.MIN_GROUP)]


def test_the_minimum_shown_follows_the_constant(monkeypatch):
    monkeypatch.setattr(r2_shuffle, "MIN_GROUP", 31)
    items = legend_of(fact_page("size", record(32, 31)))
    assert [i["text"] for i in key_items(items)] == ["Average lots, drawn once a group has 31 trades"]
    monkeypatch.setattr(r2_shuffle, "MIN_GROUP", 32)
    html = fact_page("size", record(32, 31))
    assert "too few to average" in plain(html), "31 is under a minimum of 32"
    assert [i["text"] for i in key_items(legend_of(html))] == ["Average lots, drawn once a group has 32 trades"]


def test_the_legend_counts_are_the_counted_lines_and_the_tables_and_the_hand_count():
    html = fact_page("size", record(32, 31))
    legend = [n(re.search(r"([\d,]+)$", i["text"]).group(1)) for i in group_items(legend_of(html))]
    assert legend == [32, 31]
    assert counted_line(html) == (32, 31)
    assert table_trades(html) == [32, 31]
    assert re.search(r"you traded 2(?:\.0)? lots on average \(32 trades\); after a win, 3(?:\.0)? \(31 trades\)", plain(html))
    assert ticks(html) == 2


def test_with_both_groups_at_the_minimum_there_is_no_hatching_key():
    items = legend_of(fact_page("size", record(32, 31)))
    assert not [i for i in items if i["text"] == hatch_text()]


# ---------- a group under the minimum ----------

def test_a_group_under_the_minimum_has_no_tick_says_too_few_and_the_hatching_has_a_key():
    html = fact_page("size", record(32, 5))
    items = legend_of(html)
    assert OLD_LINE not in html
    assert len(key_items(items)) == 1
    assert [i["text"] for i in items if i["text"] == hatch_text()] == [hatch_text()]
    hatch = next(i for i in items if i["text"] == hatch_text())
    assert "legend__swatch--hatch" in hatch["swatch"]
    assert [n(re.search(r"([\d,]+)$", i["text"]).group(1)) for i in group_items(items)] == [32, 5]
    assert counted_line(html) == (32, 5)
    assert table_trades(html) == [32, 5]
    assert ticks(html) == 1, "only the group with 30 or more has its average drawn"
    assert "too few to average" in plain(html)


@pytest.fixture()
def contract_client(engine):
    """The Mirror's contract record, signed in, as tests/unit/mirror/conftest.py gives it."""
    copied = worlds.client_from(worlds.mirror_contract(), engine)
    if copied is not None:
        return copied
    worlds.insert_contract_history(engine)
    return worlds.log_in_contract_trader(TestClient(create_app()))


def test_on_the_contract_record_both_groups_are_under_the_minimum(contract_client):
    """Over the real route, signed in: 27 trades after a loss and 3 after a win."""
    html = contract_client.get("/mirror/fact/size").text
    assert OLD_LINE not in html
    items = legend_of(html)
    assert len(key_items(items)) == 1
    assert [i["text"] for i in items if i["text"] == hatch_text()] == [hatch_text()]
    assert ticks(html) == 0
    assert plain(html).count("too few to average") >= 3  # the counted line, twice, and the table
    assert [n(re.search(r"([\d,]+)$", i["text"]).group(1)) for i in group_items(items)] == \
           list(counted_line(html))


@pytest.mark.parametrize("loss_days,win_days", [(32, 31), (32, 5), (3, 3)])
def test_a_group_item_is_its_label_and_its_count_and_nothing_about_an_average(loss_days, win_days):
    for item in group_items(legend_of(fact_page("size", record(loss_days, win_days)))):
        assert re.fullmatch(r"After a (?:loss|win) [\d,]+", item["text"]), item["text"]
