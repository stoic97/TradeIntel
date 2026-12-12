"""TICKET-1176: Your numbers draws "By how close to expiry you closed" only when at least one
trade in the record has a contract expiry.

Gate (approved 5 Dec 2026):
1. No trade with a contract expiry: no heading, no sentence, no table.
2. At least one trade with an expiry: the section reads exactly as it does today.
3. Rendered for a stocks-only record (heading absent) and an options record (heading present).

The records are made up and worked by hand. Shares carry no contract, so a stocks-only record has
no expiry to read; the demo file is NIFTY options, so its page has one.
"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from decimal import Decimal
from html import unescape
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

from services.production.api import numbers as N
from services.production.api.app import create_app
from services.production.mirror import loader
from services.production.mirror import metrics as mx
from services.shared.schemas import scope_v1 as s
from tests.helpers.upload import CSRF, sign_up

IST = ZoneInfo("Asia/Kolkata")
D = Decimal

HEADING = "By how close to expiry you closed"
SENTENCE = "Days left on the contract when you closed it."


def share(tid: str, when: str, net: str) -> mx.Trip:
    """A share bought and sold the same day: no strike, no option type, no contract expiry."""
    leave = datetime.fromisoformat(when).replace(tzinfo=IST)
    entry = leave - timedelta(minutes=30)
    line = mx.TradeLine("TATASTEEL", "EQ", "Buy", 10, D(100), D(100), D(net), entry_ts=entry)
    return mx.Trip(
        trip_id=tid,
        symbol="TATASTEEL",
        trading_day=entry.date().isoformat(),
        entry_ts=entry,
        exit_ts=leave,
        holding_seconds=1800,
        net=D(net),
        lots=None,
        risk_unit_source=s.RiskUnitSourceV1.PREMIUM_PAID,
        is_option=False,
        lines=(line,),
    )


def option(tid: str, when: str, net: str) -> mx.Trip:
    leave = datetime.fromisoformat(when).replace(tzinfo=IST)
    entry = leave - timedelta(minutes=20)
    line = mx.TradeLine(
        "NIFTY",
        "OPT",
        "Buy",
        75,
        D(100),
        D(100),
        D(net),
        strike=D(24000),
        option_type="CE",
        entry_ts=entry,
    )
    return mx.Trip(
        trip_id=tid,
        symbol="NIFTY",
        trading_day=entry.date().isoformat(),
        entry_ts=entry,
        exit_ts=leave,
        holding_seconds=1200,
        net=D(net),
        lots=1,
        risk_unit_source=s.RiskUnitSourceV1.PREMIUM_PAID,
        is_option=True,
        lines=(line,),
    )


# Three shares on three days: none has a contract, so none has an expiry.
STOCKS = [
    share("s1", "2026-03-02T11:00", "120"),
    share("s2", "2026-03-03T11:00", "-40"),
    share("s3", "2026-03-04T11:00", "60"),
]
# The same three shares and one NIFTY option closed Mon 2 Mar, its contract expiring Tue 3 Mar.
ONE_OPTION = [*STOCKS, option("o1", "2026-03-02T10:00", "-80")]
ONE_EXPIRY = {loader.expiry_key(ONE_OPTION[-1].lines[0]): date(2026, 3, 3)}


def plain(html: str) -> str:
    return " ".join(unescape(re.sub(r"<[^>]+>", " ", html)).split())


# ---------- what the builder says ----------


def test_a_stocks_only_record_has_no_expiry_to_show():
    assert N.build(STOCKS, {}, gross=True).get("has_expiry") is False


def test_one_trade_with_an_expiry_is_enough_to_show_the_section():
    view = N.build(ONE_OPTION, ONE_EXPIRY, gross=True)
    assert view.get("has_expiry") is True
    # The three shares are still the ones left out, as today: o1 closed 1 day before its expiry.
    assert view["no_expiry"] == 3
    assert [(r["name"], r["trades"]) for r in view["expiry"] if r["trades"]] == [("1 day left", 1)]


def test_options_whose_expiry_the_file_does_not_give_count_as_no_expiry():
    # The page's own words call such a trade one with "no contract expiry in the file".
    assert (
        N.build([option("o1", "2026-03-02T10:00", "-80")], {}, gross=True).get("has_expiry")
        is False
    )


# ---------- the page ----------


def _page(engine, monkeypatch, record: list[mx.Trip] | None, name: str) -> str:
    client = sign_up(TestClient(create_app()), engine, name, name.lower().replace("-", ""))
    client.post(
        "/upload/demo", data={"csrf_token": CSRF.search(client.get("/upload").text).group(1)}
    )
    if record is not None:
        real = loader.load_for
        monkeypatch.setattr(
            loader, "load_for", lambda sess, trader: (record, real(sess, trader)[1])
        )
    r = client.get("/numbers")
    assert r.status_code == 200
    return r.text


@pytest.fixture()
def stocks_page(engine, monkeypatch) -> str:
    return _page(engine, monkeypatch, STOCKS, "X-1")


@pytest.fixture()
def options_page(engine, monkeypatch) -> str:
    return _page(engine, monkeypatch, None, "X-2")


def test_a_stocks_only_page_draws_no_expiry_heading_sentence_or_table(stocks_page):
    text = plain(stocks_page)
    assert HEADING not in text
    assert SENTENCE not in text
    assert "no contract expiry in the file" not in text
    assert 'id="expiry-title"' not in stocks_page
    assert 'aria-labelledby="expiry-title"' not in stocks_page


def test_a_stocks_only_page_still_draws_its_books(stocks_page):
    # Only the expiry section goes: the book table after it is still there.
    assert "By book" in plain(stocks_page)
    assert 'aria-labelledby="books-title"' in stocks_page


def test_an_options_page_draws_the_section_as_before(options_page):
    text = plain(options_page)
    assert HEADING in text
    assert SENTENCE in text
    assert 'aria-labelledby="expiry-title"' in options_page
    assert text.index(HEADING) < text.index(SENTENCE) < text.index("By book")
