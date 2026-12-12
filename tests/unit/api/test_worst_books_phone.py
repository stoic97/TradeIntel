"""TICKET-1135: "Your books on your worst days" reads at a phone's width.

Found in train-3 UAT (staging, 30 Nov 2026, 390 px and a half-width desktop window, four books):
neighbouring cell labels ran into each other ("no tradesno trades"), the last column was cut at
the card's edge, and book names broke inside a word ("NIFTY option / s"). Two causes: the shared
table rule keeps every cell on one line (``.table td { white-space: nowrap }``), and the book
names were allowed to break anywhere (``overflow-wrap: anywhere``). With four or more books a
phone column is too narrow for whole names, so where the grid is narrow (under 560 px of its own
width) each worst day becomes a list: the day and its result, then one line per book (book,
swatch, what it did). Wide screens keep the grid.

Pinned here: each cell carries its book's name, the same name as its column; the stylesheet lets
cells wrap at spaces only, never inside a word; and the narrow layout exists. Whether it fits is a
browser fact: measured in Safari at 390, 950 and 1440 px for three to seven books, on the ticket.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta
from decimal import Decimal
from html import unescape
from pathlib import Path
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
CSS = re.sub(
    r"/\*.*?\*/",
    "",
    Path("services/production/api/static/css/app.css").read_text(encoding="utf-8"),
    flags=re.DOTALL,
)  # comments out, so a comma in one never splits a selector list
SYMBOLS = ["NIFTY", "CRUDEOIL", "BANKNIFTY"]


def option(tid: str, symbol: str, day: int, k: int, net: int) -> mx.Trip:
    entry = datetime(2026, 3, 2, 9, 30, tzinfo=IST) + timedelta(days=day, minutes=7 * k)
    line = mx.TradeLine(
        symbol,
        "OPT",
        "Buy",
        75,
        D(100),
        D(100),
        D(net),
        strike=D(100),
        option_type="CE",
        entry_ts=entry,
    )
    return mx.Trip(
        trip_id=tid,
        symbol=symbol,
        trading_day=entry.date().isoformat(),
        entry_ts=entry,
        exit_ts=entry + timedelta(minutes=5),
        holding_seconds=300,
        net=D(net),
        lots=1,
        risk_unit_source=s.RiskUnitSourceV1.PREMIUM_PAID,
        is_option=True,
        lines=(line,),
    )


def share(tid: str, day: int, net: int) -> mx.Trip:
    entry = datetime(2026, 3, 2, 10, 0, tzinfo=IST) + timedelta(days=day)
    line = mx.TradeLine("SOMEETF", "EQ", "Buy", 10, D(100), D(100), D(net), entry_ts=entry)
    return mx.Trip(
        trip_id=tid,
        symbol="SOMEETF",
        trading_day=entry.date().isoformat(),
        entry_ts=entry,
        exit_ts=entry + timedelta(minutes=30),
        holding_seconds=1800,
        net=D(net),
        lots=None,
        risk_unit_source=s.RiskUnitSourceV1.PREMIUM_PAID,
        is_option=False,
        lines=(line,),
    )


# Four books: three named option books of 24 trades (over the named-book minimum) and one of shares.
RECORD = [
    option(f"{b}-{i}", sym, i % 12, i, (-1) ** (i // 3 + b) * (50 + 10 * i))
    for b, sym in enumerate(SYMBOLS)
    for i in range(24)
] + [share(f"e{i}", 2 * i, -300 + 40 * i) for i in range(6)]


@pytest.fixture()
def grid(engine, monkeypatch) -> str:
    client = sign_up(TestClient(create_app()), engine, "N-5", "phonebooks")
    client.post(
        "/upload/demo", data={"csrf_token": CSRF.search(client.get("/upload").text).group(1)}
    )
    real = loader.load_for
    monkeypatch.setattr(loader, "load_for", lambda sess, trader: (RECORD, real(sess, trader)[1]))
    page = client.get("/numbers").text
    start = page.index('id="worst-books"')
    return page[start : page.index("</section>", start)]


def text(html: str) -> str:
    return " ".join(unescape(re.sub(r"<[^>]+>", " ", html)).split())


def rule(selector: str) -> str:
    """Every declaration block whose selector list names ``selector``, joined."""
    return " ".join(
        body
        for sel, body in re.findall(r"([^{}]+)\{([^{}]*)\}", CSS)
        if selector in [x.strip() for x in sel.split(",")]
    )


def test_the_record_has_four_books(grid):
    assert len(re.findall(r'<th scope="col" class="shape__book">', grid)) == 4


def test_every_cell_names_its_book_the_same_as_its_column(grid):
    books = [text(b) for b in re.findall(r'<th scope="col" class="shape__book">(.*?)</th>', grid)]
    rows = re.findall(r"<tr>(.*?)</tr>", grid[grid.index("<tbody>") :], re.DOTALL)
    assert rows
    for row in rows:
        names = [text(n) for n in re.findall(r'<span class="shape__cellbook">(.*?)</span>', row)]
        assert names == books, (names, books)


def test_book_names_never_break_inside_a_word():
    assert "anywhere" not in rule(".shape__book")
    assert "overflow-wrap: normal" in rule(".shape__book")


def test_cells_wrap_at_spaces_instead_of_running_into_the_next():
    assert "white-space: normal" in rule(".shape__grid td")


def test_a_narrow_grid_becomes_one_list_per_day():
    assert "container-type: inline-size" in rule(".shape")
    narrow = CSS[CSS.index("@container (max-width: 560px)") :]
    narrow = narrow[: narrow.index("\n}\n")]
    assert ".shape__grid tr" in narrow and "display: block" in narrow
    assert re.search(r"\.shape__cellbook \{[^}]*display: block", narrow), "each line names its book"
    assert "display: none" in rule(".shape__cellbook"), "the grid's columns already name the book"
