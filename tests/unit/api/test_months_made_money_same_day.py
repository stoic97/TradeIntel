"""TICKET-1262: "made money in N of M months" is one figure, on same-day trades, on every page.

Home's Your process card and /process counted held positions in it; Your numbers did not. The
ruling of 23 Nov 2026 (TICKET-1026): trading figures are the same-day trades. Every trade here is
made up and every figure is worked by hand in the comments.
"""

from __future__ import annotations

import re
from datetime import datetime
from decimal import Decimal
from html import unescape
from zoneinfo import ZoneInfo

import pytest

from services.production.api import process as P
from services.production.api import routes_mirror as RM
from services.production.api import routes_numbers as RN
from services.production.api import routes_process as RP
from services.production.api import scope_facts as SF
from services.production.mirror import loader
from services.production.mirror import metrics as mx
from services.shared.schemas import scope_v1 as s
from tests.helpers.upload import DUPES, upload

IST = ZoneInfo("Asia/Kolkata")
D = Decimal


def trip(tid: str, opened: str, closed: str, net: str, option: bool = True) -> mx.Trip:
    entry = datetime.fromisoformat(opened).replace(tzinfo=IST)
    leave = datetime.fromisoformat(closed).replace(tzinfo=IST)
    symbol, segment = ("NIFTY", "OPT") if option else ("WIDGETCO", "EQ")
    return mx.Trip(
        trip_id=tid,
        symbol=symbol,
        trading_day=entry.date().isoformat(),
        entry_ts=entry,
        exit_ts=leave,
        holding_seconds=int((leave - entry).total_seconds()),
        net=D(net),
        lots=1,
        risk_unit_source=s.RiskUnitSourceV1.PREMIUM_PAID,
        is_option=option,
        lines=(mx.TradeLine(symbol, segment, "Buy", 1, None, None, D(net)),),
    )


# Worked by hand.
#   Same-day trades:  January  j1 +200          -> +200, made money
#                     February f1 -300          -> -300, did not
#                     March    m1 +100, m2 -40  -> +60,  made money
#   Held past the day: e1, a fund bought in May 2025 and sold 16 Feb, +5,000, closes in the
#                      month the same-day trades lost.
#                      h1, opened 30 Mar and closed 2 Apr, +500: April has no same-day trade.
#   The one figure: 2 of 3 months, and N opens j1, m1, m2 (3 trades).
#   With held positions mixed in it would read Jan +200, Feb +4,700, Mar +60, Apr +500: 4 of 4.
RECORD = [
    trip("j1", "2026-01-12T09:40", "2026-01-12T10:00", "200"),
    trip("f1", "2026-02-10T09:40", "2026-02-10T10:00", "-300"),
    trip("e1", "2025-05-05T10:00", "2026-02-16T14:00", "5000", option=False),
    trip("m1", "2026-03-10T09:40", "2026-03-10T10:00", "100"),
    trip("m2", "2026-03-11T09:40", "2026-03-11T10:00", "-40"),
    trip("h1", "2026-03-30T14:00", "2026-04-02T10:00", "500"),
]
# Nothing closed the day it opened: no month of same-day trading to count.
ALL_HELD = [RECORD[2], RECORD[5]]

SENTENCE = re.compile(r"Made money in (\d+) of (\d+) months?\.")
TILE = re.compile(r'<div class="numbers__tile">(.*?)</div>', re.DOTALL)
SHOWN = re.compile(r'class="evidence__caption"><span class="num">(\d+)</span> of ')


def text(html: str) -> str:
    return re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", " ", html)))


def drawn_from(client, monkeypatch, record):
    """Every page reads ``record`` in place of the signed-in trader's own trades."""
    assert (
        upload(client, DUPES / "clean.csv").status_code < 400
    )  # an import for the pages to stand on
    real = RM.load_record
    real_load_for = loader.load_for

    def load_record(request):
        early, got = real(request)
        if early is not None:
            return early, got
        _trips, imp, _context = got
        return None, (record, imp, SF.record_context(record))

    def load_for(sess, trader, **kw):  # Home reads the record straight from the loader
        _trips, imp = real_load_for(sess, trader, **kw)
        return record, imp

    for module in (RM, RN, RP):
        monkeypatch.setattr(module, "load_record", load_record)
    monkeypatch.setattr(loader, "load_for", load_for)
    return client


@pytest.fixture()
def made(client, monkeypatch):
    return drawn_from(client, monkeypatch, RECORD)


def sentence(client, path: str) -> tuple[str, str]:
    """N and M as the page's process line says them."""
    page = client.get(path)
    assert page.status_code == 200
    found = SENTENCE.search(text(page.text))
    assert found, f"{path} has no months sentence"
    return found.group(1), found.group(2)


def months_tile(client) -> str:
    html = client.get("/numbers").text
    found = [t for t in TILE.findall(html) if "Months that made money" in t]
    assert len(found) == 1
    return found[0]


def tile_figures(client) -> tuple[str, str]:
    found = re.search(r"(\d+) of (\d+)", text(months_tile(client)))
    assert found
    return found.group(1), found.group(2)


def linked_from_the_sentence(client, path: str) -> list[str]:
    html = client.get(path).text
    return [unescape(h) for h in re.findall(r'href="([^"]*line=months[^"]*)"', html)]


# TICKET-1364: the old Your process preview (and its months sentence) left Home; Home's
# Consistency row is read in test_home_process_focus_found. /process keeps the sentence.
@pytest.mark.parametrize("path", ["/process"])
def test_the_process_line_counts_same_day_months(made, path):
    assert sentence(made, path) == ("2", "3")


def test_your_numbers_reads_the_same_two_figures(made):
    assert tile_figures(made) == ("2", "3")


@pytest.mark.parametrize("path", ["/", "/process", "/numbers"])
def test_n_opens_the_same_day_trades_of_the_months_that_made_money(made, path):
    links = linked_from_the_sentence(made, path)
    assert links == ["/mirror/fact/risk/trades?line=months"]
    page = made.get(links[0])
    assert page.status_code == 200
    assert SHOWN.search(page.text).group(1) == "3"


def test_the_list_holds_no_held_position():
    assert P.members(RECORD, "months") == frozenset({"j1", "m1", "m2"})


def test_one_function_decides_the_figure():
    assert hasattr(mx, "months_made_money"), "no months_made_money in mirror/metrics.py"
    months = mx.months_made_money(RECORD)
    assert (months.made, months.of) == (2, 3)
    assert months.trip_ids == frozenset({"j1", "m1", "m2"})


@pytest.mark.parametrize("path", ["/process", "/numbers"])  # the sentence left Home (above)
def test_a_record_with_no_same_day_trade_counts_no_month(client, monkeypatch, path):
    drawn = drawn_from(client, monkeypatch, ALL_HELD)
    read = tile_figures(drawn) if path == "/numbers" else sentence(drawn, path)
    assert read == ("0", "0")
    assert linked_from_the_sentence(drawn, path) == []
