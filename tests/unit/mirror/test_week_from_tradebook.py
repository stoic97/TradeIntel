"""TICKET-1451: Your week is chosen from his tradebook, never from today's date.

The gate is the ticket's, with the founder's amendments in comment 19317: the week is the latest
Monday-to-Friday with a same-day trade in his file (line 1); its figures count same-day trades by
trading day, a position held past the day in no week (line 2); each result is the sum of its
trades as printed, so the week equals its days to the rupee (line 2, added); the usual week is
the middle of his last 8 weeks that have trades, empty weeks skipped, for all three figures
(line 3); ``/week?week=`` opens an earlier closed week with trades, any other value the latest.

Gate line 4: every figure below is worked by hand from the gate, in the comments, before any run.
The trades are made up.
"""

from __future__ import annotations

import dataclasses
import re
from datetime import date, datetime, timedelta
from decimal import Decimal

from services.production.api import routes_rules as RR
from services.production.api import week_card as W
from services.production.mirror import metrics as mx
from tests.helpers.back_in_b1 import IST, trip
from tests.helpers.read_again import words

D = Decimal
ROUTE = "/week"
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


def build(trips, today, **more):
    """The week card, asking for ``want`` only where the module takes one."""
    import inspect

    if "want" in more:
        assert "want" in inspect.signature(W.build).parameters, "no earlier week by its Monday"
    return W.build(list(trips), today, **more)


def closed_weeks(trips, today):
    assert hasattr(W, "closed_weeks"), "no list of his file's closed weeks"
    return W.closed_weeks(trips, today)


def test_the_fixture_holds_what_its_comments_say():
    assert [t.trip_id for t in FILE if not t.closed_same_day] == ["h1", "h2", "h3"]
    assert max(t.exit_ts.date() for t in FILE) == date(2026, 4, 7)


def test_the_week_is_his_files_latest_week_with_a_same_day_trade_read_any_day_after():
    """Gate 1 (amended): never today's calendar week; the held positions after it choose no week."""
    for today in (CHRISTMAS, date(2026, 4, 11), date(2099, 1, 7)):
        card = build(FILE, today)
        assert card is not None, today
        assert (card.monday, card.friday) == (WEEK, date(2026, 3, 27)), today
        assert card.latest


def test_only_the_newest_week_of_a_file_still_being_traded_waits_until_it_ends():
    # On Wednesday 25 Mar the week of 23 Mar is still open: the week before it is shown.
    assert build(FILE, date(2026, 3, 25)).monday == date(2026, 3, 16)
    # From Saturday 28 Mar it has ended.
    assert build(FILE, date(2026, 3, 28)).monday == WEEK


def test_the_weeks_figures_count_same_day_trades_by_trading_day_worked_by_hand():
    """Gate 2: w1 +500, w2 -100, w3 -50 -> 3 trades, +350, 1 made money. Neither h1 (closed in
    this week) nor h2 (opened in it) is counted; h2 is the week's one held position."""
    card = build(FILE, CHRISTMAS)
    assert card is not None
    assert (card.trades, card.net, card.made_money) == (3, D(350), 1)
    assert card.held == 1
    assert card.held_after == 1  # h3, opened 31 Mar: all his file has after the week


def test_his_usual_week_is_the_middle_of_his_last_8_weeks_with_trades_worked_by_hand():
    """Gate 3 (amended): all three figures, empty weeks skipped, the 9th week left out."""
    card = build(FILE, CHRISTMAS)
    assert card is not None
    assert card.earlier_weeks == 8
    assert card.usual_trades == 2
    assert card.usual_net == D(35)
    assert card.usual_made == 1


def test_fewer_than_4_earlier_weeks_with_trades_give_no_usual_week():
    # The week of 26 Jan has 2 earlier weeks with trades (19 Jan, 05 Jan; 12 Jan is empty).
    card = build(FILE, CHRISTMAS, want=date(2026, 1, 26))
    assert card.monday == date(2026, 1, 26) and card.earlier_weeks == 2
    assert (card.usual_trades, card.usual_net, card.usual_made) == (None, None, None)
    # The week of 16 Feb has 4 (09 Feb, 26 Jan, 19 Jan, 05 Jan): enough.
    # trades [3, 1, 2, 1] -> 1 1 2 3, lower middle 1; result [300, -200, 50, 1000] -> -200 50
    # 300 1000, middle (50 + 300) / 2 = 175; made [2, 0, 1, 1] -> 0 1 1 2, lower middle 1.
    card = build(FILE, CHRISTMAS, want=date(2026, 2, 16))
    assert card.earlier_weeks == 4
    assert (card.usual_trades, card.usual_net, card.usual_made) == (1, D(175), 1)


def test_an_earlier_closed_week_with_trades_opens_by_its_monday():
    # The week of 09 Mar: m2 -10, m3 -10, m4 +5 -> 3 trades, -15, 1 made money.
    card = build(FILE, CHRISTMAS, want=date(2026, 3, 9))
    assert (card.monday, card.trades, card.net, card.made_money) == (date(2026, 3, 9), 3, D(-15), 1)
    assert not card.latest
    assert card.held_after == 3  # h1, h2, h3 all opened after Friday 13 Mar


def test_any_other_date_falls_back_to_the_latest_week():
    for want in (
        date(2026, 2, 2),  # a week with no trades
        date(2026, 3, 24),  # not a Monday
        date(2026, 3, 30),  # a week holding only a held position
        date(2026, 4, 6),  # after his file
        date(2025, 12, 29),  # before his file
        None,
    ):
        assert build(FILE, CHRISTMAS, want=want).monday == WEEK, want


def test_the_closed_weeks_are_his_files_weeks_with_trades_newest_first():
    assert closed_weeks(FILE, CHRISTMAS)[:3] == [WEEK, date(2026, 3, 16), date(2026, 3, 9)]
    assert date(2026, 1, 12) not in closed_weeks(FILE, CHRISTMAS)
    assert date(2026, 3, 30) not in closed_weeks(FILE, CHRISTMAS)
    assert len(closed_weeks(FILE, CHRISTMAS)) == 10
    assert closed_weeks(FILE, date(2026, 3, 25))[0] == date(2026, 3, 16)


def test_a_file_of_held_positions_only_has_no_week():
    """Negative space: no figure for a week the file does not cover with a same-day trade."""
    assert build([t for t in FILE if not t.closed_same_day], CHRISTMAS) is None
    assert build([], CHRISTMAS) is None


def test_the_weeks_result_is_its_trades_as_printed():
    """Gate 2, added: the result is the sum of its days as printed. Mon +₹0.40 and Tue +₹0.40
    each print ₹0 on their day, so the week is ₹0, not the ₹1 the unrounded ₹0.80 would print."""
    tiny = [
        trip("p1", "2026-03-23", "09:20", "09:40", "0.40"),
        trip("p2", "2026-03-24", "09:20", "09:40", "0.40"),
    ]
    card = build(tiny, CHRISTMAS)
    assert card is not None
    assert card.net == D(0)
    # Made money is a count of trades, by the rule the Winners list its link opens reads
    # (``mx.Trip.is_win``, raw net above zero): both +₹0.40 trades, though each prints ₹0.
    assert card.made_money == 2


def test_every_figure_opens_the_weeks_same_day_trades():
    card = build(FILE, CHRISTMAS)
    assert card is not None
    assert card.trades_href == "/mirror/fact/risk/trades?week=2026-03-23&same_day=yes"
    assert card.net_href == card.trades_href
    assert card.made_money_href == (
        "/mirror/fact/risk/trades?week=2026-03-23&same_day=yes&result=winners"
    )


def test_the_week_is_never_read_from_the_close_day():
    """The old way counted a trade in the week it closed: h2, closed 02 Apr, made a week of
    30 Mar with one "trade". Nothing in the module reads the close day now."""
    from pathlib import Path

    source = Path(W.__file__).read_text(encoding="utf-8")
    assert "exit_ts" not in source
    assert not hasattr(W, "closed_on")
    assert mx.same_day_trips is not None


# ---------- through the route ----------


def _with_file(monkeypatch, trips):
    """The page reads this made-up file in place of the signed-in trader's record."""
    real = RR.counted

    def counted(sess, trader):
        _counts, _trips, imp, fees = real(sess, trader)
        return [], list(trips), imp, fees

    monkeypatch.setattr(RR, "counted", counted)


def test_the_page_shows_his_files_week_and_its_figures_long_after_it(client, monkeypatch):
    monkeypatch.setattr(W, "today", lambda: CHRISTMAS)
    _with_file(monkeypatch, FILE)
    html = client.get(ROUTE).text
    said = words(html)
    assert "23 Mar 2026 to 27 Mar 2026" in said
    assert re.search(r"\bTrades 3\b", said)
    assert "+₹350" in said
    assert "Usual week: 2" in said and "Usual week: +₹35" in said
    assert re.search(r"Made money 1 of 3 trades Usual week: 1\b", said)
    assert "1 position held past the day is not counted here." in said
    assert 'href="/mirror/fact/risk/trades?week=2026-03-23&amp;same_day=yes"' in html


def test_the_held_trades_are_never_counted_on_the_page(client, monkeypatch):
    """Negative space: h1 -777, h2 +999, h3 +444 are in no figure; no week of 30 Mar or 06 Apr."""
    monkeypatch.setattr(W, "today", lambda: CHRISTMAS)
    _with_file(monkeypatch, FILE)
    html = client.get(ROUTE).text
    said = words(html)
    for figure in ("777", "999", "444", "1,776", "₹1,349"):
        assert figure not in said, figure
    for monday in ("2026-03-30", "2026-04-06"):
        assert monday not in html, monday
    assert "Your tradebook ends before" not in said


def test_the_page_opens_an_earlier_week_by_week_and_falls_back_on_any_other(client, monkeypatch):
    monkeypatch.setattr(W, "today", lambda: CHRISTMAS)
    _with_file(monkeypatch, FILE)
    said = words(client.get(ROUTE + "?week=2026-03-09").text)
    assert "09 Mar 2026 to 13 Mar 2026" in said and "−₹15" in said
    for other in ("2026-02-02", "2026-03-24", "2026-03-30", "soon", "", "2099-01-05"):
        response = client.get(ROUTE + "?week=" + other)
        assert response.status_code == 200, other
        assert "23 Mar 2026 to 27 Mar 2026" in words(response.text), other


def test_a_file_with_no_closed_week_shows_no_figure(client, monkeypatch):
    """Negative space: held positions only, so no week and no figure."""
    monkeypatch.setattr(W, "today", lambda: CHRISTMAS)
    _with_file(monkeypatch, [t for t in FILE if not t.closed_same_day])
    said = words(client.get(ROUTE).text)
    assert "Your week shows once your tradebook has a full week of trades." in said
    for label in ("Result after charges", "Made money", "Usual week"):
        assert label not in said, label
    assert "₹" not in said


def test_the_contract_fixtures_last_week_shows_read_on_any_later_day(client, monkeypatch):
    """The 40-trip fixture ends Thu 10 Sep 2026. Week of 07 Sep: t19-t40, 22 trades;
    -12000 (t19-t26) - 500 (t27-t30) - 1000 (t31-t36) - 1000 (t37-t40) = -14500; t27, t31 and
    t35 made money -> 3. One earlier week with trades (31 Aug), so no usual week."""
    for today in (CHRISTMAS, date(2099, 1, 7), date(2026, 9, 12)):
        monkeypatch.setattr(W, "today", lambda today=today: today)
        said = words(client.get(ROUTE).text)
        assert "07 Sep 2026 to 11 Sep 2026" in said, today
        assert re.search(r"\bTrades 22\b", said), today
        assert "−₹14,500" in said, today
        assert re.search(r"Made money 3 of 22 trades", said), today


def test_the_weeks_trades_list_holds_exactly_the_weeks_trades(client, monkeypatch):
    """The figure's link opens the 22 trades the figure counts (week of 07 Sep, as above)."""
    monkeypatch.setattr(W, "today", lambda: CHRISTMAS)
    listed = words(client.get("/mirror/fact/risk/trades?week=2026-09-07&same_day=yes").text)
    assert re.search(r"\b22 trades\b", listed)
    winners = "/mirror/fact/risk/trades?week=2026-09-07&same_day=yes&result=winners"
    assert re.search(r"\b3 trades\b", words(client.get(winners).text))


def test_while_his_last_week_is_still_open_the_week_before_shows(client, monkeypatch):
    """On Wed 09 Sep 2026 the week of 07 Sep is open: the week of 31 Aug shows, t01-t18,
    18 trades; -300 - 8000 - 200 - 2000 = -10500."""
    monkeypatch.setattr(W, "today", lambda: date(2026, 9, 9))
    said = words(client.get(ROUTE).text)
    assert "31 Aug 2026 to 04 Sep 2026" in said
    assert re.search(r"\bTrades 18\b", said) and "−₹10,500" in said
    monkeypatch.setattr(W, "today", lambda: date(2026, 9, 2))  # not one week has ended yet
    said = words(client.get(ROUTE).text)
    assert "Your week shows once your tradebook has a full week of trades." in said
    assert "Result after charges" not in said


def test_held_after_is_computed_whatever_week_is_shown():
    assert build(FILE, CHRISTMAS, want=date(2026, 3, 16)).held_after == 2  # h2, h3
    assert build(FILE, CHRISTMAS, want=date(2026, 3, 16)).held == 1  # h1, opened Thu 19 Mar
    assert timedelta(days=4) == build(FILE, CHRISTMAS).friday - WEEK


def _listed_count(said: str) -> int:
    """The trade list's own count of the trades its filters leave: "Show trades {n} of {all}"."""
    found = re.search(r"Show trades (\d+) of \d+ trades?\b", said)
    assert found, "the trade list names no count"
    return int(found.group(1))


def test_made_money_counts_exactly_the_trades_its_link_opens_a_trade_printing_0_too(
    client, monkeypatch
):
    """Megha's review of #582: a +₹0.40 trade prints ₹0, yet the trade list's Winners holds it
    (``mx.Trip.is_win``, the rule every Winners link reads). Worked by hand: week of 23 Mar,
    Mon p1 +0.40 and Tue p2 -100 -> 2 trades; one made money (p1), so the card says
    "Made money 1 of 2 trades" and its link opens 1 trade."""
    from tests.helpers.drawn_record import drawn_from

    tiny = [
        trip("p1", "2026-03-23", "09:20", "09:40", "0.40"),
        trip("p2", "2026-03-24", "09:20", "09:40", -100),
    ]
    monkeypatch.setattr(W, "today", lambda: CHRISTMAS)
    drawn_from(client, monkeypatch, tiny)
    html = client.get(ROUTE).text
    made = re.search(r"Made money (\d+) of (\d+) trades", words(html))
    assert made, "no Made money figure"
    href = "/mirror/fact/risk/trades?week=2026-03-23&amp;same_day=yes&amp;result=winners"
    assert f'href="{href}"' in html
    opened = _listed_count(words(client.get(href.replace("&amp;", "&")).text))
    assert (int(made.group(1)), int(made.group(2))) == (opened, 2)
    assert opened == 1
