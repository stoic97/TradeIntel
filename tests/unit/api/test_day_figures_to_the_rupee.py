"""TICKET-1361: every day figure on Your numbers that opens trades prints the total of the trades
it opens, to the rupee (the rest of TICKET-1358).

Two made-up records. A trade's printed figure is the step between its day's running result before
and after it, in the order the day's trades closed, each rounded once, half away from zero.

MIXED: 20 weekdays from Monday 7 September 2026, each with, in the order they close,
    A  NIFTY option       +20.15     running  +20.15 ->  20    A = 20
    B  BANKNIFTY option  -100.60     running  -80.45 -> -80    B = -80 - 20 = -100
    C  NIFTY option       +50.70     running  -29.75 -> -30    C = -30 - (-80) = +50
and on each Monday and Wednesday (8 days) a fourth, a NIFTY option closed the same afternoon:
    H                     -30.45     running  -60.20 -> -60    H = -60 - (-30) = -30
Every trade closes the day it opened, so every figure below counts all of them.
So, by the figures the trades lists print:
    BANKNIFTY's cell on a worst day  -100                       (exact -100.60 rounded: -101)
    days of 3 trades closed (12)     12 x -30 = -360            (exact 12 x -29.75 = -357)
    days of 4 trades closed (8)      8 x -60 = -480             (exact 8 x -60.20 = -481.60: -482)
The worst days are the five earliest of the eight days of -60.20, and on each NIFTY's cell is
A + C + H = 20 + 50 - 30 = +40.

HELD: every trade held past its day, so the page reads them by the day they closed, which gathers
trades opened on different days. Each trade is alone on the day it opened, so it prints its own
net rounded once, half away from zero: -10.60 -> -11, +20.60 -> +21. 4 weeks, each with
    Monday    NIFTY option  -10.60  }  both close Wednesday: -11 - 11 = -22   (exact -21.20: -21)
    Tuesday   a share       -10.60  }
    Wednesday a share       +20.60  }  both close Friday:    +21 + 21 = +42   (exact +41.20: +41)
    Thursday  NIFTY option  +20.60  }
"""

from __future__ import annotations

import re
from datetime import datetime, time, timedelta
from decimal import Decimal
from html import unescape
from urllib.parse import parse_qs, urlparse

import pytest

from services.production.api import formatting
from services.production.api import heroes as H
from services.production.api import numbers as N
from services.production.api import scope_facts as SF
from services.production.api import trade_list as TL
from services.production.mirror import metrics as mx
from services.shared.schemas import scope_v1 as s
from tests.helpers.scope_chapters import IMP
from tests.helpers.upload import upload, upload_client

D = Decimal
MONDAY = datetime.fromisoformat("2026-09-07T00:00:00+05:30")


def _trip(
    tid: str, day: datetime, start: str, net: str, symbol: str = "NIFTY", days_held: int = 0
) -> mx.Trip:
    entry = datetime.combine(day.date(), time.fromisoformat(start), day.tzinfo)
    exit_ = entry + timedelta(days=days_held, minutes=15)
    option = symbol != "WIDGET"
    line = mx.TradeLine(
        symbol=symbol,
        segment="OPT" if option else "EQ",
        side="Buy",
        quantity=75,
        entry_price=D("100.05"),
        exit_price=D("101.10"),
        net=D(net),
        strike=D(20000) if option else None,
        option_type="CE" if option else None,
        entry_ts=entry,
    )
    return mx.Trip(
        trip_id=tid,
        symbol=symbol,
        trading_day=entry.date().isoformat(),
        entry_ts=entry,
        exit_ts=exit_,
        holding_seconds=int((exit_ - entry).total_seconds()),
        net=D(net),
        lots=1,
        risk_unit_source=s.RiskUnitSourceV1.DECLARED_BUDGET,
        is_option=option,
        lines=(line,),
    )


def _mixed() -> list[mx.Trip]:
    days = [MONDAY + timedelta(days=w * 7 + d) for w in range(4) for d in range(5)]
    out = []
    for i, day in enumerate(days):
        out.append(_trip(f"a{i:02d}", day, "09:20", "20.15"))
        out.append(_trip(f"b{i:02d}", day, "10:05", "-100.60", "BANKNIFTY"))
        out.append(_trip(f"c{i:02d}", day, "14:10", "50.70"))
        if day.weekday() in (0, 2):
            out.append(_trip(f"h{i:02d}", day, "15:00", "-30.45"))
    return out


def _held() -> list[mx.Trip]:
    out = []
    for w in range(4):
        mon, tue, wed, thu = (MONDAY + timedelta(days=w * 7 + d) for d in range(4))
        out.append(_trip(f"p{w}", mon, "10:00", "-10.60", days_held=2))
        out.append(_trip(f"q{w}", tue, "10:05", "-10.60", "WIDGET", days_held=1))
        out.append(_trip(f"r{w}", wed, "11:00", "20.60", "WIDGET", days_held=2))
        out.append(_trip(f"s{w}", thu, "11:05", "20.60", days_held=1))
    return out


class Record:
    def __init__(self, trips: list[mx.Trip]):
        self.trips = trips
        self.ctx = SF.record_context(trips)
        self.nets = self.ctx["printed"]

    def opened_total(self, href: str) -> int:
        """The total the trades page a link opens prints: its groups' headers added up."""
        url = urlparse(unescape(href))
        key = url.path.removeprefix("/mirror/fact/").removesuffix("/trades")
        query = {k: v[0] for k, v in parse_qs(url.query).items()}
        listing = TL.listing(key, self.ctx, query, {})
        assert listing["shown"], f"{href} opens no trades"
        return formatting.whole(sum((g["net"] for g in listing["groups"]), D(0)))


MIXED = Record(_mixed())
HELD = Record(_held())


def printed(value) -> int:
    return formatting.whole(value)


def _cells(record: Record) -> list[dict]:
    cal = N.calendar(record.trips)
    return [c for m in cal["months"] for week in m["weeks"] for c in week if c and c["href"]]


# ---------- Day tiles ----------


@pytest.mark.parametrize(("key", "expected"), [("best_day", 42), ("worst_day", -22)])
def test_a_day_tile_prints_the_total_of_the_trades_it_opens(key, expected):
    tile = N.build(HELD.trips, {}, gross=True, nets=HELD.nets)["tiles"][key]
    assert printed(tile["value"]) == HELD.opened_total(tile["href"]) == expected


# ---------- Calendar cells ----------


def test_every_calendar_cell_prints_the_total_of_the_trades_it_opens():
    cells = _cells(HELD)
    assert [printed(c["net"]) for c in cells] == [HELD.opened_total(c["href"]) for c in cells]
    assert sorted({printed(c["net"]) for c in cells}) == [-22, 42]


def test_the_calendar_s_short_figure_and_text_table_say_the_same_rupees():
    cal = N.calendar(HELD.trips)
    assert {c["short"].value for c in _cells(HELD)} == {"−22", "+42"}
    assert "−₹22" in cal["table"] and "+₹42" in cal["table"]
    assert "₹21" not in cal["table"] and "₹41" not in cal["table"]


# ---------- Worst days and their books ----------


def test_each_worst_day_prints_the_total_of_the_trades_it_opens():
    days = N.worst_books(HELD.trips)["days"]
    assert len(days) == 4
    for d in days:
        assert printed(d["net"]) == HELD.opened_total(d["href"]) == -22


def test_each_book_on_a_worst_day_is_the_total_of_the_trades_it_opens():
    wb = N.worst_books(MIXED.trips)
    cells = [c for d in wb["days"] for c in d["cells"] if c["href"]]
    assert cells
    assert [printed(c["net"]) for c in cells] == [MIXED.opened_total(c["href"]) for c in cells]
    assert {(c["book"], printed(c["net"])) for c in cells} == {
        ("NIFTY options", 40),
        ("BANKNIFTY options", -100),
    }


# ---------- Days by trade count ----------


def _thirds():
    return {t["value"]: t for t in N.day_trades(MIXED.trips)["thirds"]}


@pytest.mark.parametrize(("third", "expected"), [("3", -360), ("4", -480)])
def test_a_days_by_trade_count_row_prints_the_total_of_the_trades_it_opens(third, expected):
    row = _thirds()[third]
    assert printed(row["net"]) == MIXED.opened_total(row["href"]) == expected


def test_the_behaviour_hero_prints_the_same_rows_to_the_same_rupee():
    """The hero draws Your numbers' own groups, with the same links."""
    block = H._behaviour_days(H.Record(trips=MIXED.trips, imp=IMP, context=MIXED.ctx, expiries={}))
    seen = [(printed(side.net), MIXED.opened_total(side.href)) for side in block.sides]
    assert seen == [(-480, -480), (-360, -360)]


# ---------- Gate 2: one day, one figure, wherever it is printed ----------

COLUMNS = (
    "Date,Time,Name,Buy/Sell,Order,Exchange,Segment,Quantity/Lot,Trade Price,Trade Value,Status"
)
UPLOADED = ("2026-10-12", "2026-10-13", "2026-10-14", "2026-10-15")


def _fill(day: str, at: str, strike: int, side: str, price: str) -> str:
    return (
        f"{day},{at},WIDGETOIL 19 NOV {strike} CALL,{side},INTRADAY,MCX,Commodity,100,"
        f"{price},{100 * D(price):.2f},Traded"
    )


def _export() -> bytes:
    """A made-up file with paise: two same-day trades a day, and one bought on the first day
    and sold on the second."""
    rows = [COLUMNS]
    for day in UPLOADED:
        rows += [
            _fill(day, "09:20:00", 5000, "BUY", "50.00"),
            _fill(day, "09:30:00", 5000, "SELL", "50.1575"),
            _fill(day, "10:20:00", 5000, "BUY", "50.00"),
            _fill(day, "10:30:00", 5000, "SELL", "49.1455"),
        ]
    rows += [
        _fill(UPLOADED[0], "15:00:00", 5100, "BUY", "50.00"),
        _fill(UPLOADED[1], "09:05:00", 5100, "SELL", "49.5455"),
    ]
    return ("\n".join(rows) + "\n").encode()


def _words(html: str) -> str:
    return " ".join(re.sub(r"<[^>]+>", "", unescape(html)).split())


def test_a_day_prints_the_same_figure_on_numbers_the_day_page_the_journal_and_home(engine):
    client = upload_client(engine)
    upload(client, content=_export())
    numbers = unescape(client.get("/numbers").text)
    cells = dict(re.findall(r"<title>(\d+ \w+ \d{4}): \d+ trades?, ([^<]+?)</title>", numbers))
    assert len(cells) == len(UPLOADED)
    # Home totals one day, Your last session (Home's days list left it with 1364).
    home = [
        _words(row)
        for row in re.findall(
            r'<section class="card hs-sec hs-sess.*?</section>', client.get("/").text, re.S
        )
    ]
    assert home
    compared = 0
    for iso in UPLOADED:
        day = f"{int(iso[-2:])} Oct 2026"
        page = client.get(f"/mirror/day/{iso}").text
        (header,) = re.findall(r'class="trades__title">(.*?)</div>', page, re.S)
        whole = _words(header).split("· ")[-1]
        (journal,) = set(re.findall(r'href="(/journals/\d+)', page)) or {None}
        if iso == UPLOADED[0]:
            # A trade held past the day: the day is the whole day, and both pages say what
            # Your numbers gives it, its same-day trades.
            said = f"came to {cells[day]}, the figure Your numbers gives this day"
            assert said in _words(page)
            assert said in _words(client.get(f"{journal}?then=day").text)
            assert whole != cells[day]
        else:
            assert whole == cells[day]
        for row in home:
            if day in row:
                assert whole in row
                compared += 1
    assert compared
