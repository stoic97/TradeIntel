"""One record has one longest losing run, on Home, its own page and Your Journals [TICKET-1207].

The record and its hand-worked answer are in tests/helpers/one_losing_run.py. A trade that made
10 before charges and lost 10 after them sits inside the run, and two pairs of trades were
opened in the same second, written out of order. Read before charges the longest run would be 3
on 03 Mar 2026; read in the order the rows were written, a5 to b3 across two days. By the rule
it is 4 on 02 Mar 2026, a2 to a5, −₹190.
"""

from __future__ import annotations

import re
from decimal import Decimal

import pytest

from services.production.mirror import metrics as mx
from tests.helpers.one_losing_run import (
    RUN_DAY,
    RUN_IDS,
    RUN_LENGTH,
    RUN_LOST,
    RUN_STARTED,
    trips_as_written,
    write_record,
)

ONE_DAY_LABEL = f"Your longest losing run: {RUN_LENGTH} losses in a row"
NAMED = re.compile(
    r"(\d\d \w{3} \d{4}) (?:Part of your|Your) longest losing run: (\d+) losses in a row"
)


def _text(html: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html))


@pytest.fixture()
def pages(client, engine):
    write_record(engine)
    return {path: _text(client.get(path).text) for path in ("/", "/journals", "/mirror/fact/run")}


# ---------- the rule, in the one function every page reads ----------


@pytest.mark.parametrize("order", ["as written", "by entry then id", "reversed"])
def test_the_run_is_the_same_whatever_order_the_trades_arrive_in(order):
    trips = trips_as_written()
    if order == "by entry then id":
        trips = sorted(trips, key=lambda t: (t.entry_ts, t.trip_id))
    elif order == "reversed":
        trips = trips[::-1]
    run = mx.longest_losing_run(trips)
    assert (run.length, run.trip_ids, run.days) == (RUN_LENGTH, RUN_IDS, ["2026-03-02"])


@pytest.mark.parametrize("order", ["as written", "reversed"])
def test_the_costliest_run_reads_runs_by_the_same_rule(order):
    trips = trips_as_written() if order == "as written" else trips_as_written()[::-1]
    run = mx.costliest_losing_run(trips)
    assert run.trip_ids == RUN_IDS  # -190 beats b1 to b3, -120


def test_a_trade_that_won_before_charges_and_lost_after_them_is_a_loss_in_the_run():
    a4 = next(t for t in trips_as_written() if t.trip_id == "a4")
    assert (a4.gross, a4.net) == (Decimal(10), Decimal(-10))
    assert "a4" in mx.longest_losing_run(trips_as_written()).trip_ids


# ---------- the three pages, rendered ----------


def test_home_names_the_run_on_its_day(pages):
    # TICKET-1364: the days-worth-a-look list left Home (Your journals keeps it); wherever Home
    # still names a losing run, it is the same run on the same day.
    assert NAMED.findall(pages["/"]) in ([], [(RUN_DAY, str(RUN_LENGTH))])


def test_your_journals_name_the_run_on_its_day(pages):
    assert NAMED.findall(pages["/journals"]) == [(RUN_DAY, str(RUN_LENGTH))]
    assert f"{RUN_DAY} {ONE_DAY_LABEL}" in pages["/journals"]


def test_the_run_page_names_the_same_run(pages):
    run_page = pages["/mirror/fact/run"]
    # a2 opened 09:45, a5 closed 10:40: 55 minutes; -70 -60 -10 -50 = -190
    assert (
        f"{RUN_LENGTH} losses in a row, in 55 minutes: {RUN_DAY}, WIDGETOIL options, {RUN_LOST}"
        in run_page
    )
    assert f"You lost {RUN_LENGTH} in a row on {RUN_DAY}" in run_page
    assert f"This run started at {RUN_STARTED}" in run_page
    assert "03 Mar 2026" not in run_page.split("You lost")[0].split("CHAPTER 2")[-1]


def test_home_the_run_page_and_your_journals_agree(pages):
    home, journals = NAMED.findall(pages["/"]), NAMED.findall(pages["/journals"])
    run_page = re.search(
        r"You lost (\d+) in a row on (\d\d \w{3} \d{4})", pages["/mirror/fact/run"]
    )
    assert journals == [(run_page[2], run_page[1])] == [(RUN_DAY, str(RUN_LENGTH))]
    assert home in ([], journals)  # TICKET-1364: Home no longer lists the days (above)
