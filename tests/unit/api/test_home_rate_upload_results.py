"""TICKET-1201: Home's win rate, upload count and result labels, read off the rendered page.

Line 1: Home shows "Made money N of 100" only where wins + losses reach 30, the rule 1133 put in
``metrics.rate_has_enough``: 29 decided and one level trade shows no rate, 30 decided shows one.
Line 2: "Upload N" is the trader's own count of uploads, not the site's import id: another
trader's uploads do not move it.
Line 3: the result tile says what it covers ("Whole record" under All, the book's name under a
chip), and the books toggle gives a chip to exactly the books "Your books" gives a row, so no
book is pooled into "Other options" on Home that has its own row there.

Every trade here is made up.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import select

from services.production.db import models as m
from services.production.db.session import make_session
from services.production.mirror import loader
from services.production.mirror import metrics as mx
from services.shared.schemas import scope_v1 as s
from tests.helpers.upload import DUPES, another_trader, upload

IST = ZoneInfo("Asia/Kolkata")
START = datetime(2026, 3, 2, 10, 0, tzinfo=IST)


def trip(
    tid: str, opened: datetime, net: int, symbol: str = "NIFTY", option: bool = True
) -> mx.Trip:
    leave = opened + timedelta(minutes=10)
    line = mx.TradeLine(
        symbol, "OPT" if option else "EQ", "Buy", 75, None, None, Decimal(net), entry_ts=opened
    )
    return mx.Trip(
        trip_id=tid,
        symbol=symbol,
        trading_day=opened.date().isoformat(),
        entry_ts=opened,
        exit_ts=leave,
        holding_seconds=600,
        net=Decimal(net),
        lots=1,
        risk_unit_source=s.RiskUnitSourceV1.PREMIUM_PAID,
        is_option=option,
        lines=(line,),
    )


def book(
    prefix: str, symbol: str, count: int, net: int, option: bool = True, hour: int = 0
) -> list[mx.Trip]:
    return [
        trip(f"{prefix}{i}", START + timedelta(days=i, hours=hour), net, symbol, option)
        for i in range(count)
    ]


def decided(wins: int, losses: int, level: int) -> list[mx.Trip]:
    nets = [100] * wins + [-50] * losses + [0] * level
    return [trip(f"d{i}", START + timedelta(days=i), n) for i, n in enumerate(nets)]


def plain(html: str) -> str:
    return " ".join(re.sub(r"<[^>]+>", " ", html).split())


@pytest.fixture()
def home(client, monkeypatch):
    def make(trips: list[mx.Trip], query: str = "") -> str:
        upload(client, DUPES / "clean.csv")
        real = loader.load_for
        monkeypatch.setattr(loader, "load_for", lambda sess, trader: (trips, real(sess, trader)[1]))
        return client.get("/" + query).text

    return make


def made_money(page: str) -> str:
    """TICKET-1362: Home's rate is Account progress's Batting average KPI (it opens his wins)."""
    return plain(
        re.search(
            r'<a class="hs-kpi" href="[^"]*result=winners[^"]*">.*?</a>', page, re.DOTALL
        ).group(0)
    )


def test_29_decided_and_a_level_trade_shows_no_rate_on_home(home):
    """TICKET-1201 line 1: 29 decided + 1 level is 30 trades but 29 decided, so no rate."""
    kpi = made_money(home(decided(wins=15, losses=14, level=1)))
    assert "of 100" not in kpi
    assert "—" in kpi


def test_30_decided_shows_a_rate_on_home(home):
    """TICKET-1201 line 1: 30 decided trades is the minimum, and Home shows the rate."""
    kpi = made_money(home(decided(wins=15, losses=15, level=0)))
    assert "Batting average 50 of 100" in kpi


def test_upload_number_is_the_traders_own_not_the_site_import_id(client, engine):
    """TICKET-1201 line 2: a second trader's upload is his Upload 1 though the site's import id is
    2. (TICKET-1362: the "Your report · Upload N" line left Home; the count is read where kept.)"""
    upload(client, DUPES / "clean.csv")
    another_trader(client, engine, "secondtrader")
    with make_session(engine) as sess:
        him = sess.scalars(select(m.Trader).where(m.Trader.login_id == "secondtrader")).one()
        imp = loader.current_import(sess, him)
        assert imp.id == 2 and loader.upload_number(sess, him, imp) == 1


def mixed() -> list[mx.Trip]:
    """NIFTY 25 (its own row), BANKNIFTY 12 + SENSEX 5 (pooled), a 3-trade stock book (its own row)."""
    return (
        book("n", "NIFTY", 25, -40, hour=0)
        + book("b", "BANKNIFTY", 12, 10, hour=1)
        + book("s", "SENSEX", 5, -5, hour=2)
        + book("e", "RELIANCE", 3, -2, option=False, hour=3)
    )


def chips(page: str) -> list[str]:
    nav = re.search(r'<nav class="hs-ap__books".*?</nav>', page, re.DOTALL).group(0)
    return re.findall(r'class="hs-chip[^"]*"[^>]*>([^<]+)<', nav)


def test_books_toggle_gives_a_chip_to_every_book_that_has_a_row_in_your_books(home):
    """TICKET-1201 line 3: one rule. The chips are All and each book "Your books" gives a row of its
    own; the pool, "Other options" (17 trades here), keeps 987's 20-trade line and has no chip."""
    trips = mixed()
    rows = {b.label for b in mx.verdict(trips).books}
    shown = chips(home(trips))
    assert shown[0] == "All"
    assert set(shown[1:]) == rows - {"Other options"}
    assert "Stocks and ETFs" in shown and "NIFTY options" in shown


def test_the_pool_has_a_chip_from_20_trades_and_never_holds_a_book_with_its_own_row(home):
    """TICKET-1201 line 3: a pool of 20 or more is a chip, and no named book is inside it."""
    trips = (
        book("n", "NIFTY", 25, -40)
        + book("b", "BANKNIFTY", 12, 10, hour=1)
        + book("s", "SENSEX", 8, -5, hour=2)
    )
    shown = chips(home(trips))
    assert shown == ["All", "NIFTY options", "Other options"]
    pooled = dict(mx.book_groups(trips))["Other options"]
    assert {t.symbol for t in pooled} == {"BANKNIFTY", "SENSEX"}


def test_net_pnl_is_the_whole_record_under_all_and_under_a_book_chip(home):
    """TICKET-1201 line 3 said the tile never reads "Result" for a part of the record. TICKET-1362:
    Account progress's Net P&L is always the whole record; a book chip moves the chart only."""

    def net(page: str) -> str:
        return re.search(r'class="hs-kpi__fig num num--\w+">([^<]+)<', page).group(1)

    assert net(home(mixed())) == net(home(mixed(), "?book=nifty-options"))
