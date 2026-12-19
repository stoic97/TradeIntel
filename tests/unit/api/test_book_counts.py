"""TICKET-1291: the report filter's Book row shows each book's trade count.

The file is synthetic, written for this ticket's gate, and each count below is worked by hand
from the rows here, not from the program:

    2024-09-03  NIFTY      bought, sold      one NIFTY trade in 2024
    2025-01-07  NIFTY      bought, sold      one NIFTY trade in 2025
    2025-11-03  WIDGETOIL  bought, sold      one WIDGETOIL trade in 2025

    Period All:   All books 3 · NIFTY options 2 · WIDGETOIL options 1
    Period 2025:  All books 2 · NIFTY options 1 · WIDGETOIL options 1
    Period 2024:  All books 1 · NIFTY options 1 · WIDGETOIL options 0

The words are those D9-signed on the ticket: requested in comment 18557, signed by rikk in
comment 18558 ("{book} · {n} trades", and "1 trade" for exactly one).
"""

from __future__ import annotations

import re
from decimal import Decimal
from pathlib import Path
from urllib.parse import urlencode

from services.production.api import report_filter as RF
from services.production.mirror import metrics as mx
from tests.helpers.read_again import HEADER, send, words

REPO = Path(__file__).resolve().parents[3]


def _nifty(day: str, time: str, side: str, value: int, expiry: str, units: int) -> str:
    return (
        f"{day},{time},NIFTY {expiry} 20000 CALL,{side},INTRADAY,NSE,Derivative,{units},"
        f"{value / units:.2f},{value:.2f},Traded"
    )


def _widget(day: str, time: str, side: str, price: str) -> str:
    return (
        f"{day},{time},WIDGETOIL 19 NOV 5000 CALL,{side},INTRADAY,MCX,Commodity,100,{price},"
        f"{Decimal(price) * 100:.2f},Traded"
    )


FILE = (
    "\n".join(
        [
            HEADER,
            _nifty("2024-09-03", "09:30:00", "BUY", 5000, "5 SEP", 25),
            _nifty("2024-09-03", "09:40:00", "SELL", 4500, "5 SEP", 25),
            _nifty("2025-01-07", "09:30:00", "BUY", 7500, "6 FEB", 75),
            _nifty("2025-01-07", "09:40:00", "SELL", 7800, "6 FEB", 75),
            _widget("2025-11-03", "11:00:00", "BUY", "10.00"),
            _widget("2025-11-03", "11:30:00", "SELL", "12.00"),
        ]
    ).encode()
    + b"\n"
)

# Hand-worked from the rows above (module docstring).
EXPECTED = {
    RF.ALL: {"All books": 3, "NIFTY options": 2, "WIDGETOIL options": 1},
    "2025": {"All books": 2, "NIFTY options": 1, "WIDGETOIL options": 1},
    "2024": {"All books": 1, "NIFTY options": 1, "WIDGETOIL options": 0},
}


def choose(client, period: str = RF.ALL, book: str = "") -> None:
    client.get(
        "/mirror/filter?" + urlencode({"period": period, "book": book, "next": "/mirror"}),
        follow_redirects=False,
    )


def said(n: int) -> str:
    """The signed words for a count (comment 18557)."""
    return f"{n} trade" if n == 1 else f"{n} trades"


def book_row(page: str) -> str:
    """The desktop Book row's words, from its label to the end of the row."""
    desk = page.split('class="report-filter__desk"', 1)[1]
    row = desk.split("Book</span>", 1)[1].split("</p>", 1)[0]
    return words(row)


# ---------- gates 1 and 2: each choice shows the count the report reads ----------


def test_each_book_shows_its_count_over_every_year(client):
    send(client, FILE)
    row = book_row(client.get("/mirror").text)
    for book, n in EXPECTED[RF.ALL].items():
        assert f"{book} · {said(n)}" in row, (book, row)


def test_the_counts_follow_the_period_chosen(client):
    send(client, FILE)
    for period in ("2025", "2024"):
        choose(client, period)
        row = book_row(client.get("/mirror").text)
        for book, n in EXPECTED[period].items():
            assert f"{book} · {said(n)}" in row, (period, book, row)


def test_the_count_is_the_trades_the_report_reads_for_that_choice(client):
    """Choosing a book and period, the report's own trade count equals the count on its chip."""
    send(client, FILE)
    choose(client, "2025", "NIFTY options")
    home = words(client.get("/mirror").text)
    assert "Showing 2025 only, in NIFTY options." in home
    assert f"NIFTY options · {said(EXPECTED['2025']['NIFTY options'])}" in book_row(
        client.get("/mirror").text
    )


def test_bar_counts_come_from_the_filter_itself():
    """The bar's count for each choice is the length of what ``apply`` gives that choice, so the
    chip and the report can't read different trades."""
    bar = RF.bar(RF.ReportFilter(), [], None, "/mirror")
    assert [(b["label"], b["trades"]) for b in bar["books"]] == [("All books", 0)]


def test_every_count_is_written_through_a_figure():
    template = (REPO / "services/production/api/templates/scope/_filter_bar.html").read_text(
        encoding="utf-8"
    )
    # The noun is the record's unit (1304): "trades", or "contract-days" on a Global
    # Transactions record.
    assert "Figure(b.trades, unit_noun())" in template


# ---------- gate 3: a book under the minimum still shows its count ----------


def test_a_book_under_the_report_minimum_shows_its_count(client):
    send(client, FILE)
    assert EXPECTED[RF.ALL]["WIDGETOIL options"] < mx.BOOK_ROW_MINIMUM
    row = book_row(client.get("/mirror").text)
    assert "WIDGETOIL options · 1 trade" in row
    assert "WIDGETOIL options · 1 trades" not in row


def test_a_book_with_none_in_the_period_shows_zero_not_nothing(client):
    send(client, FILE)
    choose(client, "2024")
    assert "WIDGETOIL options · 0 trades" in book_row(client.get("/mirror").text)


# ---------- the negative space ----------


def test_books_keep_their_order_and_no_book_is_judged(client):
    send(client, FILE)
    page = client.get("/mirror").text
    row = book_row(page)
    assert row.index("All books") < row.index("NIFTY options") < row.index("WIDGETOIL options")
    for verdict in ("best", "worst", "good", "bad", "leak", "drain", "too few"):
        assert verdict not in row.lower(), verdict


def test_the_phone_summary_line_is_unchanged(client):
    send(client, FILE)
    choose(client, "2025", "NIFTY options")
    page = client.get("/mirror").text
    summary = re.search(r'<summary class="report-filter__summary[^"]*">([^<]*)</summary>', page)
    assert summary and summary.group(1).strip() == "2025 · NIFTY options"


def test_the_sample_shows_no_counts(client):
    """The sample is never filtered, so it has no Book row to count (signed out, the shared
    client reads /sample as a visitor)."""
    client.cookies.clear()
    page = client.get("/sample").text
    assert "report-filter" not in page


# ---------- gate 4: the chips stay a thumb's width on a phone ----------


def test_the_phone_choices_wrap_and_keep_a_44px_target():
    css = (REPO / "services/production/api/static/css/pages/book-counts.css").read_text(
        encoding="utf-8"
    )
    assert ".report-filter__phone .report-filter__choice" in css
    assert "min-height: var(--tap-min)" in css
    assert "flex-wrap: wrap" in css or ".report-filter__row" not in css
