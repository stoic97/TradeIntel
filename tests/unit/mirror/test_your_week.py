"""TICKET-1313: "Your week" on home, the week just closed beside his own usual week.

Since 1451 (rikk's ruling of 25 Dec 2026) the week is read from his tradebook: same-day trades
by trading day, the latest closed week with trades, beside the middle of his last 8 weeks that
have trades. The figures below are reworked by hand for that rule.

The usual week is the middle of his own last 8 weeks, never another trader's. The card's words
are typed from the D9 request on the ticket (comment 18626, signed by rikk in 18627), not read
back from the module. The fixture's figures below are worked by hand from the gate.
"""

from __future__ import annotations

import re
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import select

from services.production.api import trade_list as TL
from services.production.api import week_card as W
from services.production.db import models as m
from services.production.db.session import make_session
from services.production.mirror import loader
from tests.helpers.back_in_b1 import trip
from tests.helpers.form_token import token_for

D = Decimal

# --- the words, typed from comment 18626 (D9-signed by rikk in 18627) ---
TITLE = "Your week"
UNDER = "{monday} to {friday}, beside your usual week: the middle of your last 8."
ROWS = ("Trades", "Result after charges", "Made money")
MADE = "{w} of {n} trades"
USUAL = "Usual week: {median}"
TOO_FEW = "Fewer than 4 earlier weeks, so no usual week yet."
NONE_THIS_WEEK = "No trades this week."
HIDE = "Hide until next week"
KEPT_ROW = "Kept your rules"
CARD = 'id="week-card-title"'  # the card's heading
YOUR_WEEK = "Your week ›"  # Home's way to the week since the card left Home (comment 18927)
DETRACTOR_ROW = "Largest detractor"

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


def test_the_kept_row_reads_the_real_rule_adherence_code_plainly_imported():
    """Rule adherence is on main, so the card imports it plainly: no guard, no optional row."""
    from pathlib import Path

    from services.production.rules import rule_adherence

    assert W.rule_adherence is rule_adherence
    source = Path(W.__file__).read_text(encoding="utf-8")
    assert "importlib" not in source and "ImportError" not in source
    card = _card(date(2026, 3, 23))
    for row in card.extras:
        assert row.label in (KEPT_ROW, DETRACTOR_ROW)


def test_the_kept_row_counts_the_weeks_governed_trades_with_his_rules():
    from datetime import UTC, datetime

    from services.production.rules import adherence as A

    rule = A.Rule(
        1,
        "most_trades",
        1,
        datetime(2026, 1, 1, tzinfo=UTC),
        "2026-01-01",
        None,
        "At most 1 trade in a day",
    )
    card = W.build(list(HISTORY), date(2026, 3, 23), rules=[rule])
    kept = [row for row in card.extras if row.label == KEPT_ROW]
    assert [row.value for row in kept] == [W.KEPT_VALUE.format(kept=3, governed=3)]
    assert kept[0].href == "/rules/kept"


# ---------- the card on home, through the route ----------


def _fixture_trips(engine):
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader).order_by(m.Trader.id)).first()
        trips, _ = loader.load_for(sess, trader)
        return trips


def _a_monday_after_his_last_week(trips) -> tuple[date, date]:
    last = max(t.exit_ts.date() for t in trips)
    monday = last - timedelta(days=last.weekday())
    return monday, monday + timedelta(days=7)


def _said(html: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html))


def _card_html(trips, today, rules=None) -> str:
    """The card as its template draws it: Home no longer carries it, the weekly page will."""
    from services.production.api.app import TEMPLATES

    card = W.build(trips, today, rules=rules)
    return TEMPLATES.env.get_template("_week_card.html").render(week=card, csrf_token="t")


def test_the_card_draws_in_the_signed_words(client, engine):
    trips = _fixture_trips(engine)
    monday, today = _a_monday_after_his_last_week(trips)
    html = _card_html(trips, today)
    said = _said(html)
    assert TITLE in said
    for label in ROWS:
        assert label in said
    assert HIDE in said
    assert f"/mirror/fact/risk/trades?week={monday.isoformat()}&amp;same_day=yes" in html
    assert "week-card" in html


def test_home_links_your_week_to_the_weekly_page_not_the_card(client, engine, monkeypatch):
    """1241's weekly page took over the link from the week's trades (comment 18927)."""
    _monday, today = _a_monday_after_his_last_week(_fixture_trips(engine))
    monkeypatch.setattr(W, "today", lambda: today)
    html = client.get("/").text
    assert CARD not in html
    assert f'href="/week">{YOUR_WEEK}</a>' in html


def test_the_card_renders_the_kept_row_from_his_own_rule(client, engine, monkeypatch):
    """A standing rule he set makes the real ``rule_adherence.reckon`` row."""
    from datetime import UTC, datetime

    from services.production.api.routes_rules import _rules
    from services.production.rules import rule_adherence

    trips = _fixture_trips(engine)
    monday, today = _a_monday_after_his_last_week(trips)
    monkeypatch.setattr(W, "today", lambda: today)
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader).order_by(m.Trader.id)).first()
        sess.add(
            m.RuleDeclaration(
                trader_id=trader.id,
                text="At most 1 trade in a day",
                declared_at=datetime(2000, 1, 1, tzinfo=UTC),
                factor="most_trades",
                value=1,
                applies_from="2000-01-01",
                applies_to=None,
                screen="standing",
            )
        )
        sess.commit()
        rules = _rules(sess, trader)
    week = [t for t in trips if t.exit_ts.date() >= monday and t.exit_ts.date() < today]
    from services.production.api import scope_map as SM

    reckoned = rule_adherence.reckon(rules, week, SM.trade_nets(week))
    assert reckoned.governed
    said = _said(_card_html(trips, today, rules=rules))
    assert KEPT_ROW in said
    assert W.KEPT_VALUE.format(kept=reckoned.kept, governed=reckoned.governed) in said


def test_hiding_it_lasts_for_that_week_only(client, engine, monkeypatch):
    monday, today = _a_monday_after_his_last_week(_fixture_trips(engine))
    monkeypatch.setattr(W, "today", lambda: today)
    response = client.post(
        "/home/week/hide",
        data={"csrf_token": token_for(client), "week": monday.isoformat()},
        follow_redirects=False,
    )
    assert response.status_code == 303 and response.headers["location"] == "/"
    # Home's way to the week follows the card's own rule: hidden for that week.
    assert YOUR_WEEK not in client.get("/").text
    # Another week's card is not hidden by an earlier week's tap.
    for cookie in [c for c in client.cookies.jar if c.name == W.COOKIE]:
        client.cookies.jar.clear(cookie.domain, cookie.path, cookie.name)
    client.cookies.set(W.COOKIE, (monday - timedelta(days=7)).isoformat())
    assert YOUR_WEEK in client.get("/").text


def test_the_card_names_no_cause_gives_no_advice_and_no_other_trader(client, engine):
    trips = _fixture_trips(engine)
    monday, today = _a_monday_after_his_last_week(trips)
    html = _card_html(trips, today)
    start = html.index("week-card")
    card = _said(html[start : html.index("</section>", start)]).lower()
    for word in (
        "because",
        "you should",
        "try to",
        "better",
        "worse",
        "other traders",
        "average trader",
    ):
        assert word not in card, word


def test_the_card_carries_the_signed_words_and_no_others():
    from pathlib import Path

    assert W.UNDER == UNDER and W.TOO_FEW == TOO_FEW and W.NO_TRADES == NONE_THIS_WEEK
    assert W.HIDE == HIDE and W.KEPT_ROW == KEPT_ROW and W.DETRACTOR_ROW == DETRACTOR_ROW
    assert W.MADE_VALUE == MADE and W.TITLE == TITLE
    template = Path("services/production/api/templates/_week_card.html").read_text(encoding="utf-8")
    for words in (
        TITLE,
        TOO_FEW,
        NONE_THIS_WEEK,
        HIDE,
        *ROWS,
        "Usual week:",
        " {{ unit_noun(week.trades) }}</a>",
    ):
        assert words in template, words
    card = _card(date(2026, 3, 23))
    assert card.under == UNDER.format(monday="16 Mar 2026", friday="20 Mar 2026")
