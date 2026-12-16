"""Moved out of tests/unit/api/test_day_limit.py by TICKET-974, so that no test file imports another.

The hand-worked day-limit tradebook (Sep 2024, limit Rs 1,000) and the helpers that read /budget's
day-limit block. The worked figures are in test_day_limit's docstring.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import select

from services.production.db import models as m
from services.production.db.session import make_session
from tests.helpers.upload import DUPES

ROWS = [
    ("2024-09-10", "09:30:00", 5000, "BUY", "20.00"),
    ("2024-09-10", "10:00:00", 5000, "SELL", "5.00"),
    ("2024-09-12", "09:30:00", 5101, "BUY", "10.00"),
    ("2024-09-12", "10:00:00", 5101, "SELL", "6.00"),
    ("2024-09-12", "10:30:00", 5102, "BUY", "8.00"),
    ("2024-09-12", "11:00:00", 5102, "SELL", "1.00"),
    ("2024-09-12", "11:30:00", 5103, "BUY", "3.00"),
    ("2024-09-12", "12:00:00", 5103, "SELL", "5.00"),
    ("2024-09-12", "12:30:00", 5104, "SELL", "10.00"),
    ("2024-09-12", "13:00:00", 5104, "BUY", "14.00"),
    ("2024-09-13", "09:30:00", 5201, "BUY", "9.00"),
    ("2024-09-13", "10:00:00", 5201, "SELL", "5.00"),
    ("2024-09-13", "10:30:00", 5202, "BUY", "8.00"),
    ("2024-09-13", "11:00:00", 5202, "SELL", "2.00"),
    ("2024-09-16", "09:30:00", 5301, "BUY", "5.00"),
    ("2024-09-16", "10:00:00", 5301, "SELL", "10.00"),
    ("2024-09-17", "09:30:00", 5401, "BUY", "14.00"),
    ("2024-09-17", "10:00:00", 5401, "SELL", "2.00"),
    ("2024-09-17", "10:30:00", 5402, "BUY", "6.00"),
    ("2024-09-17", "11:00:00", 5402, "SELL", "9.00"),
    ("2024-09-18", "09:30:00", 5501, "BUY", "10.00"),
    ("2024-09-18", "10:00:00", 5501, "SELL", "5.00"),
    ("2024-09-18", "10:30:00", 5502, "BUY", "9.00"),
    ("2024-09-18", "11:00:00", 5502, "SELL", "2.00"),
    ("2024-09-18", "11:30:00", 5503, "BUY", "6.00"),
    ("2024-09-18", "12:00:00", 5503, "SELL", "3.00"),
    ("2024-09-18", "14:00:00", 5504, "BUY", "4.00"),  # never closed: an open position
]


def tradebook(rows=ROWS) -> bytes:
    header = (DUPES / "clean.csv").read_text().splitlines()[0]
    lines = [
        f"{day},{time},WIDGETOIL 19 NOV {strike} CALL,{side},INTRADAY,MCX,Commodity,100,"
        f"{price},{Decimal(price) * 100:.2f},Traded"
        for day, time, strike, side, price in rows
    ]
    return ("\n".join([header, *lines]) + "\n").encode()


def text(html: str) -> str:
    words = " ".join(re.sub(r"<[^>]+>", " ", html).replace("&#39;", "'").split())
    return re.sub(
        r" ([.,])", r"\1", words
    )  # a closing tag before a full stop is no space on the page


def section(html: str) -> str:
    """The day-limit block of /budget, as words. Missing is an empty string, which fails."""
    found = re.search(r'<section[^>]*id="day-limit".*?</section>', html, re.DOTALL)
    return text(found.group(0)) if found else ""


def declare(engine, amount: str, day: str, at: str = "03:30") -> None:
    """A declaration made on `day` at `at` UTC (default 09:00 India time, before every first
    trade in the fixture, which opens at 09:30 India time), counted from that day."""
    model = getattr(m, "DayLimitDeclaration", None)
    assert model is not None, "there is no day-limit declaration to store yet"
    year, month, dom = (int(p) for p in day.split("-"))
    hour, minute = (int(p) for p in at.split(":"))
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader)).one()
        sess.add(
            model(
                trader_id=trader.id,
                value=Decimal(amount),
                effective_from=day,
                declared_at=datetime(year, month, dom, hour, minute, tzinfo=UTC),
            )
        )
        sess.commit()
