"""A made-up tradebook for Your week (TICKET-1451's hand-worked fixture), shared by the tests of
the week's figures and of its page, so a test file need not import a test file.

Every figure in the comments is worked by hand from the gate, not from program output.
"""

from __future__ import annotations

import dataclasses
from datetime import date, datetime

from tests.helpers.back_in_b1 import IST, trip

CHRISTMAS = date(2026, 12, 25)  # read long after the file ends


def held(tid, day, closed_day, net):
    """A position opened on ``day`` and closed on a later ``closed_day``: held past the day."""
    t = trip(tid, day, "10:00", "10:30", net)
    leave = datetime.fromisoformat(f"{closed_day}T14:00:00").replace(tzinfo=IST)
    return dataclasses.replace(
        t, exit_ts=leave, holding_seconds=int((leave - t.entry_ts).total_seconds())
    )


# --- a hand-worked file. Mondays of 2026: 05 Jan, 12, 19, 26, 02 Feb, 09, 16, 23, 02 Mar, 09,
# 16, 23, 30 Mar, 06 Apr. Same-day trades, by the week of their trading day:
# week of 05 Jan: +1000                    -> 1 trade, +1000, 1 made money (9th earlier week)
# week of 12 Jan: none                     -> skipped, not a zero
# week of 19 Jan: +100, -50                -> 2 trades, +50, 1 made money
# week of 26 Jan: -200                     -> 1 trade, -200, 0 made money
# week of 02 Feb: none                     -> skipped
# week of 09 Feb: +300, +100, -100         -> 3 trades, +300, 2 made money
# week of 16 Feb: -40, -60                 -> 2 trades, -100, 0 made money
# week of 23 Feb: +50, +50, +50, -20       -> 4 trades, +130, 3 made money
# week of 02 Mar: +20                      -> 1 trade, +20, 1 made money
# week of 09 Mar: -10, -10, +5             -> 3 trades, -15, 1 made money
# week of 16 Mar: +70, +80                 -> 2 trades, +150, 2 made money
#   and h1 -777, opened Thu 19 Mar, closed Mon 23 Mar: held, in neither week
# week of 23 Mar: +500 Mon, -100 Wed, -50 Fri -> 3 trades, +350, 1 made money: THE WEEK
#   and h2 +999, opened Tue 24 Mar, closed Thu 02 Apr: held, in no week; 1 held in this week
# week of 30 Mar: h3 +444, opened Tue 31 Mar, closed Tue 07 Apr: held, the only thing after it
# So his file's last close is 07 Apr, yet the week shown is 23 Mar: 1 position after it.
#
# The usual week, from the 8 weeks with trades before 23 Mar (16 Mar back to 19 Jan; 05 Jan is
# the 9th and is left out; 12 Jan and 02 Feb are skipped):
#   trades [2, 3, 1, 4, 2, 3, 1, 2] -> sorted 1 1 2 2 2 3 3 4, lower middle (4th) = 2
#   result [150, -15, 20, 130, -100, 300, -200, 50]
#          -> sorted -200 -100 -15 20 50 130 150 300, middle = (20 + 50) / 2 = 35
#   made   [2, 1, 1, 3, 0, 2, 0, 1] -> sorted 0 0 1 1 1 2 2 3, lower middle (4th) = 1
# Counting the empty weeks as 0 (the old way) would give a result of (0 + 20) / 2 = 10 instead.
FILE = [
    trip("j1", "2026-01-05", "09:20", "09:40", 1000),
    trip("j2", "2026-01-19", "09:20", "09:40", 100),
    trip("j3", "2026-01-21", "09:20", "09:40", -50),
    trip("j4", "2026-01-27", "09:20", "09:40", -200),
    trip("f1", "2026-02-09", "09:20", "09:40", 300),
    trip("f2", "2026-02-10", "09:20", "09:40", 100),
    trip("f3", "2026-02-13", "09:20", "09:40", -100),
    trip("f4", "2026-02-16", "09:20", "09:40", -40),
    trip("f5", "2026-02-18", "09:20", "09:40", -60),
    trip("f6", "2026-02-23", "09:20", "09:40", 50),
    trip("f7", "2026-02-24", "09:20", "09:40", 50),
    trip("f8", "2026-02-25", "09:20", "09:40", 50),
    trip("f9", "2026-02-26", "09:20", "09:40", -20),
    trip("m1", "2026-03-02", "09:20", "09:40", 20),
    trip("m2", "2026-03-09", "09:20", "09:40", -10),
    trip("m3", "2026-03-10", "09:20", "09:40", -10),
    trip("m4", "2026-03-11", "09:20", "09:40", 5),
    trip("m5", "2026-03-16", "09:20", "09:40", 70),
    trip("m6", "2026-03-17", "09:20", "09:40", 80),
    held("h1", "2026-03-19", "2026-03-23", -777),
    trip("w1", "2026-03-23", "09:20", "09:40", 500),
    held("h2", "2026-03-24", "2026-04-02", 999),
    trip("w2", "2026-03-25", "09:20", "09:40", -100),
    trip("w3", "2026-03-27", "09:20", "09:40", -50),
    held("h3", "2026-03-31", "2026-04-07", 444),
]
WEEK = date(2026, 3, 23)
