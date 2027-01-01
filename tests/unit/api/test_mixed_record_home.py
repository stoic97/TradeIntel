"""On a mixed record, Home counts the timed days and says how many contract-days it leaves out.

Found on staging on 29 Dec 2026: a fresh account with a Dhan Global Transactions file (one line
per contract per day, no times) and a Trade History file (single trades with their times) had a
Home with no "Know your numbers" and no "Recently": Home left both off whenever any day lacked
single trades. Read together, the two files make a record whose timed days give single trades,
and those are what the two sections count, saying the contract-days they leave out in the
ID strip's words. The money figures (the result and charges behind the money line) still count
every closed trade.

The records are made up (tests/helpers/timeless_record.py); every figure was worked by hand from
their rows before the code was run:

[M] ``MIXED_TRADE_TEXT`` + ``GLOBAL_TEXT``: 6 to 9 Apr 2026 from the trade-level file, two round
    trips a day with their times (8 trades: 4 NIFTY 23000 CALL winners, 4 BANKNIFTY 52000 PUT
    losers); 13 to 21 Apr from Global, 3 rows a day (24 contract-days with no times).
      Total trades     the 8 timed trades
      Trading days     the 4 timed days
      Best trade       a NIFTY 23000 CALL, on one of 6 to 9 Apr
      Worst trade      a BANKNIFTY 52000 PUT, on one of 6 to 9 Apr
      left out         24 contract-days with no times
      last session     Thu 09 Apr, the latest timed day (21 Apr is a Global day)
      the result       every closed trade, timed or not: the KPI at Home's top, to the rupee

[F] ``FULL_TRADE_TEXT`` + ``GLOBAL_TEXT``: the trade-level file covers all twelve days, so every
    Global row is set aside: 24 trades with times, nothing left out.
"""

from __future__ import annotations

import re

import pytest

from tests.helpers import timeless_record as TR
from tests.helpers.form_token import token_for
from tests.helpers.read_again import words
from tests.helpers.upload import upload_client

LEFT_OUT = f"{TR.UNTIMED_DAYS} contract-days with no times are left out."
TIMED_DAY = re.compile(r"/mirror/day/2026-04-0[6-9]$")


def _upload(engine, files: list[tuple[str, str]]):
    client = upload_client(engine)
    response = client.post(
        "/upload",
        data={"csrf_token": token_for(client), "broker": "dhan"},
        files=[("file", (name, body.encode(), "text/csv")) for name, body in files],
        follow_redirects=False,
    )
    assert response.status_code == 303, response.text[:400]
    return client


@pytest.fixture()
def mixed(engine):
    return _upload(
        engine,
        [("TRADE_HISTORY_CSV_made_up.csv", TR.MIXED_TRADE_TEXT), ("global.csv", TR.GLOBAL_TEXT)],
    )


@pytest.fixture()
def full(engine):
    return _upload(
        engine,
        [("TRADE_HISTORY_CSV_made_up.csv", TR.FULL_TRADE_TEXT), ("global.csv", TR.GLOBAL_TEXT)],
    )


def _numbers(html: str) -> str:
    start = html.index('<section class="card hs-sec hs-numbers')
    return html[start : html.index("</section>", start)]


def _recently(html: str) -> str:
    """The Recently row, up to the next section of Home that draws figures."""
    start = html.index('<div class="hn hn-recent">')
    ends = [
        html.find(at, start)
        for at in (
            '<section class="card hs-sec hs-numbers',
            '<section class="card hs-sec hn"',
            "hm-hab",
            "</main>",
        )
    ]
    return html[start : min(e for e in ends if e != -1)]


def _tile(section: str, label: str) -> tuple[str | None, str]:
    """A tile's link (None when it opens nothing) and its words, by its label."""
    for found in re.finditer(
        r'<(a|div) class="hs-cell[^"]*"(?: href="([^"]*)")?>(.*?)</\1>', section, re.S
    ):
        said = words(found[3])
        if said.startswith(label):
            return found[2], said
    raise AssertionError(f"no {label} tile")


def _kpi_net(html: str) -> str:
    found = re.search(
        r'<a class="hs-kpi hs-kpi--net".*?<span class="hs-kpi__fig[^"]*">([^<]+)<', html, re.S
    )
    assert found is not None
    return words(found[1])


# ---------- gate 1: the two sections, counting the timed trades ----------


def test_a_mixed_record_s_home_shows_know_your_numbers_and_recently(mixed):
    html = mixed.get("/").text
    assert 'id="hs-numbers"' in html
    assert "Know your numbers" in html
    assert 'id="hs-sess"' in html  # Your last session, Recently's first card


def test_know_your_numbers_counts_the_timed_trades_and_days(mixed):
    section = _numbers(mixed.get("/").text)
    assert _tile(section, "Total trades")[1] == f"Total trades {TR.TIMED_TRADES}"  # [M]
    assert _tile(section, "Trading days")[1] == f"Trading days {len(TR.TIMED_DAYS)}"  # [M]


def test_the_best_and_worst_trade_are_single_trades_on_the_timed_days(mixed):
    section = _numbers(mixed.get("/").text)
    best_href, best = _tile(section, "Best trade")
    worst_href, worst = _tile(section, "Worst trade")
    assert TIMED_DAY.search(best_href), best_href
    assert "NIFTY" in best and "BANKNIFTY" not in best, best
    assert TIMED_DAY.search(worst_href), worst_href
    assert "BANKNIFTY" in worst, worst


def test_know_your_numbers_says_how_many_contract_days_it_leaves_out(mixed):
    assert LEFT_OUT in words(_numbers(mixed.get("/").text))


def test_your_last_session_is_the_latest_timed_day(mixed):
    recent = _recently(mixed.get("/").text)
    assert 'href="/mirror/day/2026-04-09"' in recent  # [M], not 21 Apr's Global rows
    assert "Thu 09 Apr" in words(recent)


def test_recently_says_how_many_contract_days_it_leaves_out(mixed):
    assert LEFT_OUT in words(_recently(mixed.get("/").text))


# ---------- gate 3: the money figures count every closed trade ----------


def test_the_money_line_s_result_is_home_s_kpi_over_every_trade(mixed):
    # Know your numbers has no Net P&L tile since TICKET-1506: its one line says the result.
    html = mixed.get("/").text
    line = re.search(r'<a class="hs-spot[^"]*" href="/mirror#money">(.*?)</a>', html, re.S)
    assert line is not None
    result = re.search(r"of your ([−+]?₹[\d,]+) result", words(line[1]))
    assert result is not None and result[1] == _kpi_net(html), (words(line[1]), _kpi_net(html))


def test_the_money_line_still_reads_every_trade_s_charges(mixed):
    html = mixed.get("/").text
    line = re.search(r'<a class="hs-spot[^"]*" href="/mirror#money">(.*?)</a>', html, re.S)
    assert line is not None
    # 8 Global days x 3 rows x 10.00 of Dhan's own charges are in it: ₹240 at least.
    took = re.search(r"Charges took ₹([\d,]+) of your", words(line[1]))
    assert took is not None and int(took[1].replace(",", "")) >= 240, words(line[1])


# ---------- gate 2: a fully timed record is unchanged ----------


def test_a_fully_timed_record_counts_every_trade_and_leaves_nothing_out(full):
    html = full.get("/").text
    section = _numbers(html)
    assert _tile(section, "Total trades")[1] == f"Total trades {2 * len(TR.DAYS)}"  # [F]
    assert "with no times" not in words(section)
    assert "with no times" not in words(_recently(html))
