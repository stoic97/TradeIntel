"""A trade row names the trade, and a long list sits behind "See all trades" [TICKET-822].

Through a real upload. Synthetic rows, worked by hand, a unit of 100 unless it says:

  A  19 Nov 2026 09:30-09:40  bought 5000 CE at 10, sold at 12.50. Paid 1,000, made +250,
     which is +25.0% of it. Expiry day (0 days). Entry price under 50.
  B  17 Nov 2026 14:00-14:20  bought 5000 PE at 120, sold at 114. Paid 12,000, lost -600,
     which is -5.0% of it. 2 days to expiry. Entry price 100-150.
  C  15 Oct 2026 10:00-11:00  sold 5200 CE at 20, bought back at 25: -500. Paid nothing.
     35 days to expiry.
  D  14 Oct 2026 09:30:00 bought 5100 CE at 10, 15:00:00 sold at 4: -600.
     14 Oct 2026 09:30:05 sold 5000 CE at 30, 15:00:05 bought at 11: +1,900.
     One position, +1,300. A spread's cost is not a premium.
  E  03 Nov 2025 11:00-11:30  bought 5400 CE at 60, sold at 70. Paid 6,000, made +1,000,
     which is +16.7% of it. 16 days to expiry. Entry price 50-100. The only 2025 trade.
  F  20 Oct 2026 10:00 to 28 Oct 2026 10:00  10 of Widget ETF at 100, sold at 110: +100.
     Held past the day, a share, no premium.

Six trades in the record's reading: A, D, E and F made money, B and C lost.

After charges [TICKET-1111]: the rows show NET (gross - fees), whole rupees, rounded once
half away from zero.
Per trip fees = buy side (0.000418*Vb exchange + 0.000001*Vb SEBI + 0.00003*Vb stamp + 18% GST
on exchange+SEBI) + sell side (0.0005*Vs CTT + 0.000418*Vs + 0.000001*Vs + 18% GST on those two)
+ brokerage 40 + GST 7.20 (MCX options, Dhan). Vb, Vs = buy / sell value of the trip.
  A  Vb 1,000 Vs 1,250: buy 0.52442, sell 1.243025, +47.2 = 48.967445. net 250 -> 201.032555
     (shows +201; +20.1% of 1,000 paid; was +250, +25.0%).
  B  Vb 12,000 Vs 11,400: buy 6.29304, sell 11.336388, +47.2 = 64.829428. net -600 -> -664.829428
     (shows -664; -5.5% of 12,000; was -600, -5.0%).
  D  leg 5100 CE: fees 48.122188, -600 -> -648.122188 (shows -648).
     leg 5000 CE (Vb 1,100 Vs 3,000): buy 0.576862, sell 2.98326, +47.2 = 50.760122.
     1,900 -> 1,849.239878 (shows +1,849). Position 1,300 -> 1,201.117690 (shows +1,201).
"""

from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal

import pytest
from sqlalchemy import select

from services.production.api import formatting
from services.production.api import scope_facts as SF
from services.production.api import scope_map as S
from services.production.db import models as m
from services.production.db.session import make_session
from services.production.mirror import loader
from services.production.mirror import metrics as mx
from services.shared.schemas import scope_v1 as s
from tests.helpers.scope_chapters import TRIPS, trips_from
from tests.helpers.scope_facts import fact_page
from tests.helpers.trade_rows import articles, text, trade_rows_uploaded, tradebook
from tests.helpers.upload import DUPES, upload

OPENED = datetime.fromisoformat("2026-11-19T09:30:00+05:30")
CLOSED = datetime.fromisoformat("2026-11-19T09:40:00+05:30")


@pytest.fixture()
def uploaded(client, engine):
    return trade_rows_uploaded(client, engine)


def row_for(html: str, instrument: str) -> str:
    return next(a for a in articles(html) if a.startswith(instrument))


def every_trade(client, query: str = "") -> str:
    """The risk fact's list: every trade, holdings too, whichever way they are measured."""
    got = client.get(f"/mirror/fact/risk/trades{query}")
    assert got.status_code == 200
    return got.text


# ---------- The row names the trade ----------


def test_a_row_says_instrument_side_quantity_prices_and_rupees(uploaded):
    row = row_for(every_trade(uploaded), "WIDGETOIL 5000 CE")
    assert row.startswith("WIDGETOIL 5000 CE · Buy · Qty 100")
    assert "09:30 09:40" in row
    assert "10.00 → 12.50" in row
    assert "+₹201" in row  # was +₹250: net of charges, see header (A)


def test_a_row_carries_the_day_with_or_without_its_year(uploaded):
    row = row_for(every_trade(uploaded), "WIDGETOIL 5000 CE")
    assert formatting.day("2026-11-19") in row


def test_a_bought_option_shows_what_was_paid_and_the_result_against_it(uploaded):
    page = every_trade(uploaded)
    winner = row_for(page, "WIDGETOIL 5000 CE")
    # was +25.0% / -5.0% gross; net 201.03/1,000 and -664.83/12,000, see header (A), (B)
    assert "Paid ₹1,000" in winner and "+20.1% of premium" in winner
    loser = row_for(page, "WIDGETOIL 5000 PE")
    assert "Paid ₹12,000" in loser and "−5.5% of premium" in loser


def test_a_sold_option_paid_no_premium(uploaded):
    row = row_for(every_trade(uploaded), "WIDGETOIL 5200 CE")
    assert row.startswith("WIDGETOIL 5200 CE · Sell · Qty 100")
    assert "20.00 → 25.00" in row
    assert "Paid" not in row and "premium" not in row


def test_a_spread_is_one_row_with_its_legs(uploaded):
    page = every_trade(uploaded)
    assert len(articles(page)) == 6  # seven legs would be seven rows
    row = row_for(page, "WIDGETOIL · 2 legs")
    # was +1,300 / -600 / +1,900 gross; net of charges, see header (D)
    assert "+₹1,201" in row
    assert "Bought 5100 CE −₹648" in row and "Qty 100 · 10.00 → 4.00" in row
    assert "Sold 5000 CE +₹1,849" in row and "Qty 100 · 30.00 → 11.00" in row
    assert "Paid" not in row  # a spread's cost is not a premium


def test_a_share_shows_side_quantity_and_prices_with_no_strike_or_premium(uploaded):
    row = row_for(every_trade(uploaded), "Widget ETF")
    assert row.startswith("Widget ETF · Buy · Qty 10")
    assert "100.00 → 110.00" in row
    assert "Paid" not in row


def test_a_row_with_no_detail_still_names_its_instrument():
    """A trip with no legs on record (the contract fixture) falls back to the symbol."""
    got = S.trade(trips_from([100])[0], 1)
    assert got["instrument"] == "WIDGETOIL"
    assert got["side"] is None and got["paid"] is None


def test_the_internal_trade_number_is_not_on_the_page(uploaded):
    page = every_trade(uploaded)
    assert not re.search(r"Trade \d+", text(page))


def test_the_unexplained_bar_is_gone(uploaded):
    assert "trade__strip" not in every_trade(uploaded)


def test_a_share_is_named_by_its_symbol():
    line = mx.TradeLine(
        symbol="Widget ETF",
        segment="EQ",
        side="Buy",
        quantity=10,
        entry_price=Decimal(100),
        exit_price=Decimal(110),
        net=Decimal(100),
    )
    assert line.instrument == "Widget ETF"


def test_the_percent_is_worked_from_the_premium():
    line = mx.TradeLine(
        symbol="WIDGETOIL",
        segment="OPT",
        side="Buy",
        quantity=100,
        entry_price=Decimal("10.00"),
        exit_price=Decimal("12.50"),
        net=Decimal(250),
        strike=Decimal("5000.00"),
        option_type="CE",
    )
    assert line.instrument == "WIDGETOIL 5000 CE"
    trip = mx.Trip(
        "t",
        "WIDGETOIL",
        "2026-11-19",
        OPENED,
        CLOSED,
        600,
        Decimal(250),
        1,
        s.RiskUnitSourceV1.PREMIUM_PAID,
        lines=(line,),
        premium=Decimal(1000),
    )
    assert trip.result_percent == Decimal("25.0")
    bare = mx.Trip(
        "t",
        "WIDGETOIL",
        "2026-11-19",
        OPENED,
        CLOSED,
        600,
        Decimal(250),
        1,
        s.RiskUnitSourceV1.UNAVAILABLE,
        lines=(line,),
    )
    assert bare.result_percent is None


# ---------- How the new figures are written ----------


@pytest.mark.parametrize(
    ("value", "want"),
    [(Decimal(10), "10.00"), (Decimal("135.204"), "135.20"), (Decimal("2345.5"), "2,345.50")],
)
def test_a_price_is_written_with_its_paise(value, want):
    assert formatting.price(value) == want


@pytest.mark.parametrize(
    ("value", "want"),
    [(Decimal("25.0"), "+25.0%"), (Decimal("-5.0"), "−5.0%"), (Decimal("0.0"), "0.0%")],
)
def test_a_result_against_premium_carries_its_sign(value, want):
    assert formatting.signed_percent(value) == want


@pytest.mark.parametrize(
    ("value", "want"),
    [
        (Decimal("0.40"), "+₹0.40"),  # under half: ₹0 as a rupee, so its paise are kept
        (Decimal("-0.40"), "−₹0.40"),
        (Decimal("250.75"), "+₹251"),  # past half: the nearer rupee
        (Decimal(0), "₹0"),
    ],
)
def test_a_result_under_a_rupee_on_one_trade_keeps_its_paise(value, want):
    assert formatting.rupees_on_a_trade(value) == want


# ---------- Long lists sit behind the link ----------


def test_a_long_list_is_not_on_the_fact_page():
    behind = S.trades_behind("math", SF.record_context(TRIPS))
    assert len(behind) > S.INLINE_TRADES
    page = fact_page("math")
    assert '<article class="trade">' not in page
    assert 'href="/mirror/fact/math/trades"' in page
    assert "See all trades" in page


def test_the_fact_page_still_says_how_many_trades_are_behind_it():
    page = fact_page("math")
    caption = re.search(r'<p class="evidence__caption">(.*?)</p>', page, re.DOTALL)[1]
    assert text(caption).endswith(f"{len(TRIPS)} trades.")


def test_a_short_list_stays_on_the_fact_page_with_no_link():
    trips = trips_from([100, -50, 25])
    page = fact_page("math", trips=trips)
    assert page.count('<article class="trade">') == 3
    assert "See all trades" not in page


def test_a_list_of_exactly_the_limit_stays_on_the_page():
    trips = trips_from([100] * S.INLINE_TRADES)
    assert fact_page("math", trips=trips).count('<article class="trade">') == S.INLINE_TRADES
    over = trips_from([100] * (S.INLINE_TRADES + 1))
    assert '<article class="trade">' not in fact_page("math", trips=over)


def test_every_trade_behind_a_long_fact_is_reachable_through_the_link(client, engine):
    """Handoff: every trade, never a sample. The link takes nothing away."""
    contract = "WIDGETOIL 19 NOV 5000 CALL"
    tail = "INTRADAY,MCX,Commodity,100"
    many = tuple(
        line
        for i in range(S.INLINE_TRADES + 1)
        for line in (
            f"2026-09-{(i % 28) + 1:02d},10:{i:02d}:00,{contract},BUY,{tail},10.00,1000.00,Traded",
            f"2026-09-{(i % 28) + 1:02d},10:{i:02d}:30,{contract},SELL,{tail},11.00,1100.00,Traded",
        )
    )
    assert upload(client, content=tradebook(many)).status_code == 303
    fact = client.get("/mirror/fact/risk").text
    assert '<article class="trade">' not in fact
    assert 'href="/mirror/fact/risk/trades"' in fact
    assert len(articles(every_trade(client))) == S.INLINE_TRADES + 1 + 6


# ---------- The list's route ----------


@pytest.mark.parametrize("key", ["unread", "not-told", "nothing-here"])
def test_only_a_fact_with_trades_has_a_list(uploaded, key):
    assert uploaded.get(f"/mirror/fact/{key}/trades").status_code == 404


def test_the_list_is_signed_in_only(engine):
    from fastapi.testclient import TestClient

    from services.production.api.app import create_app

    anonymous = TestClient(create_app())
    got = anonymous.get("/mirror/fact/math/trades", follow_redirects=False)
    assert got.status_code == 303 and got.headers["location"] == "/login"


def test_the_list_says_which_fact_it_belongs_to_and_goes_back_to_it(uploaded):
    page = every_trade(uploaded)
    assert "The trades behind this" in page
    assert 'href="/mirror/fact/risk"' in page
    assert "Trades with a risk figure" in page


def test_the_list_says_its_figures_are_gross_as_the_fact_page_does(uploaded):
    # The import has calculated charges, so the figures are net and the gross sentence is absent.
    assert "every rupee figure below is gross" not in every_trade(uploaded)


# ---------- The filters ----------

NAMES = ("5000 CE", "5000 PE", "5200 CE", "2 legs", "5400 CE", "ETF")


@pytest.mark.parametrize(
    ("query", "want"),
    [
        ("", {"5000 CE", "5000 PE", "5200 CE", "2 legs", "5400 CE", "ETF"}),
        ("?book=Crude+options", None),
        ("?book=WIDGETOIL+options", {"5000 CE", "5000 PE", "5200 CE", "2 legs", "5400 CE"}),
        ("?book=Stocks+and+ETFs", {"ETF"}),
        ("?result=winners", {"5000 CE", "2 legs", "5400 CE", "ETF"}),
        ("?result=losers", {"5000 PE", "5200 CE"}),
        ("?price=under-50", {"5000 CE", "5200 CE"}),  # C was opened at 20, by selling
        ("?price=50-100", {"5400 CE"}),
        ("?price=100-150", {"5000 PE"}),
        ("?dte=expiry-day", {"5000 CE"}),
        ("?dte=1-3", {"5000 PE"}),
        ("?dte=8-plus", {"5200 CE", "2 legs", "5400 CE"}),
        ("?hour=14", {"5000 PE"}),
        ("?hour=9", {"5000 CE", "2 legs"}),
        ("?year=2025", {"5400 CE"}),
        ("?year=2026&result=losers&hour=14", {"5000 PE"}),
    ],
)
def test_each_filter_narrows_the_list(uploaded, query, want):
    rows = articles(every_trade(uploaded, query))
    if want is None:  # a book this history doesn't have is ignored, not an empty page
        assert len(rows) == 6
        return
    names = {next(n for n in NAMES if n in row[:24]) for row in rows}
    assert names == want


def test_a_sold_option_is_in_the_price_band_of_what_it_was_sold_at(uploaded):
    """Entry price is the price the trade was opened at, bought or sold."""
    names = articles(every_trade(uploaded, "?price=under-50"))
    assert any(n.startswith("WIDGETOIL 5200 CE") for n in names)


def test_a_share_is_in_no_entry_price_band(uploaded):
    """A share's price says nothing about an option's: the bands are for options."""
    for band in ("under-50", "50-100", "100-150"):  # the bands this history has
        assert not any(
            n.startswith("Widget ETF") for n in articles(every_trade(uploaded, f"?price={band}"))
        )


def test_a_spread_is_in_no_entry_price_band(uploaded):
    """Its legs have a price each; the position has none."""
    for band in ("under-50", "50-100", "100-150"):  # the bands this history has
        assert not any("2 legs" in n for n in articles(every_trade(uploaded, f"?price={band}")))


def test_an_unknown_filter_value_is_ignored_rather_than_refused(uploaded):
    for query in ("?hour=99", "?hour=noon", "?price=free", "?dte=-1", "?result=maybe", "?year=1"):
        assert len(articles(every_trade(uploaded, query))) == 6


def test_no_match_says_so_and_offers_the_way_back(uploaded):
    page = every_trade(uploaded, "?year=2025&result=losers")
    assert articles(page) == []
    assert "No trades match these filters." in page
    assert 'href="/mirror/fact/risk/trades"' in page


def test_the_count_says_how_many_of_how_many(uploaded):
    assert "1 of 6 trades." in text(every_trade(uploaded, "?year=2025"))
    assert "6 trades." in text(every_trade(uploaded))


def test_the_form_keeps_what_was_chosen(uploaded):
    page = every_trade(uploaded, "?result=losers")
    assert '<option value="losers" selected>Losers</option>' in page


def test_the_form_offers_all_six_filters_when_each_has_a_choice(uploaded):
    page = every_trade(uploaded)
    for name in ("book", "result", "price", "dte", "hour", "year"):
        assert f'name="{name}"' in page


def test_a_filter_with_nothing_to_choose_between_is_left_off(client, engine):
    header = (DUPES / "clean.csv").read_text().splitlines()[0]
    rows = [
        "2026-11-17,09:30:00,WIDGETOIL 19 NOV 5000 CALL,BUY,INTRADAY,MCX,Commodity,100,10.00,1000.00,Traded",
        "2026-11-17,09:40:00,WIDGETOIL 19 NOV 5000 CALL,SELL,INTRADAY,MCX,Commodity,100,12.00,1200.00,Traded",
    ]
    assert upload(client, content=("\n".join([header, *rows]) + "\n").encode()).status_code == 303
    page = client.get("/mirror/fact/math/trades").text
    assert 'name="year"' not in page and 'name="book"' not in page


def test_a_link_can_arrive_with_a_filter_already_chosen():
    """What the clock and Chapter 3 tickets link to."""
    assert S.see_all_href("clock", hour=18) == "/mirror/fact/clock/trades?hour=18"
    assert S.see_all_href("down", book="Crude options", year=2026) == (
        "/mirror/fact/down/trades?book=Crude+options&year=2026"
    )


# ---------- Which trades ----------


def test_a_holding_stays_out_of_the_same_day_lists(uploaded):
    for key in ("math", "clock"):
        page = uploaded.get(f"/mirror/fact/{key}/trades").text
        assert not any(a.startswith("Widget ETF") for a in articles(page)), key


def test_a_holding_is_reachable_where_the_fact_counts_it(uploaded):
    page = uploaded.get("/mirror/fact/risk/trades").text
    assert any(a.startswith("Widget ETF") for a in articles(page))


# ---------- The book ----------


@pytest.mark.parametrize(
    ("symbol", "segment", "want"),
    [
        ("CRUDEOIL", "OPT", "Crude options"),
        ("CRUDEOILM", "OPT", "Crude options"),
        ("WIDGETOIL", "OPT", "WIDGETOIL options"),
        ("Widget ETF", "EQ", "Stocks and ETFs"),
        ("WIDGETOIL", "FUT", "Futures"),
    ],
)
def test_one_definition_of_a_book(symbol, segment, want):
    line = mx.TradeLine(
        symbol=symbol,
        segment=segment,
        side="Buy",
        quantity=1,
        entry_price=Decimal(1),
        exit_price=Decimal(1),
        net=Decimal(0),
    )
    trip = mx.Trip(
        "t",
        symbol,
        "2026-11-19",
        OPENED,
        CLOSED,
        600,
        Decimal(0),
        1,
        s.RiskUnitSourceV1.UNAVAILABLE,
        is_option=segment == "OPT",
        lines=(line,),
    )
    assert mx.trade_book(trip) == want


# ---------- The expiry, with no new column ----------


def test_the_expiry_is_read_from_the_rows_already_stored(uploaded, engine):
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader)).one()
        trips, imp = loader.load_for(sess, trader)
        expiries = loader.expiries_for(sess, imp)
    first = next(t for t in trips if t.trading_day == "2026-11-19")
    assert expiries[loader.expiry_key(first.lines[0])] == date(2026, 11, 19)
    last_year = next(t for t in trips if t.trading_day == "2025-11-03")
    assert expiries[loader.expiry_key(last_year.lines[0])] == date(2025, 11, 19)
