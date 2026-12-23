"""TICKET-1139: "your usual" is one size on every page.

The tester's export: the Journal day page said "Your usual is about 1.5 lots" while Home and
Your process said "at your usual size, 1 lot". Both read his whole record, option trades only
(the same set of trades), but the Journal took the mean of their lots and Your process the
lower middle. The usual is now the lower middle everywhere (``mx.usual_lots``), a size he
traded, and every page writes it through one function (``formatting.usual_size``).

The made-up record, worked by hand from the definition:

  14 Oct: 1 lot, lost; 1 lot, lost; 2 lots, lost.
  15 Oct: 1, 1, 1, 1 and 2 lots, each a small win.

  Lots, in order: 1 1 1 1 1 1 2 2 (eight option trades). The mean is 10 / 8 = 1.25, which
  the Journal used to write as 1.3. The lower middle of eight is the fourth: 1.
  So the usual is 1 lot: Home, Your process and the Journal's size sentence all print 1.

  The Journal's size sentence for 14 Oct: went from 1 lot to 2 after 2 losses.
"""

from __future__ import annotations

import re
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from services.production.api import formatting
from services.production.api.app import create_app
from services.production.db import models as m
from services.production.db.session import make_session
from services.production.mirror import metrics as mx
from tests.helpers.upload import sign_up, upload

HEADER = (
    "Date,Time,Name,Buy/Sell,Order,Exchange,Segment,Quantity/Lot,Trade Price,Trade Value,Status"
)
NAME = "WIDGETOIL 19 NOV 5000 CALL"


def _fill(day: str, at: str, side: str, qty: int, price: str) -> str:
    value = Decimal(price) * qty
    return f"{day},{at},{NAME},{side},INTRADAY,MCX,Commodity,{qty},{price},{value:.2f},Traded"


def _round_trip(day: str, hour: int, lots: int, buy: str, sell: str) -> list[str]:
    qty = 100 * lots  # WIDGETOIL is 100 to a lot
    return [
        _fill(day, f"{hour:02d}:10:00", "BUY", qty, buy),
        _fill(day, f"{hour:02d}:40:00", "SELL", qty, sell),
    ]


def record_csv() -> bytes:
    rows = [HEADER]
    for hour, lots in ((9, 1), (10, 1), (11, 2)):  # 14 Oct: three losses
        rows += _round_trip("2026-10-14", hour, lots, "52.00", "51.00")
    for hour, lots in ((9, 1), (10, 1), (11, 1), (12, 1), (13, 2)):  # 15 Oct: five wins
        rows += _round_trip("2026-10-15", hour, lots, "52.00", "52.50")
    return ("\n".join(rows) + "\n").encode()


def plain(html: str) -> str:
    return " ".join(re.sub(r"<[^>]+>", " ", html).split())


@pytest.fixture()
def trader(engine):
    client = sign_up(TestClient(create_app()), engine, "U-9", "usualeverywhere")
    upload(client, content=record_csv())
    client.engine = engine
    return client


def journal_says(client) -> str:
    with make_session(client.engine) as sess:
        jid = sess.scalars(
            select(m.Journal.id).where(
                m.Journal.period_start == "2026-10-14", m.Journal.period_end == "2026-10-14"
            )
        ).one()
    page = plain(client.get(f"/journals/{jid}?then=day").text)  # with the day's result (1390)
    assert "went from 1 lot to 2 after 2 losses" in page, page
    return re.search(r"Your usual is about (\d+(?:\.\d+)?) lots?\.", page).group(1)


def usual_on(client, path: str) -> set[str]:
    return set(
        re.findall(
            r"at your usual size, (\d+(?:\.\d+)?) lots?",
            plain(client.get(path).text),
            re.IGNORECASE,
        )
    )


def home_usual(client) -> set[str]:
    """TICKET-1364: Home says the usual in its ID strip ("1 lot · usual size") and Your process's
    Size row ("Usual 1 lot"); the old process preview's sentence left Home."""
    page = plain(client.get("/").text)
    return set(re.findall(r"(\d+(?:\.\d+)?) lots? usual size", page)) | set(
        re.findall(r"Usual (\d+(?:\.\d+)?) lots?", page)
    )


def test_the_journal_and_home_print_one_usual_size(trader):
    journal = journal_says(trader)
    home = home_usual(trader)
    process = usual_on(trader, "/process")
    assert home == {"1"}, home
    assert process == {"1"}, process
    assert journal == "1", journal


def test_a_usual_of_one_and_a_quarter_is_one_figure_on_every_page(trader, monkeypatch):
    # Whatever the usual comes to, the pages write it through one function: 1.25 is 1.3 on each.
    monkeypatch.setattr(mx, "usual_lots", lambda trips: Decimal("1.25"), raising=False)
    assert journal_says(trader) == "1.3"
    assert home_usual(trader) == {"1.3"}


def test_one_rounding_for_a_usual_size():
    # Half up to one decimal, as a person says it; a whole result is written whole.
    write = getattr(formatting, "usual_size", None)
    assert write is not None, "no formatting.usual_size"
    assert [write(Decimal("1.25")), write(1), write(Decimal(2)), write(Decimal("1.04"))] == [
        "1.3",
        "1",
        "2",
        "1",
    ]
