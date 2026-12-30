"""TICKET-1216: a year, with or without a book, prints one rupee figure, the one decided in
``formatting.printed_record``, on its own filtered page and on the by-year line it came from.

Follow-up to 1200 (a book prints one figure everywhere). A filter on one year was still rounded
as a record of its own, so its headline, dial and row could read a rupee off the same year on the
book's by-year line on All books.

The record is made up (paise chosen so rounding each year on its own is a rupee off), the same
four trades as 1200's. Worked by hand before any run (each figure rounded once, to the nearer
rupee, half away from zero):

    NIFTY options      2024  -10.25   2025  -20.20     book -30.45
    BANKNIFTY options  2025   -5.40                    book  -5.40
    Stocks and ETFs    2025   -2.40                    book  -2.40

    1200: record -38.25 prints -38; books NIFTY -31, BANKNIFTY -5, stocks -2 (their own
    roundings -30, -5 and -2 are a rupee short; NIFTY's rounding moved it furthest, 0.45).
    NIFTY's years are parts of -31: own roundings -10 and -20 are a rupee short, and 2024's moved
    further (0.25 against 0.20): 2024 -11, 2025 -20.  BANKNIFTY 2025 -5.  Stocks 2025 -2.
    A year with a book is that book's part: 2024 + NIFTY -11 (its own rounding was -10, a rupee
    off), 2025 + NIFTY -20, 2025 + BANKNIFTY -5.
    A year with no book is the sum of its books' years: 2024 -11; 2025 -20 - 5 - 2 = -27 (its own
    rounding was -28: -20.20 - 5.40 - 2.40 = -28.00). The years add up to the record:
    -11 - 27 = -38.
    On the 2025 page the rows are NIFTY -20, BANKNIFTY -5, Stocks and ETFs -2 (add to -27),
    the option trades line -25, the stock, ETF and futures line -2.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest

from services.production.api import routes_mirror as RM
from services.production.mirror import metrics as mx
from services.shared.schemas import scope_v1 as s
from tests.helpers.read_again import send
from tests.helpers.scope_home_read import choose, read_home, years_of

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
    _trip("n24", "2024-03-04", "-10.25", "NIFTY"),
    _trip("n25", "2025-03-04", "-20.20", "NIFTY"),
    _trip("b25", "2025-03-05", "-5.40", "BANKNIFTY"),
    _trip("w25", "2025-03-06", "-2.40", "WIDGETETF", option=False),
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


def read(client) -> dict:
    # Changed by hand for Scope's first page as one story (26 Dec 2026): the headline is the
    # result in one line and Your books is the chart, so the figures are read from there
    # (tests/helpers/scope_home_read.py); a book's years are its row with the year chosen.
    return read_home(client)


@pytest.fixture(autouse=True)
def _named_books(monkeypatch):
    monkeypatch.setattr(mx, "NAMED_BOOK_MINIMUM", 1)


def test_a_year_with_a_book_prints_the_figure_on_that_books_by_year_line(report):
    line = years_of(report, "NIFTY options", ("2024", "2025"))
    assert line == {"2024": D(-11), "2025": D(-20)}, line
    for year in ("2024", "2025"):
        choose(report, "NIFTY options", year)
        page = read(report)
        assert f"Showing {year} only, in NIFTY options." in page["said"]
        assert page["centre"] == line[year], (year, page["centre"], line)  # the dial
        assert page["headline"] == line[year]  # the headline
        assert page["rows"]["NIFTY options"] == line[year]  # the row
    choose(report, "BANKNIFTY options", "2025")
    assert read(report)["centre"] == D(-5)


def test_a_year_with_no_book_prints_its_books_years_added_up(report):
    choose(report, period="2025")
    page = read(report)
    assert page["centre"] == D(-27), page["rows"]  # -20 - 5 - 2, not its own rounding -28
    # Changed by hand (one story): the headline is the year's result, no longer its two groups.
    assert page["headline"] == D(-27)
    choose(report, period="2024")
    assert read(report)["centre"] == D(-11)


def test_on_a_year_page_the_books_add_up_to_the_headline_as_printed(report):
    choose(report, period="2025")
    page = read(report)
    figures = page["rows"]
    assert figures == {
        "NIFTY options": D(-20),
        "BANKNIFTY options": D(-5),
        "Stocks and ETFs": D(-2),
    }, figures
    assert sum(figures.values()) == page["centre"] == page["headline"]
    # each row is the year of that book, read with the book and the year chosen
    assert years_of(report, "NIFTY options", ("2025",))["2025"] == figures["NIFTY options"]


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
    figures = page["rows"]
    assert figures == {"Other options": D(-25), "Stocks and ETFs": D(-2)}, figures


def test_a_book_over_every_year_is_unchanged(report):
    """1200 still holds: the book filtered to itself over All is its figure on All books."""
    everything = read(report)["rows"]["NIFTY options"]
    choose(report, "NIFTY options")
    page = read(report)
    assert page["rows"]["NIFTY options"] == everything
    assert page["centre"] == everything == D(-31)
