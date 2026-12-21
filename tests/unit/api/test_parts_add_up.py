"""TICKET-1140: printed rupee parts add up to the printed total beside them, to the rupee.

Found in train-3 UAT (1 Dec 2026): each figure was cut to whole rupees on its own, so the parts
printed beside a total could miss it by a rupee. Home's split (option trades, and stocks, ETFs
and futures) beside the card's result; the card's biggest drop beside the high it fell from and
the lowest it reached; a day's trades beside that day's total.

The rule is ``formatting.printed_parts``: the total is rounded once and prints as it does
anywhere else; each part prints as its own cut, and when the cuts miss the total the fewest parts
move a rupee each toward it, largest remainder first. One part between two printed values (a drop
between a high and the lowest, a trade between two running results) is their difference.

Every record here is made up, with halves that a cut takes each way, and every figure is read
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


# Home's split. Option trades +0.50 and +2.00 = +2.50, cut alone +₹2; the ETF +1.50, cut alone
# +₹1; the whole record +4.00, +₹4. Cut each on its own, the split read +₹2 and +₹1 = ₹3 beside
# +₹4. The cuts miss by a rupee; both dropped 0.50, a tie the earlier part takes, so the split
# prints +₹3 and +₹1.
SPLIT = [
    trip("o1", "2026-03-02T09:30", "2026-03-02T09:50", "0.50"),
    trip("o2", "2026-03-02T10:30", "2026-03-02T10:50", "2.00"),
    trip("e1", "2026-03-03T09:30", "2026-03-03T14:00", "1.50", option=False),
]

# The card's drop. Up +100.50 (his high, cut +₹100), then -201.00 to -100.50 (his lowest, cut
# -₹100): a drop of 201.00. Cut on its own it printed -₹201 "from +₹100" with the lowest at
# -₹100, a rupee more than the two figures it sits between. Printed as their difference: -₹200.
DROP = [
    trip("a", "2026-03-02T09:30", "2026-03-02T09:50", "100.50"),
    trip("b", "2026-03-02T10:30", "2026-03-02T10:50", "-201.00"),
]

# A day's trades: three of +0.50, the day +1.50, cut +₹1. Each trade alone keeps its paise
# (+₹0.50), and three of them read ₹1.50 beside a day of +₹1. In the list and in "The day as
# numbers" alike (one figure per trade, 1167), each trade sits between two printed running
# results (₹0, +₹1, +₹1): ₹0, +₹1, ₹0.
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


# ---------- Home's Net P&L, its trades as printed ----------
# TICKET-1362: Home's split card and its verdict sentence left Home (the report keeps the
# sentence and its split: test_one_trade_one_figure reads them on /mirror). Account progress's
# Net P&L is the sum of each trade as printed (scope_map.printed_sum), the total of the trades
# page it opens. Worked by hand (each running value cut toward zero, day by day):
#   2 Mar  +0.50, running 0.50 -> 0, the trade prints 0; +2.00, running 2.50 -> 2, prints 2
#   3 Mar  +1.50, running 1.50 -> 1, the trade prints 1
#   Net P&L 0 + 2 + 1 = 3 (the old card's exact total, cut once, read 4).


def test_homes_net_pnl_is_its_trades_as_printed(demo, monkeypatch):
    body = text(drawn_from(demo, monkeypatch, SPLIT).get("/").text)
    net = re.search(r"Net P&L\s*(?:ⓘ\s*)?(" + MONEY.pattern + ")", body)
    assert net and rupee(net.group(1)) == D(3), body[:600]


# ---------- the How card's biggest drop, beside its high and its lowest ----------
# TICKET-1362: the How card left Home (Know your numbers brings Biggest drop back to Home); its
# template still prints the drop beside its high and its lowest, read here as rendered.


def test_the_biggest_drop_is_the_high_less_the_lowest_as_printed():
    from services.production.api import how_you_got_here as H
    from services.production.api.app import TEMPLATES

    class Imp:
        fees_available = False
        export_date = None

    html = TEMPLATES.env.get_template("_how_you_got_here.html").render(how=H.build(DROP, Imp()))
    body = text(html)
    drop = figure_after(body, "Biggest drop")
    high = figure_after(body, "from")
    lowest = figure_after(body, "Lowest")
    assert (high, lowest) == (D(100), D(-100)), body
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
    assert total == D(1)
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
    assert running[-1] == D(1)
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
    body = text(drawn_from(demo, monkeypatch, SPLIT).get("/mirror").text)
    section = body.split("Your books", 1)[1].split("Four chapters", 1)[0]
    books = [rupee(m.group(0)) for m in re.finditer(MONEY.pattern + r"(?= \d+ trades?\.)", section)]
    # The centre's figure follows the last wedge's name: "Clock" since home's dial is by group
    # (TICKET-1242), "What we read" before.
    total = figure_after(body, "Clock")
    assert total == D(4) and len(books) == 2, (books, total, section)
    assert sum(books) == total, (books, total)
