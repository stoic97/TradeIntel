"""TICKET-1313: "Your week", the week just closed beside his own usual week.

Since 1452 it opens from the Journal, not Home; its hide and its extra rows are gone.

Since 1451 (rikk's ruling of 25 Dec 2026) the week is read from his tradebook: same-day trades
by trading day, the latest closed week with trades, beside the middle of his last 8 weeks that
have trades. The figures below are reworked by hand for that rule.

The usual week is the middle of his own last 8 weeks, never another trader's. The card's words
are typed from the D9 request on the ticket (comment 18626, signed by rikk in 18627), not read
back from the module. The fixture's figures below are worked by hand from the gate.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from services.production.api import trade_list as TL
from services.production.api import week_card as W
from tests.helpers.back_in_b1 import trip

D = Decimal

# --- the words, typed from comment 18626 (D9-signed by rikk in 18627) ---
TITLE = "Your week"
# The count is the earlier weeks the middle is of (Megha's review of #583), not a fixed 8.
UNDER = "{monday} to {friday}, beside your usual week: the middle of your last {n}."
ROWS = ("Trades", "Result after charges", "Made money")
MADE = "{w} of {n} trades"
USUAL = "Usual week: {median}"
TOO_FEW = "Fewer than 4 earlier weeks with trades, so no usual week yet."  # 1452, comment 19318

# --- a hand-worked history: weeks start on Monday, a same-day trade counts in its week ---
# week of 02 Feb: +100, -50          -> 2 trades, +50
# week of 09 Feb: none               -> 0 trades, 0
# week of 16 Feb: +200, +100, -100   -> 3 trades, +200
# week of 23 Feb: -300               -> 1 trade, -300
# week of 02 Mar: +50, +50, +50, -20 -> 4 trades, +130
# week of 09 Mar: -40, -60           -> 2 trades, -100
# week of 16 Mar (the week closed):  +500, -100, -50 -> 3 trades, +350, 1 made money
# week of 23 Mar (the week now open): +999, never counted on a card for 16 Mar
# The earlier weeks with trades are 09 Mar, 02 Mar, 23 Feb, 16 Feb, 02 Feb (09 Feb is skipped).
# Usual trades = lower middle of [1, 2, 2, 3, 4] = 2.
# Usual result = middle of [-300, -100, 50, 130, 200] = 50.
# Usual made money = lower middle of [0, 0, 1, 2, 3] = 1 (09 Mar 0, 02 Mar 3, 23 Feb 0,
# 16 Feb 2, 02 Feb 1).
HISTORY = [
    trip("w1", "2026-02-02", "09:20", "09:40", 100),
    trip("w2", "2026-02-04", "10:00", "10:30", -50),
    trip("w3", "2026-02-16", "09:20", "09:40", 200),
    trip("w4", "2026-02-17", "09:20", "09:40", 100),
    trip("w5", "2026-02-20", "09:20", "09:40", -100),
    trip("w6", "2026-02-25", "09:20", "09:40", -300),
    trip("w7", "2026-03-02", "09:20", "09:40", 50),
    trip("w8", "2026-03-03", "09:20", "09:40", 50),
    trip("w9", "2026-03-04", "09:20", "09:40", 50),
    trip("w10", "2026-03-05", "09:20", "09:40", -20),
    trip("w11", "2026-03-10", "09:20", "09:40", -40),
    trip("w12", "2026-03-12", "09:20", "09:40", -60),
    trip("w13", "2026-03-16", "09:20", "09:40", 500),
    trip("w14", "2026-03-18", "09:20", "09:40", -100),
    trip("w15", "2026-03-20", "09:20", "09:40", -50),
    trip("w16", "2026-03-23", "09:20", "09:40", 999),
]


def _card(today: date, trips=HISTORY):
    return W.build(list(trips), today)


def test_the_week_just_closed_beside_his_usual_week_worked_by_hand():
    card = _card(date(2026, 3, 23))  # a Monday: the week of 16 Mar has just closed
    assert card is not None
    assert card.monday == date(2026, 3, 16) and card.friday == date(2026, 3, 20)
    assert card.trades == 3
    assert card.net == D("350")
    assert card.made_money == 1
    assert card.usual_trades == 2
    assert card.usual_net == D("50")
    assert getattr(card, "usual_made", None) == 1
    assert card.earlier_weeks == 5


def test_on_a_weekend_the_week_just_closed_is_the_one_that_ended_on_friday():
    assert _card(date(2026, 3, 21)).monday == date(2026, 3, 16)  # Saturday
    assert _card(date(2026, 3, 22)).monday == date(2026, 3, 16)  # Sunday
    assert _card(date(2026, 3, 24)).monday == date(2026, 3, 16)  # Tuesday


def test_fewer_than_4_earlier_weeks_shows_no_usual_week():
    card = _card(date(2026, 2, 23))  # the week of 16 Feb, one earlier week with trades
    assert card.earlier_weeks == 1
    assert card.usual_trades is None and card.usual_net is None


def test_a_week_with_no_trades_is_never_the_week_shown():
    card = _card(date(2026, 2, 16))  # the week of 09 Feb has no trades: 02 Feb is the latest
    assert card.monday == date(2026, 2, 2) and card.trades == 2 and card.net == D("50")


def test_a_record_that_ends_earlier_shows_its_own_last_week():
    old = [t for t in HISTORY if t.trading_day < "2026-03-13"]
    card = _card(date(2026, 3, 23), old)
    assert card is not None and card.monday == date(2026, 3, 9)  # last trade 12 Mar
    assert W.build([], date(2026, 3, 23)) is None


def test_every_figure_opens_the_trades_behind_it():
    card = _card(date(2026, 3, 23))
    assert card.trades_href == "/mirror/fact/risk/trades?week=2026-03-16&same_day=yes"
    assert card.net_href == card.trades_href
    assert card.made_money_href == (
        "/mirror/fact/risk/trades?week=2026-03-16&same_day=yes&result=winners"
    )


def test_the_week_filter_picks_the_trades_closed_in_that_week_only():
    week = next(f for f in TL.FILTERS if f.name == "week")
    assert week.quiet and week.only == frozenset({"risk"})
    picked = [t.trip_id for t in HISTORY if week.choices(t, {})[0][1] == "2026-03-16"]
    assert picked == ["w13", "w14", "w15"]


def test_the_card_carries_the_signed_words():
    """The words of 1313's card that the Journal's Your week card still says; the "too few" line
    is 1452's (comment 19318, signed by rikk)."""
    assert W.UNDER == UNDER and W.TITLE == TITLE and W.MADE_VALUE == MADE
    assert (W.TRADES, W.RESULT, W.MADE) == ROWS
    assert W.TOO_FEW == TOO_FEW
    card = _card(date(2026, 3, 23))
    assert card.earlier_weeks == 5
    assert card.under == UNDER.format(monday="16 Mar 2026", friday="20 Mar 2026", n=5)


def test_the_card_has_left_home_with_its_hide_and_its_rows():
    """1452: the card's hide, cookie and extra rows went with it; Your week opens from the
    Journal."""
    from pathlib import Path

    for gone in ("COOKIE", "HIDE", "NO_TRADES", "KEPT_ROW", "DETRACTOR_ROW", "Extra"):
        assert not hasattr(W, gone), gone
    assert not Path("services/production/api/templates/_week_card.html").exists()
