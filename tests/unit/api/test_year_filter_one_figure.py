"""TICKET-1216: a year, with or without a book, prints one rupee figure, the one decided in
``formatting.printed_record``, on its own filtered page and on the by-year line it came from.

Follow-up to 1200 (a book prints one figure everywhere). A filter on one year was still rounded
as a record of its own, so its headline, dial and row could read a rupee off the same year on the
book's by-year line on All books.

The record is made up (paise chosen so rounding each year on its own is a rupee off), the same
four trades as 1200's. Worked by hand before any run (cut = toward zero):

    NIFTY options      2024  -10.40   2025  -20.40     book -30.80
    BANKNIFTY options  2025   -5.40                    book  -5.40
    Stocks and ETFs    2025   -2.70                    book  -2.70

    1200 (unchanged): record -38.90 prints -38; books NIFTY -31, BANKNIFTY -5, stocks -2.
    NIFTY's years are parts of -31: own cuts -10 and -20 are a rupee short, the tie goes to the
    earlier year: 2024 -11, 2025 -20.  BANKNIFTY 2025 -5.  Stocks 2025 -2.
    A year with a book is that book's part: 2024 + NIFTY -11 (its own cut was -10, a rupee off),
    2025 + NIFTY -20, 2025 + BANKNIFTY -5.
    A year with no book is the sum of its books' years: 2024 -11; 2025 -20 - 5 - 2 = -27 (its own
    cut was -28: -20.40 - 5.40 - 2.70 = -28.50). The years add up to the record: -11 - 27 = -38.
    On the 2025 page the rows are NIFTY -20, BANKNIFTY -5, Stocks and ETFs -2 (add to -27),
    the option trades line -25, the stock, ETF and futures line -2.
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


@pytest.fixture(autouse=True)
def _named_books(monkeypatch):
    monkeypatch.setattr(mx, "NAMED_BOOK_MINIMUM", 1)


def test_a_year_with_a_book_prints_the_figure_on_that_books_by_year_line(report):
    line = read(report)["rows"]["NIFTY options"]["years"]
    assert line == {"2024": D(-11), "2025": D(-20)}, line
    for year in ("2024", "2025"):
        choose(report, "NIFTY options", year)
        page = read(report)
        assert f"Showing {year} only, in NIFTY options." in page["said"]
        assert page["centre"] == line[year], (year, page["centre"], line)  # the dial
        assert -rupee("₹" + page["options"]) == line[year]  # the headline
        assert page["rows"]["NIFTY options"]["figure"] == line[year]  # the row
    choose(report, "BANKNIFTY options", "2025")
    assert read(report)["centre"] == D(-5)


def test_a_year_with_no_book_prints_its_books_years_added_up(report):
    choose(report, period="2025")
    page = read(report)
    assert page["centre"] == D(-27), page["rows"]  # -20 - 5 - 2, not its own cut -28
    assert -rupee("₹" + page["options"]) == D(-25)
    assert -rupee("₹" + page["others"]) == D(-2)
    choose(report, period="2024")
    assert read(report)["centre"] == D(-11)


def test_on_a_year_page_the_books_add_up_to_the_headline_as_printed(report):
    choose(report, period="2025")
    page = read(report)
    figures = {k: v["figure"] for k, v in page["rows"].items()}
    assert figures == {
        "NIFTY options": D(-20),
        "BANKNIFTY options": D(-5),
        "Stocks and ETFs": D(-2),
    }, figures
    assert sum(figures.values()) == page["centre"]
    assert (
        figures["NIFTY options"] + figures["BANKNIFTY options"] == -rupee("₹" + page["options"])
    )
    assert figures["Stocks and ETFs"] == -rupee("₹" + page["others"])
    # each row is the year on its own by-year line on All books
    everything = read(report)  # still filtered; the line is whole history either way
    assert everything["rows"]["NIFTY options"]["years"]["2025"] == figures["NIFTY options"]


def test_the_years_add_up_to_the_record(report):
    choose(report, period="2024")
    first = read(report)["centre"]
    choose(report, period="2025")
    second = read(report)["centre"]
    choose(report)
    assert first + second == read(report)["centre"] == D(-38)


def test_a_folded_year_page_adds_up_too(report, monkeypatch):
    monkeypatch.setattr(mx, "NAMED_BOOK_MINIMUM", 20)  # NIFTY and BANKNIFTY fold into one row
    choose(report, period="2025")
    page = read(report)
    assert page["centre"] == D(-27)
    figures = {k: v["figure"] for k, v in page["rows"].items()}
    assert figures == {"Other options": D(-25), "Stocks and ETFs": D(-2)}, figures


def test_a_book_over_every_year_is_unchanged(report):
    """1200 still holds: the book filtered to itself over All is its figure on All books."""
    everything = read(report)["rows"]["NIFTY options"]
    choose(report, "NIFTY options")
    page = read(report)
    assert page["rows"]["NIFTY options"] == everything
    assert page["centre"] == everything["figure"] == D(-31)
