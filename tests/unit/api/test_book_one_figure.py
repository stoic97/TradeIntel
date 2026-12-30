"""TICKET-1200: a book prints one rupee figure, on All books and filtered to itself, and its
years add up to it.

Found in 1167's train-4 UAT: on /mirror under "Your books", All books printed one option book a
rupee away from the same book filtered to itself (headline, dial and row), and from the sum of its
own by-year line. All books prints each book as its part of the whole record (1140's
``formatting.printed_parts``, a book nudged a rupee so the books add up to the record), while the
filtered report printed the book's own rounding, and the by-year line was allocated to that.

The rule now, decided once (``formatting.printed_record``): the record is rounded once; its books
are its parts (1140); a book folded into "Other options" is its part of that row; a book's years
are its parts. Every surface reads those figures: the All books row, the by-year line, and a report
filtered to one book over every year, whose headline, dial and row print the book's figure.

The record is made up, its paise chosen so rounding each figure on its own differs by a rupee.
Worked by hand before any run (each figure rounded once, to the nearer rupee, half away from
zero, as every rupee figure is):

    NIFTY options      2024  one trade  -10.25
                       2025  one trade  -20.20      book  -30.45, own rounding -30
    BANKNIFTY options  2025  one trade   -5.40      book   -5.40, own rounding  -5
    Stocks and ETFs    2025  one trade   -2.40      book   -2.40, own rounding  -2

    record  -38.25, printed -38. The books' own roundings add to -37: a rupee short. It goes to
            the book whose rounding moved it furthest (NIFTY 0.45, BANKNIFTY 0.40, stocks 0.40):
            NIFTY.
    books   NIFTY -31, BANKNIFTY -5, Stocks and ETFs -2      (add to -38)
    groups  option trades -36 (= -31 + -5), stocks, ETFs and futures -2   (add to -38)
    NIFTY's years: own roundings -10 and -20 add to -30, a rupee short of -31; 2024's moved
            0.25 and 2025's 0.20, so 2024 takes it: 2024 -11, 2025 -20   (add to -31)
    Filtered to NIFTY options: headline "Your option trades lost ₹31", dial -₹31, row -₹31,
            the same by-year line. Before: -₹30 there, and the years -10 and -20 everywhere.

With books folded (the minimum of 20 trades not lowered), NIFTY and BANKNIFTY are one "Other
options" row: -35.85, printed -36 (its part of -38: -36 and -2 add to -38, nothing moves).
NIFTY filtered is its part of that row: roundings -5 (BANKNIFTY) and -30 (NIFTY) add to -35, a
rupee short of -36, and NIFTY's moved furthest (0.45 against 0.40): NIFTY -31, BANKNIFTY -5.
"""

from __future__ import annotations

import re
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


def test_all_books_groups_add_up_from_their_books_as_printed(report, monkeypatch):
    monkeypatch.setattr(mx, "NAMED_BOOK_MINIMUM", 1)
    page = read(report)
    rows = page["rows"]
    assert rows == {
        "NIFTY options": D(-31),
        "BANKNIFTY options": D(-5),
        "Stocks and ETFs": D(-2),
    }, rows
    # Changed by hand (one story, 26 Dec 2026): the headline is the record, no longer split into
    # its two groups; the books still add up to it and to the dial.
    assert page["headline"] == page["centre"] == D(-38) == sum(rows.values())


def test_a_books_years_add_up_to_the_book_as_printed(report, monkeypatch):
    monkeypatch.setattr(mx, "NAMED_BOOK_MINIMUM", 1)
    nifty = read(report)["rows"]["NIFTY options"]
    # Changed by hand (one story): a year is read from the row with the year chosen.
    years = years_of(report, "NIFTY options", ("2024", "2025"))
    assert years == {"2024": D(-11), "2025": D(-20)}, years
    assert sum(years.values()) == nifty == D(-31)


def test_a_book_prints_the_same_figure_on_all_books_and_filtered_to_itself(report, monkeypatch):
    monkeypatch.setattr(mx, "NAMED_BOOK_MINIMUM", 1)
    everything = read(report)["rows"]["NIFTY options"]
    choose(report, "NIFTY options")
    page = read(report)
    assert "Showing NIFTY options only." in page["said"]
    alone = page["rows"]["NIFTY options"]
    assert list(page["rows"]) == ["NIFTY options"], page["rows"]
    assert alone == everything, (alone, everything)  # the row
    assert page["headline"] == alone == D(-31)  # the headline
    assert page["centre"] == alone  # the dial


def test_a_folded_book_filtered_to_itself_is_its_part_of_other_options(report):
    rows = read(report)["rows"]
    assert rows == {"Other options": D(-36), "Stocks and ETFs": D(-2)}, rows
    choose(report, "NIFTY options")
    page = read(report)
    nifty = page["rows"]["NIFTY options"]
    assert nifty == page["centre"] == page["headline"] == D(-31), page["rows"]
    years = years_of(report, "NIFTY options", ("2024", "2025"))  # its row, a year chosen
    assert years == {"2024": D(-11), "2025": D(-20)}, years
    choose(report, "BANKNIFTY options")
    page = read(report)
    assert page["rows"]["BANKNIFTY options"] == page["centre"] == D(-5), page["rows"]
    # the folded books add up to the row they are folded into on All books
    assert D(-31) + D(-5) == rows["Other options"]


def test_a_year_alone_prints_its_books_years_added_up(report, monkeypatch):
    """A year is the sum of its books' printed years (TICKET-1216): 1216 reads it from
    printed_record, so no year is rounded as a record of its own."""
    monkeypatch.setattr(mx, "NAMED_BOOK_MINIMUM", 1)
    choose(report, period="2025")
    page = read(report)
    # 2025: NIFTY -20, BANKNIFTY -5, stocks -2 (their years in printed_record) add to -27.
    assert page["centre"] == D(-27)
    assert page["rows"] == {
        "NIFTY options": D(-20),
        "BANKNIFTY options": D(-5),
        "Stocks and ETFs": D(-2),
    }, page["rows"]


def test_where_the_money_went_prints_the_books_figure_filtered_to_itself(report, monkeypatch):
    """Scope's first page sums to the result it prints (26 Dec 2026): filtered to NIFTY options,
    the result is NIFTY's -31 (its part of the record, its own rounding -30), so Where the money went
    says -31 too, as the headline and the dial do."""
    monkeypatch.setattr(mx, "NAMED_BOOK_MINIMUM", 1)
    choose(report, "NIFTY options")
    html = report.get("/mirror").text
    row = re.search(
        r'data-money="result">.*?<span class="home-money__fig[^"]*">(.*?)</span>\s*</div>',
        html,
        re.S,
    )
    assert row, "Where the money went has its result"
    assert re.sub(r"<[^>]+>", "", row.group(1)).strip() == "−₹31"
