"""TICKET-1200: a book prints one rupee figure, on All books and filtered to itself, and its
years add up to it.

Found in 1167's train-4 UAT: on /mirror under "Your books", All books printed one option book a
rupee away from the same book filtered to itself (headline, dial and row), and from the sum of its
own by-year line. All books prints each book as its part of the whole record (1140's
``formatting.printed_parts``, a book nudged a rupee so the books add up to the record), while the
filtered report printed the book's own cut, and the by-year line was allocated to that own cut.

The rule now, decided once (``formatting.printed_record``): the record is rounded once; its books
are its parts (1140); a book folded into "Other options" is its part of that row; a book's years
are its parts. Every surface reads those figures: the All books row, the by-year line, and a report
filtered to one book over every year, whose headline, dial and row print the book's figure.

The record is made up, its paise chosen so rounding each figure on its own differs by a rupee.
Worked by hand before any run (cut = toward zero, as every rupee figure is cut):

    NIFTY options      2024  one trade  -10.40
                       2025  one trade  -20.40      book  -30.80, own cut -30
    BANKNIFTY options  2025  one trade   -5.40      book   -5.40, own cut  -5
    Stocks and ETFs    2025  one trade   -2.70      book   -2.70, own cut  -2

    record  -38.90, printed -38. The books' own cuts add to -37: a rupee short. It goes to the
            book whose cut dropped the most (NIFTY 0.80, BANKNIFTY 0.40, stocks 0.70): NIFTY.
    books   NIFTY -31, BANKNIFTY -5, Stocks and ETFs -2      (add to -38)
    groups  option trades -36 (= -31 + -5), stocks, ETFs and futures -2   (add to -38)
    NIFTY's years: own cuts -10 and -20 add to -30, a rupee short of -31; the two dropped 0.40
            each, a tie, so the earlier year takes it: 2024 -11, 2025 -20   (add to -31)
    Filtered to NIFTY options: headline "Your option trades lost ₹31", dial -₹31, row -₹31,
            the same by-year line. Before: -₹30 there, and the years -10 and -20 everywhere.

With books folded (the minimum of 20 trades not lowered), NIFTY and BANKNIFTY are one "Other
options" row: -36.20, printed -36 (its part of -38: cuts -36 and -2 add to -38, nothing moves).
NIFTY filtered is its part of that row: cuts -5 (BANKNIFTY) and -30 (NIFTY) add to -35, a rupee
short of -36, and NIFTY dropped the most (0.80 against 0.40): NIFTY -31, BANKNIFTY -5.
"""

from __future__ import annotations

import re
from datetime import datetime
from decimal import Decimal
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

import pytest

from services.production.api import routes_mirror as RM
from services.production.mirror import metrics as mx
from services.shared.schemas import scope_v1 as s
from tests.helpers.read_again import send, words

IST = ZoneInfo("Asia/Kolkata")
D = Decimal
MONEY = r"[+−-]?₹[\d,]+"


def _trip(tid: str, day: str, net: str, symbol: str, option: bool = True) -> mx.Trip:
    entry = datetime.fromisoformat(f"{day}T09:30").replace(tzinfo=IST)
    leave = datetime.fromisoformat(f"{day}T09:50").replace(tzinfo=IST)
    return mx.Trip(
        trip_id=tid,
        symbol=symbol,
        trading_day=day,
        entry_ts=entry,
        exit_ts=leave,
        holding_seconds=1200,
        net=D(net),
        lots=1,
        risk_unit_source=s.RiskUnitSourceV1.PREMIUM_PAID,
        is_option=option,
        lines=(mx.TradeLine(symbol, "OPT" if option else "EQ", "Buy", 1, None, None, D(net)),),
    )


RECORD = [
    _trip("n24", "2024-03-04", "-10.40", "NIFTY"),
    _trip("n25", "2025-03-04", "-20.40", "NIFTY"),
    _trip("b25", "2025-03-05", "-5.40", "BANKNIFTY"),
    _trip("w25", "2025-03-06", "-2.70", "WIDGETETF", option=False),
]


@pytest.fixture()
def report(client, monkeypatch):
    """The made-up record behind a real upload's import: the report reads RECORD."""
    send(client)
    real = RM.loader.load_for
    monkeypatch.setattr(
        RM.loader, "load_for", lambda sess, trader, *a: (RECORD, real(sess, trader, *a)[1])
    )
    return client


def rupee(said: str) -> Decimal:
    return D(said.replace("−", "-").replace("₹", "").replace(",", "").replace("+", ""))


def choose(client, book: str = "", period: str = "all") -> None:
    client.get(
        "/mirror/filter?" + urlencode({"period": period, "book": book, "next": "/mirror"}),
        follow_redirects=False,
    )


def read(client) -> dict:
    """Scope home as the trader reads it: the headline, the dial's centre, and each book's row
    with its by-year line."""
    html = client.get("/mirror").text
    said = words(html)
    centre = re.search(r'<text class="scope__centre-figure"[^>]*><tspan[^>]*>(.*?)</tspan>', html)
    assert centre, "the dial has its centre figure"
    section = said.split("Your books", 1)[1].split("Four chapters", 1)[0]
    rows = {}
    for m in re.finditer(
        r"((?:[A-Z]+ options)|Other options|Stocks and ETFs) ("
        + MONEY
        + r") \d+ trades?\.(.*?)(?=(?:[A-Z]+ options|Other options|Stocks and ETFs) "
        + MONEY
        + r" \d+ trades?\.|$)",
        section,
    ):
        years = (
            {
                y: rupee(f)
                for y, f in re.findall(
                    r"(20\d\d) (" + MONEY + ")", m.group(3).split("By year:", 1)[-1]
                )
            }
            if "By year:" in m.group(3)
            else {}
        )
        rows[m.group(1)] = {"figure": rupee(m.group(2)), "years": years}
    headline = re.search(
        r"Your option trades (?:lost|made) ₹([\d,]+) \.(?: Your stock, ETF and futures trades (?:lost|made) ₹([\d,]+) \.)?",
        said,
    )
    assert headline, said[:800]
    return {
        "centre": rupee(text_of(centre.group(1))),
        "rows": rows,
        "options": headline.group(1),
        "others": headline.group(2),
        "said": said,
    }


def text_of(fragment: str) -> str:
    return re.sub(r"<[^>]+>", "", fragment)


def test_all_books_groups_add_up_from_their_books_as_printed(report, monkeypatch):
    monkeypatch.setattr(mx, "NAMED_BOOK_MINIMUM", 1)
    page = read(report)
    rows = page["rows"]
    assert {k: v["figure"] for k, v in rows.items()} == {
        "NIFTY options": D(-31),
        "BANKNIFTY options": D(-5),
        "Stocks and ETFs": D(-2),
    }, rows
    # the option trades line is its books as printed; the two lines are the dial's record
    assert (
        -rupee("₹" + page["options"])
        == rows["NIFTY options"]["figure"] + rows["BANKNIFTY options"]["figure"]
    )
    assert -rupee("₹" + page["others"]) == rows["Stocks and ETFs"]["figure"]
    assert page["centre"] == D(-38) == sum(v["figure"] for v in rows.values())


def test_a_books_years_add_up_to_the_book_as_printed(report, monkeypatch):
    monkeypatch.setattr(mx, "NAMED_BOOK_MINIMUM", 1)
    nifty = read(report)["rows"]["NIFTY options"]
    assert nifty["years"] == {"2024": D(-11), "2025": D(-20)}, nifty
    assert sum(nifty["years"].values()) == nifty["figure"] == D(-31)


def test_a_book_prints_the_same_figure_on_all_books_and_filtered_to_itself(report, monkeypatch):
    monkeypatch.setattr(mx, "NAMED_BOOK_MINIMUM", 1)
    everything = read(report)["rows"]["NIFTY options"]
    choose(report, "NIFTY options")
    page = read(report)
    assert "Showing NIFTY options only." in page["said"]
    alone = page["rows"]["NIFTY options"]
    assert list(page["rows"]) == ["NIFTY options"], page["rows"]
    assert alone == everything, (alone, everything)  # the row, and its by-year line
    assert -rupee("₹" + page["options"]) == alone["figure"] == D(-31)  # the headline
    assert page["centre"] == alone["figure"]  # the dial
    assert sum(alone["years"].values()) == alone["figure"]


def test_a_folded_book_filtered_to_itself_is_its_part_of_other_options(report):
    rows = read(report)["rows"]
    assert {k: v["figure"] for k, v in rows.items()} == {
        "Other options": D(-36),
        "Stocks and ETFs": D(-2),
    }, rows
    choose(report, "NIFTY options")
    page = read(report)
    nifty = page["rows"]["NIFTY options"]
    assert nifty["figure"] == page["centre"] == -rupee("₹" + page["options"]) == D(-31), page[
        "rows"
    ]
    assert nifty["years"] == {"2024": D(-11), "2025": D(-20)}, nifty
    choose(report, "BANKNIFTY options")
    page = read(report)
    assert page["rows"]["BANKNIFTY options"]["figure"] == page["centre"] == D(-5), page["rows"]
    # the folded books add up to the row they are folded into on All books
    assert D(-31) + D(-5) == rows["Other options"]["figure"]


def test_a_year_alone_still_prints_that_years_own_result(report, monkeypatch):
    """Only a book over every year reads the whole record's figure: a year is its own record."""
    monkeypatch.setattr(mx, "NAMED_BOOK_MINIMUM", 1)
    choose(report, period="2025")
    page = read(report)
    # 2025: -20.40 - 5.40 - 2.70 = -28.50, printed -28. Its books' own cuts -20, -5, -2 add to
    # -27, a rupee short; stocks dropped the most (0.70 against 0.40 and 0.40): stocks -3.
    assert page["centre"] == D(-28)
    assert {k: v["figure"] for k, v in page["rows"].items()} == {
        "NIFTY options": D(-20),
        "BANKNIFTY options": D(-5),
        "Stocks and ETFs": D(-3),
    }, page["rows"]
