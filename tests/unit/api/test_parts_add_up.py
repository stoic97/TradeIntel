"""TICKET-1140: printed rupee parts add up to the printed total beside them, to the rupee.

Found in train-3 UAT (1 Dec 2026): each figure was rounded to whole rupees on its own, so the parts
printed beside a total could miss it by a rupee. Home's split (option trades, and stocks, ETFs
and futures) beside the card's result; Home's biggest drop beside the high it fell from and
the lowest it reached; a day's trades beside that day's total.

The rule is ``formatting.printed_parts``: the total is rounded once and prints as it does
anywhere else; each part prints as its own rounding (once, half away from zero), and when those
miss the total the fewest parts move a rupee each toward it, largest remainder first. One part between two printed values (a drop
between a high and the lowest, a trade between two running results) is their difference.

Every record here is made up, with halves that a rounding takes each way, and every figure is read
off the rendered page, never off a view's dict. Worked by hand in the comments.
"""

from __future__ import annotations

import re
from datetime import datetime
from decimal import Decimal
from html import unescape
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

from services.production.api import routes_home as RH
from services.production.api import routes_mirror as RM
from services.production.api import scope_facts as SF
from services.production.api.app import create_app
from services.production.mirror import metrics as mx
from services.shared.schemas import scope_v1 as s
from tests.helpers.form_token import token_for
from tests.helpers.scope_home_read import read_home
from tests.helpers.upload import sign_up

IST = ZoneInfo("Asia/Kolkata")
D = Decimal


def trip(tid: str, opened: str, closed: str, net: str, option: bool = True) -> mx.Trip:
    entry = datetime.fromisoformat(opened).replace(tzinfo=IST)
    leave = datetime.fromisoformat(closed).replace(tzinfo=IST)
    symbol, seg = ("NIFTY", "OPT") if option else ("WIDGETETF", "EQ")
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
        lines=(mx.TradeLine(symbol, seg, "Buy", 1, None, None, D(net)),),
    )


# Home's split. Option trades +0.50 and +2.00 = +2.50, rounded alone +₹3 (half away from zero);
# the ETF +1.50, rounded alone +₹2; the whole record +4.00, +₹4. Rounded each on its own, the split
# would read +₹3 and +₹2 = ₹5 beside +₹4. Both were rounded up by 0.50, a tie the earlier part
# gives back, so the split prints +₹2 and +₹2.
SPLIT = [
    trip("o1", "2026-03-02T09:30", "2026-03-02T09:50", "0.50"),
    trip("o2", "2026-03-02T10:30", "2026-03-02T10:50", "2.00"),
    trip("e1", "2026-03-03T09:30", "2026-03-03T14:00", "1.50", option=False),
]

# The card's drop. Up +100.50 (his high, +₹101, half away from zero), then -201.00 to -100.50 (his
# lowest, -₹101): a drop of 201.00. Rounded on its own it would print -₹201 "from +₹101" with the
# lowest at -₹101, a rupee less than the two figures it sits between. Printed as their
# difference: 101 - (-101) = -₹202.
DROP = [
    trip("a", "2026-03-02T09:30", "2026-03-02T09:50", "100.50"),
    trip("b", "2026-03-02T10:30", "2026-03-02T10:50", "-201.00"),
]

# A day's trades: three of +0.50, the day +1.50, +₹2 (half away from zero). Each trade alone
# rounds to +₹1, and three of them read ₹3 beside a day of +₹2. In the list and in "The day as
# numbers" alike (one figure per trade, 1167), each trade sits between two printed running
# results (0.50 -> +₹1, 1.00 -> +₹1, 1.50 -> +₹2): +₹1, ₹0, +₹1.
DAY = [
    trip("d1", "2026-03-04T09:30", "2026-03-04T09:40", "0.50"),
    trip("d2", "2026-03-04T10:30", "2026-03-04T10:40", "0.50"),
    trip("d3", "2026-03-04T11:30", "2026-03-04T11:40", "0.50"),
]

MONEY = re.compile(r"([+−]?)₹([\d,]+(?:\.\d+)?)")


def text(html: str) -> str:
    return " ".join(unescape(re.sub(r"<[^>]+>", " ", html)).split())


def rupee(written: str) -> Decimal:
    """A rupee figure as the page writes it: +₹1,234, −₹5, ₹0, +₹0.50."""
    m = MONEY.fullmatch(written.strip())
    assert m, f"not a rupee figure: {written!r}"
    value = D(m.group(2).replace(",", ""))
    return -value if m.group(1) == "−" else value


def figure_after(body: str, words: str) -> Decimal:
    m = re.search(re.escape(words) + r"\s*(" + MONEY.pattern + r")", body)
    assert m, f"no figure after {words!r} in: {body[:600]}"
    return rupee(m.group(1))


@pytest.fixture()
def demo(engine):
    client = sign_up(TestClient(create_app()), engine, "C-1", "visitor")
    client.post("/upload/demo", data={"csrf_token": token_for(client)})
    return client


def drawn_from(demo, monkeypatch, record):
    real = RM.load_record

    def load(request):
        early, got = real(request)
        if early is not None:
            return early, got
        _trips, imp, _context = got
        return None, (record, imp, SF.record_context(record))

    monkeypatch.setattr(RM, "load_record", load)
    real_load_for = RH.loader.load_for

    def load_for(sess, trader):  # Home reads the record straight from the loader
        _trips, imp = real_load_for(sess, trader)
        return record, imp

    monkeypatch.setattr(RH.loader, "load_for", load_for)
    return demo


# ---------- Home's Net P&L, the record rounded once ----------
# TICKET-1362: Home's split card and its verdict sentence left Home (the report keeps the
# sentence and its split: test_one_trade_one_figure reads them on /mirror). Now Account
# progress's Net P&L is his whole-period result rounded once (mx.period_result), the figure
# Scope's dial and After charges print. Worked by hand: 0.50 + 2.00 + 1.50 = 4.00 -> +4 (each
# trade rounded along its day and added up would read 1 + 2 + 2 = 5: 2 Mar runs 0.50 -> 1 and
# 2.50 -> 3, 3 Mar 1.50 -> 2).


def test_homes_net_pnl_is_the_record_rounded_once(demo, monkeypatch):
    body = text(drawn_from(demo, monkeypatch, SPLIT).get("/").text)
    net = re.search(r"Net P&L\s*(?:ⓘ\s*)?(" + MONEY.pattern + ")", body)
    assert net and rupee(net.group(1)) == D(4), body[:600]


# ---------- Home's biggest drop, beside its high and its lowest ----------
# The How card that first printed these three is retired (1321, comment 18938). Home prints them
# now: Know your numbers' Biggest drop "from" its high, and Account progress's chart says the
# lowest its candle reached (", low …" in the candle's own line). Read here on "/" as rendered.


def test_the_biggest_drop_is_the_high_less_the_lowest_as_printed(demo, monkeypatch):
    body = text(drawn_from(demo, monkeypatch, DROP).get("/").text)
    tile = body.split("Biggest drop", 1)[1]
    drop = figure_after("Biggest drop" + tile, "Biggest drop")
    high = figure_after(tile, "from")
    lowest = figure_after(body, ", low")
    assert (high, lowest) == (D(101), D(-101)), body
    assert high - lowest == -drop, (high, lowest, drop)


# ---------- a day's trades beside that day's total ----------


def day_groups(html: str) -> list[tuple[Decimal, list[Decimal]]]:
    out = []
    for group in re.findall(r'<section class="trades__group">(.*?)</section>', html, re.DOTALL):
        head = text(re.search(r'<div class="trades__title">(.*?)</div>', group, re.DOTALL).group(1))
        total = rupee(head.split("·")[-1])
        rows = [
            rupee(text(x))
            for x in re.findall(r'<span class="trade__net[^"]*">(.*?)</span>', group, re.DOTALL)
        ]
        out.append((total, rows))
    return out


def test_a_days_trades_add_up_to_its_total_on_the_day_page(demo, monkeypatch):
    html = drawn_from(demo, monkeypatch, DAY).get("/mirror/day/2026-03-04").text
    groups = day_groups(html)
    assert len(groups) == 1 and len(groups[0][1]) == 3, groups
    total, rows = groups[0]
    assert total == D(2)
    assert sum(rows) == total, (rows, total)


def test_the_day_as_numbers_adds_up_to_its_running_result(demo, monkeypatch):
    html = drawn_from(demo, monkeypatch, DAY).get("/mirror/day/2026-03-04").text
    table = re.search(
        r"<caption>The day, trade by trade, as each closed</caption>(.*?)</table>", html, re.DOTALL
    )
    assert table, "the day page has its table"
    rows = [
        [text(c) for c in re.findall(r"<td[^>]*>(.*?)</td>", r, re.DOTALL)]
        for r in re.findall(r"<tr>(.*?)</tr>", table.group(1), re.DOTALL)
        if "<td" in r
    ]
    results = [rupee(r[2]) for r in rows]
    running = [rupee(r[3]) for r in rows]
    assert running[-1] == D(2)
    before = D(0)
    for result, after in zip(results, running, strict=True):
        assert result == after - before, (results, running)
        before = after
    assert figure_after(text(html), "finished") == running[-1]


def test_the_trades_behind_a_fact_add_up_to_their_group(demo, monkeypatch):
    html = drawn_from(demo, monkeypatch, DAY).get("/mirror/fact/busiest/trades").text
    groups = day_groups(html)
    assert groups, "the list has its groups"
    for total, rows in groups:
        assert sum(rows) == total, (rows, total)


# ---------- Scope home: the books beside the result ----------


def test_the_books_add_up_to_the_result_on_scope_home(demo, monkeypatch):
    # Changed by hand (Scope's first page as one story, 26 Dec 2026): Your books is the chart,
    # a row per book, read with tests/helpers/scope_home_read.
    page = read_home(drawn_from(demo, monkeypatch, SPLIT))
    books = list(page["rows"].values())
    total = page["centre"]
    assert total == D(4) and len(books) == 2, (books, total)
    assert sum(books) == total == page["headline"], (books, total)
