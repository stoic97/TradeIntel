"""A made-up Dhan record with no times, and one that mixes timed and timeless days.

Dhan's Global Transactions file gives one row per contract per trading day, every row written
at midnight: a record read from it has its days and no times. ``GLOBAL_TEXT`` is such a file:
twelve weekdays in April 2026, three contracts a day, every row bought and sold the same day,
so 36 day-level trades. Two of the three make money each day and one loses. Every name, number
and code is made up; values are kept small and round.

``MIXED_TRADE_TEXT`` is a made-up trade-level file (``TRADE_HISTORY_CSV_…``) for the first
four of those days, two round trips a day with their times. Read with ``GLOBAL_TEXT`` it makes
a joined record whose first four days come from the trade-level file (8 trades with times)
and whose other eight from Global (24 contract-days with no times): ``TIMED_TRADES`` and
``UNTIMED_DAYS`` below, counted by hand from the rows.

``FULL_TRADE_TEXT`` covers all twelve days, so read with ``GLOBAL_TEXT`` every Global row is
set aside and the record is single trades only.
"""

from __future__ import annotations

from datetime import date, timedelta

from services.production.ctr.adapters import dhan_tradebook
from services.production.ctr.intake import pipeline as pl
from tests.helpers.dhan_joined_files import global_file

DAYS = (6, 7, 8, 9, 10, 13, 14, 15, 16, 17, 20, 21)
"""Twelve weekdays of April 2026 (6 Apr was a Monday)."""

TIMED_DAYS = DAYS[:4]
"""The days the mixed record's trade-level file covers: 6 to 9 Apr."""

TIMED_TRADES = 2 * len(TIMED_DAYS)
"""Two round trips a day in the trade-level file: 2 x 4 = 8 trades with times."""

UNTIMED_DAYS = 3 * (len(DAYS) - len(TIMED_DAYS))
"""Three Global rows a day on the other 8 days: 3 x 8 = 24 contract-days with no times."""


def _global_rows() -> list[tuple[str, ...]]:
    rows: list[tuple[str, ...]] = []
    for n, d in enumerate(DAYS):
        day = f"{d:02d} Apr 2026 00:00:00"
        bill = f"7{n:02d}"
        # NIFTY 23000 CE (30 Apr), 65 units: bought 3250.00 (50.00), sold 3900.00 (60.00).
        # Gross +650.00; charges 5.00 + 0.90 + 2.00 + 0.01 + 0.09 + 2.00 = 10.00.
        rows.append(
            (
                day,
                "OPT NIFTY 30 Apr 2026 23000 CE",
                "NSE",
                bill + "1",
                "65",
                "3250.00",
                "65",
                "3900.00",
                "5.00",
                "0.90",
                "2.00",
                "0.01",
                "0.09",
                "2.00",
                "0.00",
                "640.00",
            )
        )
        # NIFTY 23100 CE (30 Apr), 65 units: bought 1950.00 (30.00), sold 2275.00 (35.00).
        # Gross +325.00; charges 10.00 as above.
        rows.append(
            (
                day,
                "OPT NIFTY 30 Apr 2026 23100 CE",
                "NSE",
                bill + "2",
                "65",
                "1950.00",
                "65",
                "2275.00",
                "5.00",
                "0.90",
                "2.00",
                "0.01",
                "0.09",
                "2.00",
                "0.00",
                "315.00",
            )
        )
        # BANKNIFTY 52000 PE (28 Apr), 30 units: bought 3000.00 (100.00), sold 2400.00 (80.00).
        # Gross -600.00; charges 10.00 as above.
        rows.append(
            (
                day,
                "OPT BANKNIFTY 28 Apr 2026 52000 PE",
                "NSE",
                bill + "3",
                "30",
                "3000.00",
                "30",
                "2400.00",
                "5.00",
                "0.90",
                "2.00",
                "0.01",
                "0.09",
                "2.00",
                "0.00",
                "-610.00",
            )
        )
    return rows  # fmt: skip


def _trade_rows(days: tuple[int, ...]) -> list[str]:
    out: list[str] = []
    for d in days:
        on = f"2026-04-{d:02d}"
        # 10:05 to 10:35, NIFTY 23000 CALL, 65 units at 50.00 then 60.00: gross +650.00.
        out += [
            f"{on},10:05:00,NIFTY 30 APR 23000 CALL,BUY,INTRADAY,NSE,Derivative,65,50.00,"
            "3250.00,Traded",
            f"{on},10:35:00,NIFTY 30 APR 23000 CALL,SELL,INTRADAY,NSE,Derivative,65,60.00,"
            "3900.00,Traded",
            # 13:10 to 14:40, BANKNIFTY 52000 PUT, 30 units at 100.00 then 80.00: -600.00.
            f"{on},13:10:00,BANKNIFTY 28 APR 52000 PUT,BUY,INTRADAY,NSE,Derivative,30,100.00,"
            "3000.00,Traded",
            f"{on},14:40:00,BANKNIFTY 28 APR 52000 PUT,SELL,INTRADAY,NSE,Derivative,30,80.00,"
            "2400.00,Traded",
        ]
    return out


GLOBAL_TEXT = pl.text_of(global_file(_global_rows()).encode())
TRADE_HEADER = ",".join(dhan_tradebook.HEADER)


def trade_text(days: tuple[int, ...]) -> str:
    """A made-up trade-level file for these days of April 2026, two round trips a day."""
    return "\n".join([TRADE_HEADER, *_trade_rows(days)]) + "\n"


MIXED_TRADE_TEXT = trade_text(TIMED_DAYS)
FULL_TRADE_TEXT = trade_text(DAYS)


# ---------- a busier Global-only record, for Start here's groups of days ----------

BUSY_DAYS = tuple(date(2026, 1, 5) + timedelta(days=7 * (n // 5) + n % 5) for n in range(90))
"""Ninety weekdays from Monday 5 Jan 2026, five a week."""

BUSY_COUNTS = (1, 2, 3)
"""Contract-days on each busy day in turn: 1, 2, 3, 1, 2, 3, ... So the days fall in thirds by
their count, 30 days each, which is the page's minimum for a group's "made money" figure."""

_BUSY_STRIKES = ("23000", "23100", "23200")


def _busy_rows() -> list[tuple[str, ...]]:
    rows: list[tuple[str, ...]] = []
    for n, d in enumerate(BUSY_DAYS):
        day = d.strftime("%d %b %Y") + " 00:00:00"
        for k in range(BUSY_COUNTS[n % 3]):
            # NIFTY <strike> CE (29 Dec 2026), 65 units. The first contract of a day is bought
            # 3250.00 and sold 3900.00 (gross +650.00); the second and third are bought 3900.00
            # and sold 3250.00 (gross -650.00). Charges 10.00 a row, as GLOBAL_TEXT's.
            buy, sell = ("3250.00", "3900.00") if k == 0 else ("3900.00", "3250.00")
            rows.append(
                (
                    day,
                    f"OPT NIFTY 29 Dec 2026 {_BUSY_STRIKES[k]} CE",
                    "NSE",
                    f"9{n:02d}{k}",
                    "65",
                    buy,
                    "65",
                    sell,
                    "5.00",
                    "0.90",
                    "2.00",
                    "0.01",
                    "0.09",
                    "2.00",
                    "0.00",
                    "640.00" if k == 0 else "-660.00",
                )
            )
    return rows


BUSY_GLOBAL_TEXT = pl.text_of(global_file(_busy_rows()).encode())
"""A Global-only record of 90 days: 30 days of one contract-day (+640.00 each after charges),
30 of two (+640.00 - 660.00 = -20.00 a day) and 30 of three (-680.00 a day). 180 contract-days;
gross 30 x (650 + 0 - 650) = 0.00, charges 180 x 10.00 = 1,800.00, so the result is -1,800.00."""


# ---------- A longer record: enough trades for the pages that wait for a minimum ----------
# The record above is too small for the wins-and-losses page (30 decided trades a book), the
# picture of ten days (ten days with different results) and the money page's two medians: those
# pages showed nothing, so a walk on it could not see what they print. This one has twenty
# weekdays, two NIFTY rows a day, all in one book: 40 day-level trades with no times.

LONG_DAYS = (
    *((4, d) for d in (6, 7, 8, 9, 10, 13, 14, 15, 16, 17, 20, 21, 22, 23, 24, 27, 28, 29, 30)),
    (5, 4),
)
"""Twenty weekdays from 6 Apr to 4 May 2026, as (month, day)."""

LONG_TRADES = 2 * len(LONG_DAYS)
"""A winner and a loser a day: 2 x 20 = 40 contract-days, every one at midnight."""

LONG_MONTHS = {4: "Apr", 5: "May"}


def _long_rows() -> list[tuple[str, ...]]:
    rows: list[tuple[str, ...]] = []
    for n, (month, d) in enumerate(LONG_DAYS):
        day = f"{d:02d} {LONG_MONTHS[month]} 2026 00:00:00"
        bill = f"8{n:02d}"
        # Day n's winner: NIFTY 23000 CE (28 May), 65 units bought at 50.00 and sold at
        # 50.00 + (n + 1). Gross 65 x (n + 1); charges 10.00, as the rows above.
        up = n + 1
        rows.append(
            (
                day,
                "OPT NIFTY 28 May 2026 23000 CE",
                "NSE",
                bill + "1",
                "65",
                "3250.00",
                "65",
                f"{65 * (50 + up)}.00",
                "5.00",
                "0.90",
                "2.00",
                "0.01",
                "0.09",
                "2.00",
                "0.00",
                f"{65 * up - 10}.00",
            )
        )
        # Day n's loser: NIFTY 23100 CE (28 May), 65 units bought at 60.00 and sold at 60.00
        # less 5, 8, 11, 14 or 17 (n mod 5). Gross -65 x that: -325 to -1105; with charges 10.00
        # every fifth day's loser (-1115) is past the biggest-losers line (1000).
        down = 5 + 3 * (n % 5)
        rows.append(
            (
                day,
                "OPT NIFTY 28 May 2026 23100 CE",
                "NSE",
                bill + "2",
                "65",
                "3900.00",
                "65",
                f"{65 * (60 - down)}.00",
                "5.00",
                "0.90",
                "2.00",
                "0.01",
                "0.09",
                "2.00",
                "0.00",
                f"-{65 * down + 10}.00",
            )
        )
    return rows  # fmt: skip


LONG_GLOBAL_TEXT = pl.text_of(global_file(_long_rows()).encode())
