"""TICKET-1225: "Last 20 trading days", a Period choice, and the card on Your numbers that sets
those days beside the days before them.

The gate (approved 18 Dec 2026, comment 18402): the window is the last 20 days on which he traded,
counted back from his latest trade; every page follows it and says its dates; the card has five
rows, two bars each, no verdict, "too few" under a figure's minimum, and neither choice nor card
for a file of 20 trading days or fewer; each card figure is the report's figure under that period.

The fixture is worked from the gate, never from program output. 22 trading days, 2 to 23 Feb 2026,
one trade a day (an option trip, each a different day):

  before the window (the first two days, 2 and 3 Feb):  +100, -50
  the window (4 to 23 Feb, 20 days):  12 winners of +10 and 8 losers of -5

  trades a day      before: 2 trades over 2 days = 1.0       window: 20 over 20 = 1.0
  made money        before: 1 win, 1 loss = 50 of 100        window: 12 of 20 = 60 of 100
  average winner    before: 100                              window: 120 / 12 = 10
  average loser     before: 50 (printed -50)                 window: 40 / 8 = 5 (printed -5)
  net per trade     before: (100 - 50) / 2 = 25              window: (120 - 40) / 20 = 4

The minimum is lowered to 2 for the figures (a card needs 30 trades a side on a real record); at
the real minimum every figure on both sides is "too few".
"""

from __future__ import annotations

import re
from datetime import date, timedelta
from decimal import Decimal
from urllib.parse import urlencode

import pytest

from services.production.api import numbers as N
from services.production.api import report_filter as RF
from services.production.mirror import metrics as mx
from tests.helpers.read_again import HEADER, send, words
from tests.unit.api.test_your_numbers import trip

D = Decimal
START = date(2026, 2, 2)


def _days(n: int = 22) -> list[str]:
    return [(START + timedelta(days=i)).isoformat() for i in range(n)]


def fixture_trips() -> list[mx.Trip]:
    nets = ["100", "-50", *(["10"] * 12), *(["-5"] * 8)]
    # order within the window does not matter to any figure; winners then losers
    return [
        trip(f"t{i}", f"{d}T11:00:00", n)
        for i, (d, n) in enumerate(zip(_days(), nets, strict=True))
    ]


@pytest.fixture
def low_minimum(monkeypatch):
    monkeypatch.setattr(N, "MINIMUM", 2)
    monkeypatch.setattr(mx, "BOOK_ROW_MINIMUM", 2)


def cells(card: dict, label: str) -> dict:
    row = next(r for r in card["rows"] if r["label"] == label)
    return {c["side"]: c for c in row["cells"]}


# ---- gate 1: which days fall in the window ----


def test_the_window_is_the_last_20_days_he_traded_counted_back_from_his_latest_trade():
    trips = fixture_trips()
    days = RF.recent_days(trips)
    assert len(days) == 20
    assert min(days) == "2026-02-04" and max(days) == "2026-02-23"
    assert "2026-02-03" not in days and "2026-02-02" not in days


def test_a_day_with_many_trades_is_one_day_and_a_gap_in_the_calendar_is_not_a_day():
    """21 trading days over 40 calendar days: three trades on the first day, none in between."""
    first = [trip(f"a{i}", f"2026-01-05T1{i}:00:00", "1") for i in range(3)]
    rest = [trip(f"b{i}", f"2026-02-{i + 1:02d}T11:00:00", "1") for i in range(20)]
    trips = first + rest
    assert RF.has_window(trips)
    assert RF.recent_days(trips) == {f"2026-02-{i + 1:02d}" for i in range(20)}
    assert len(RF.apply(trips, RF.ReportFilter(RF.LAST20), None)) == 20  # not 23


def test_the_choice_and_its_card_need_more_than_20_trading_days():
    twenty = fixture_trips()[2:]  # exactly 20 days
    assert not RF.has_window(twenty)
    assert RF.valid(RF.ReportFilter(RF.LAST20), twenty, None).period == RF.ALL
    bar = RF.bar(RF.ReportFilter(), twenty, None, "/numbers")
    assert RF.LAST20_WORDS not in [p["label"] for p in bar["periods"]]
    assert N.window_card(twenty, None) is None
    full = fixture_trips()
    assert RF.valid(RF.ReportFilter(RF.LAST20), full, None).period == RF.LAST20
    bar = RF.bar(RF.ReportFilter(), full, None, "/numbers")
    assert "Last 20 trading days" in [p["label"] for p in bar["periods"]]


def test_the_window_follows_the_filter_and_says_its_dates():
    trips = fixture_trips()
    f = RF.ReportFilter(RF.LAST20)
    assert len(RF.apply(trips, f, None)) == 20
    bar = RF.bar(f, trips, None, "/numbers")
    assert bar["words"] == "Showing your last 20 trading days, 04 Feb 2026 to 23 Feb 2026."
    assert RF.printed_total(trips, f) is None and RF.printed_rows(trips, f) is None


def test_a_stale_choice_on_a_short_file_says_so_and_shows_everything():
    short = fixture_trips()[2:]
    asked = RF.ReportFilter(RF.LAST20)
    chosen = RF.valid(asked, short, None)
    assert RF.dropped(asked, chosen) == (
        "Your file holds 20 trading days or fewer, so this shows everything."
    )


# ---- gate 2 and 3: the card ----


def test_each_row_holds_both_figures_worked_by_hand(low_minimum):
    card = N.window_card(fixture_trips(), None)
    assert [r["label"] for r in card["rows"]] == [
        "Trades a day",
        "Made money",
        "Average winner",
        "Average loser",
        "Net per trade",
    ]
    expect = {
        "Trades a day": (D("1.0"), D("1.0")),
        "Made money": (D("60"), D("50")),
        "Average winner": (D("10"), D("100")),
        "Average loser": (D("-5"), D("-50")),
        "Net per trade": (D("4"), D("25")),
    }
    for label, (recent, before) in expect.items():
        got = cells(card, label)
        assert got["Last 20 trading days"]["value"] == recent, label
        assert got["Days before"]["value"] == before, label


def test_each_row_is_on_its_own_scale_and_colour_belongs_to_rupees_alone(low_minimum):
    card = N.window_card(fixture_trips(), None)
    winner = cells(card, "Average winner")  # 10 against 100: the larger fills the bar
    assert winner["Days before"]["width"] == D("100.0")
    assert winner["Last 20 trading days"]["width"] == D("10.0")
    rate = cells(card, "Made money")  # 60 against 50
    assert rate["Last 20 trading days"]["width"] == D("100.0")
    assert rate["Days before"]["width"] == D("83.3")
    for label in ("Trades a day", "Made money"):
        assert {c["tone"] for c in cells(card, label).values()} == {"ink"}
    assert cells(card, "Average winner")["Days before"]["tone"] == "gain"
    assert cells(card, "Average loser")["Days before"]["tone"] == "loss"


def test_a_side_under_the_minimum_is_too_few_and_draws_no_bar():
    card = N.window_card(fixture_trips(), None)  # the real minimum: 30 trades a side
    for row in card["rows"]:
        for c in row["cells"]:
            assert c["value"] is None and c["width"] == 0 and c["href"] is None, row["label"]


def test_one_side_too_few_leaves_the_other_with_its_figure(monkeypatch):
    monkeypatch.setattr(N, "MINIMUM", 10)
    monkeypatch.setattr(mx, "BOOK_ROW_MINIMUM", 10)
    got = cells(N.window_card(fixture_trips(), None), "Net per trade")
    assert got["Days before"]["value"] is None  # 2 trades
    assert got["Last 20 trading days"]["value"] == D("4")  # 20 trades


def test_the_card_follows_the_book_but_not_the_period(low_minimum):
    trips = fixture_trips()
    other = [trip("x1", "2026-02-10T12:00:00", "7", symbol="BANKNIFTY")]
    book = mx.trade_book(trips[0])
    only = N.window_card(trips + other, book)
    assert cells(only, "Net per trade")["Last 20 trading days"]["value"] == D("4")
    every = N.window_card(trips + other, None)
    assert cells(every, "Net per trade")["Last 20 trading days"]["value"] == D("87") / 21


# ---- gate 4: each figure equals the report's figure under that period ----


def test_each_card_figure_is_the_reports_figure_under_that_period(low_minimum):
    trips = fixture_trips()
    card = N.window_card(trips, None)
    under = RF.apply(trips, RF.ReportFilter(RF.LAST20), None)
    tiles = N.build(under, {}, gross=False)["tiles"]
    got = {
        k: c["Last 20 trading days"]["value"]
        for k, c in ((r["label"], {x["side"]: x for x in r["cells"]}) for r in card["rows"])
    }
    assert got["Average winner"] == tiles["winner"]["value"]
    assert got["Average loser"] == tiles["loser"]["value"]
    assert got["Trades a day"] == tiles["per_day"]["value"]
    assert got["Made money"] == mx.strike_rate(under).rate_percent
    assert got["Net per trade"] == sum((t.net for t in under), D(0)) / len(under)
    rest = [t for t in trips if t not in under]
    assert (
        cells(card, "Average winner")["Days before"]["value"]
        == N.build(rest, {}, gross=False)["tiles"]["winner"]["value"]
    )


# ---- every number opens its trades ----


def test_every_figure_opens_the_trades_it_counts(low_minimum):
    card = N.window_card(fixture_trips(), "NIFTY options")
    for row in card["rows"]:
        for c in row["cells"]:
            assert c["href"].startswith("/mirror/filter?")
    winners = cells(card, "Average winner")["Days before"]["href"]
    assert "window%3Dbefore" in winners and "result%3Dwinners" in winners
    assert "book=NIFTY+options" in winners and "period=all" in winners


# ---- the pages ----


def _widget(day: str, time: str, side: str, price: str) -> str:
    return (
        f"{day},{time},WIDGETOIL 19 NOV 5000 CALL,{side},INTRADAY,MCX,Commodity,100,{price},"
        f"{D(price) * 100:.2f},Traded"
    )


def long_file(n: int = 22) -> bytes:
    """n weekdays from 20 Oct 2025, one WIDGETOIL option bought at 10 and sold at 12 on each."""
    day, rows = date(2025, 10, 20), [HEADER]
    while len(rows) <= n * 2:
        if day.weekday() < 5:
            rows += [
                _widget(day.isoformat(), "11:00:00", "BUY", "10.00"),
                _widget(day.isoformat(), "11:30:00", "SELL", "12.00"),
            ]
        day += timedelta(days=1)
    return ("\n".join(rows) + "\n").encode()


def choose(client, period: str, next_: str = "/numbers"):
    return client.get(
        "/mirror/filter?" + urlencode({"period": period, "book": "", "next": next_}),
        follow_redirects=False,
    )


def test_every_report_page_follows_the_choice_and_says_its_dates(client):
    send(client, long_file())
    assert "Last 20 trading days" in words(client.get("/numbers").text)
    choose(client, RF.LAST20)
    said = "Showing your last 20 trading days, 22 Oct 2025 to 18 Nov 2025."
    for path in ("/mirror", "/mirror/chapter/1", "/mirror/fact/worst-days", "/numbers"):
        assert said in words(client.get(path).text), path


def test_your_numbers_shows_the_card_and_says_too_few_under_the_real_minimum(client):
    send(client, long_file())
    page = client.get("/numbers").text
    said = words(page)
    assert "Your last 20 trading days, and the days before" in said
    assert said.count("Too few") >= 10  # five rows, two sides, 22 trades in all
    assert not re.search(r"numbers__vs-fill", page)  # a side with too few draws no bar
    for verdict in ("better", "worse", "improving", "declining"):
        assert verdict not in said.lower().split("your last 20 trading days, and")[1][:900]


def test_a_file_of_20_trading_days_or_fewer_has_neither_choice_nor_card(client):
    send(client, long_file(20))
    said = words(client.get("/numbers").text)
    assert "Last 20 trading days" not in said
    assert "and the days before" not in said


def test_the_trade_list_opens_either_side_of_the_window(client):
    send(client, long_file())
    before = words(client.get("/mirror/fact/risk/trades?window=before").text)
    recent = words(client.get("/mirror/fact/risk/trades?window=recent").text)
    assert "Days before" in before and "Last 20 trading days" in recent
