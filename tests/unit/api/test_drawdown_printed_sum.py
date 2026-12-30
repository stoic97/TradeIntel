"""TICKET-1458: the drawdown's trades add up, to the rupee, to the fall the money page prints.

"Where the money came from" rounded the exact peak and the exact bottom once and printed the
difference; the list it opens prints each trade's one figure (``scope_map.trade_nets``). Over
trades with paise the two landed a few rupees apart. The printed-sum rule: a figure that opens a
list of trades is that list's total.

Every trade is made up and worked by hand. A trade prints as the step between its day's running
result before and after it, each rounded once, half away from zero:

    a 02 Mar +1,000.40   the day runs 1,000.40, prints 1,000    prints +1,000   (the peak)
    b 02 Mar   -100.60   the day runs   899.80, prints   900    prints   -100
    c 03 Mar   -200.60                                          prints   -201
    d 04 Mar   -300.60                                          prints   -301   (the bottom)
    e 05 Mar    +50.00                                          prints    +50

    The fall is b, c and d: 100 + 201 + 301 = 602, from 02 Mar to 04 Mar.
    Rounded once, as the page did: peak 1,000.40 less bottom 398.60 printed 1,000 - 399 = 601.
"""

from __future__ import annotations

import re
from decimal import Decimal
from html import unescape

import pytest

from services.production.api import scope_map as SM
from tests.helpers.drawn_record import drawn_from, trip

RECORD = [
    trip("a", "2026-03-02T10:00", "2026-03-02T10:30", "1000.40"),
    trip("b", "2026-03-02T11:00", "2026-03-02T11:30", "-100.60"),
    trip("c", "2026-03-03T10:00", "2026-03-03T10:30", "-200.60"),
    trip("d", "2026-03-04T10:00", "2026-03-04T10:30", "-300.60"),
    trip("e", "2026-03-05T10:00", "2026-03-05T10:30", "50"),
]
# The first trade loses, so the fall starts at the start of his file: -100.60 prints -101 and
# -200.60 prints -201, half away from zero: 101 + 201 = 302 as printed. Rounded once: 301.20
# printed 301.
FROM_START = [
    trip("f", "2026-03-02T10:00", "2026-03-02T10:30", "-100.60"),
    trip("g", "2026-03-03T10:00", "2026-03-03T10:30", "-200.60"),
    trip("h", "2026-03-04T10:00", "2026-03-04T10:30", "50"),
]
MONEY_PAGE = "/mirror/fact/money"
LIST = "/mirror/fact/risk/trades?fall=deepest"


def plain(markup: str) -> str:
    return re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", "", markup))).strip()


def rupees(words: str) -> Decimal:
    """The one rupee amount in these words, with its sign."""
    found = re.findall(r"([−-]?)₹([\d,]+)", words)
    assert len(found) == 1, words
    sign, digits = found[0]
    return Decimal(digits.replace(",", "")) * (-1 if sign else 1)


def fall_line(html: str) -> Decimal:
    """The fall in the money page's line for it, which its list repeats under the heading."""
    return rupees(re.search(r"₹[\d,]+(?=, from )", plain(html)).group(0))


def fall_column(html: str) -> Decimal:
    """The Fall column of "Your max drawdown, as numbers" on the money page."""
    table = html.split("Your max drawdown, as numbers")[-1].split("</table>")[0]
    return rupees(plain(table.replace("</td>", " ")))  # the next cell is a count of days


def result_column(html: str) -> list[Decimal]:
    cells = re.findall(r'<span class="trade__net[^"]*">(.*?)</span>', html, re.S)
    return [rupees(plain(c)) for c in cells]


def pages(client, monkeypatch, record) -> tuple[str, str]:
    reader = drawn_from(client, monkeypatch, record)
    money, listed = reader.get(MONEY_PAGE), reader.get(LIST)
    assert money.status_code == listed.status_code == 200
    return money.text, listed.text


# ---------- gate 1: the Result column adds up to the fall ----------


@pytest.mark.parametrize(
    ("record", "results", "fall"),
    [(RECORD, [-301, -201, -100], 602), (FROM_START, [-201, -101], 302)],
    ids=["from-a-peak", "from-the-start"],
)
def test_the_result_column_adds_up_to_the_fall(client, monkeypatch, record, results, fall):
    money, listed = pages(client, monkeypatch, record)
    assert result_column(listed) == results  # newest first
    assert fall_line(money) == fall == -sum(result_column(listed))
    assert fall_column(money) == -fall
    assert fall_line(listed) == fall


def test_the_fall_keeps_its_days(client, monkeypatch):
    money, listed = pages(client, monkeypatch, RECORD)
    for html in (money, listed):
        assert ", from 02 Mar 2026 to 04 Mar 2026" in plain(html)


# ---------- gate 2: one source ----------


def test_a_change_in_a_trades_printed_figure_moves_the_fall_and_the_list_together(
    client, monkeypatch
):
    """The one source is ``scope_map.trade_nets``: print d seven rupees lower there, and nothing
    else, and both pages move by seven."""
    real = SM.trade_nets

    def lower(trips):
        out = real(trips)
        return {i: net - 7 if i == "d" else net for i, net in out.items()}

    monkeypatch.setattr(SM, "trade_nets", lower)
    money, listed = pages(client, monkeypatch, RECORD)
    assert -sum(result_column(listed)) == 609  # 602 + 7
    assert fall_line(money) == fall_line(listed) == 609


# ---------- the same fall on the other pages that print it ----------


def test_home_prints_the_same_fall(client, monkeypatch):
    home = plain(drawn_from(client, monkeypatch, RECORD).get("/").text)
    tile = re.search(r"Biggest drop\D*?([−-]₹[\d,]+)", home)
    assert tile and rupees(tile.group(1)) == -602


def test_his_year_prints_the_same_fall(client, monkeypatch):
    year = plain(drawn_from(client, monkeypatch, RECORD).get("/year/2026").text)
    line = re.search(r"Max drawdown \(peak to trough\)\s*([−-]₹[\d,]+)", year)
    assert line and rupees(line.group(1)) == -602
