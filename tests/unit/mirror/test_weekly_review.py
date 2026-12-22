"""TICKET-1241: the weekly review page, his week against his rules and beside his earlier weeks.

The gate is the ticket's, narrowed by the founder's comments: 18894 (the weekly ritual: the week's
figures beside the middle of his earlier weeks, which rules held, one keep / change / add choice
for next week), 18915 (Q1-Q5: the week card's week, the middle of his last 8 weeks and gate 2's
five rows dropped, trades not days, "what repeated" left out with no placeholder, build now) and
18927 (Home's "Your week ›" opens this page; no new card).

The figures below are worked by hand from the fixtures before any run. The page's new words are
typed here from the PR's "pending D9" list, never read back from the module.
"""

from __future__ import annotations

import importlib
import importlib.util
import re
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from sqlalchemy import select

from services.production.api import week_card as W
from services.production.db import models as m
from services.production.db.session import make_session
from services.production.mirror import loader
from services.production.rules import adherence as A
from services.shared.schemas import scope_v1 as s
from tests.helpers.back_in_b1 import trip
from tests.helpers.form_token import token_for
from tests.helpers.read_again import words

D = Decimal
MODULE = "services.production.api.routes_week"
ROUTE = "/week"

# --- the week card's words, D9-signed on 1313 (comment 18626, signed in 18627) ---
CARD_TITLE = "Your week"
CARD_UNDER = "{monday} to {friday}, beside your usual week: the middle of your last 8."
CARD_ROWS = ("Trades", "Result after charges", "Made money")
HIDE = "Hide until next week"

# --- the Rules page's words (1350, on main) ---
AFTER = "After the line: {n} {noun} · net {net} · {made} of {n} made money"
NO_RULE = "You haven't set a rule yet"
CHANGE = "Change it"
SET_A_RULE = "Set a rule"
SEND = "Send us a tradebook"

# --- this page's new words, pending D9 on this ticket ---
RULES_HEAD = "Your rules this week"
KEPT = "Kept on {k} of {n} trading days"
NO_TRADES_UNDER = "No trades under it this week"
NO_AFTER = "No trades after the line this week"
JOURNAL_HEAD = "Your Journal this week"
NO_JOURNAL = "Nothing written in your Journal this week."
NEXT_HEAD = "Next week"
NEXT_LINE = "Keep your rules, change one, or add one."
KEEP = "Keep my rules"
NOT_REACHED = "Your tradebook ends before the week of {monday} to {friday}."


def mod():
    assert importlib.util.find_spec(MODULE) is not None, "no weekly review page yet"
    return importlib.import_module(MODULE)


# ---------- the week's rule cards, worked by hand ----------
# "At most 1 trade in a day", set 1 Mar 2026. The week closed is Mon 16 Mar to Fri 20 Mar.
# 13 Mar (the Friday before): x1 +10, x2 -20  -> broken, but not this week
# 16 Mar: a1 +500                             -> kept
# 17 Mar: no trades                           -> no trades
# 18 Mar: b1 -100 (kept), b2 -50 (broke)      -> broken
# 19 Mar: no trades                           -> no trades
# 20 Mar: c1 +30 (kept), c2 +40, c3 -10       -> broken
# 23 Mar (next week): d1, d2                  -> never this week
# Kept on 1 of 3 trading days. After the line: b2, c2, c3 -> 3 trades, -50 + 40 - 10 = -20,
# 1 of 3 made money (c2).
SET = datetime(2026, 3, 1, 3, 0, tzinfo=UTC)
RULE = A.Rule(1, "most_trades", 1, SET, "2026-03-01", None, "At most 1 trade in a day")
ENDED = A.Rule(2, "last_hour", 14, SET, "2026-03-01", "2026-03-13", "No trade after 14:00")
TRIPS = [
    trip("x1", "2026-03-13", "09:20", "09:40", 10),
    trip("x2", "2026-03-13", "10:00", "10:20", -20),
    trip("a1", "2026-03-16", "09:20", "09:40", 500),
    trip("b1", "2026-03-18", "09:20", "09:40", -100),
    trip("b2", "2026-03-18", "10:00", "10:20", -50),
    trip("c1", "2026-03-20", "09:20", "09:40", 30),
    trip("c2", "2026-03-20", "10:00", "10:20", 40),
    trip("c3", "2026-03-20", "11:00", "11:20", -10),
    trip("d1", "2026-03-23", "09:20", "09:40", 70),
    trip("d2", "2026-03-23", "10:00", "10:20", 80),
]
NETS = {t.trip_id: t.net for t in TRIPS}
MONDAY = date(2026, 3, 16)


def _weekdays(d: date) -> bool:
    return d.weekday() < 5


def _week_cards():
    counts = A.count([RULE, ENDED], TRIPS)
    return mod().week_cards(counts, MONDAY, "2026-03-23", _weekdays, NETS)


def test_each_rule_reads_the_weeks_days_and_trades_after_its_line_worked_by_hand():
    (card,) = _week_cards()  # the rule that ended on 13 Mar did not apply this week
    assert card.rule.id == 1
    assert [(d.day, d.state) for d in card.marks] == [
        ("2026-03-16", "kept"),
        ("2026-03-17", "no-trades"),
        ("2026-03-18", "broken"),
        ("2026-03-19", "no-trades"),
        ("2026-03-20", "broken"),
    ]
    assert (card.kept_days, card.traded_days) == (1, 3)
    assert set(card.after.trip_ids) == {"b2", "c2", "c3"}
    assert (card.after.n, card.after.net, card.after.made_money) == (3, D(-20), 1)


def test_a_rule_set_in_the_middle_of_the_week_counts_from_its_own_day():
    wed = A.Rule(3, "most_trades", 1, SET, "2026-03-18", None, "At most 1 trade in a day")
    (card,) = mod().week_cards(A.count([wed], TRIPS), MONDAY, "2026-03-23", _weekdays, NETS)
    assert [d.day for d in card.marks] == ["2026-03-18", "2026-03-19", "2026-03-20"]
    assert (card.kept_days, card.traded_days) == (0, 2)
    assert (card.after.n, card.after.net) == (3, D(-20))


def test_a_week_his_file_ends_inside_counts_only_the_days_his_file_covers():
    (card,) = mod().week_cards(A.count([RULE], TRIPS), MONDAY, "2026-03-18", _weekdays, NETS)
    assert [d.day for d in card.marks] == ["2026-03-16", "2026-03-17", "2026-03-18"]


# ---------- the page, through the route ----------


def _trader_and_trips(engine):
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader).order_by(m.Trader.id)).first()
        trips, imp = loader.load_for(sess, trader)
        return trader.id, trips, imp.id


def _closed_week(trips) -> tuple[date, date]:
    """The Monday of his last week, and a Wednesday after it: that week is the one closed."""
    last = max(t.exit_ts.date() for t in trips)
    monday = last - timedelta(days=last.weekday())
    return monday, monday + timedelta(days=9)


def _rule(engine, trader_id, factor="most_trades", value=1) -> int:
    with make_session(engine) as sess:
        row = m.RuleDeclaration(
            trader_id=trader_id,
            text="At most 1 trade in a day",
            declared_at=datetime(2000, 1, 1, tzinfo=UTC),
            factor=factor,
            value=value,
            applies_from="2000-01-01",
            applies_to=None,
            screen="standing",
        )
        sess.add(row)
        sess.commit()
        return row.id


def _on(monkeypatch, today: date):
    monkeypatch.setattr(W, "today", lambda: today)


def test_the_page_opens_on_the_week_just_closed_in_the_week_cards_words(
    client, engine, monkeypatch
):
    _tid, trips, _ = _trader_and_trips(engine)
    monday, wednesday = _closed_week(trips)
    _on(monkeypatch, wednesday)
    response = client.get(ROUTE)
    assert response.status_code == 200
    said = words(response.text)
    assert CARD_TITLE in said
    friday = monday + timedelta(days=4)
    assert (
        CARD_UNDER.format(monday=monday.strftime("%d %b %Y"), friday=friday.strftime("%d %b %Y"))
        in said
    )
    for row in CARD_ROWS:
        assert row in said
    assert HIDE not in said  # the page is not the card Home hid
    assert '<h1 class="title" id="week-card-title">Your week</h1>' in response.text


def test_the_weeks_figures_are_the_week_cards_own(client, engine, monkeypatch):
    """Gate 4: every figure is the card's (week_card.build), with the card's links."""
    _tid, trips, _ = _trader_and_trips(engine)
    _monday, wednesday = _closed_week(trips)
    _on(monkeypatch, wednesday)
    card = W.build(trips, wednesday)
    html = client.get(ROUTE).text
    said = words(html)
    assert card.trades > 0
    assert re.search(rf"\bTrades {card.trades}\b", said)
    assert f'href="{card.trades_href}"' in html
    assert f'href="{card.made_money_href}"' in html
    assert re.search(rf"\bMade money {card.made_money} of {card.trades}\b", said)


def test_a_week_still_in_progress_is_never_shown(client, engine, monkeypatch):
    _tid, trips, _ = _trader_and_trips(engine)
    monday, _ = _closed_week(trips)
    # On the Wednesday of his last week, that week is still open: the page shows the week before.
    _on(monkeypatch, monday + timedelta(days=2))
    html = client.get(ROUTE).text
    before = monday - timedelta(days=7)
    assert f"week={before.isoformat()}" in html
    assert f"week={monday.isoformat()}" not in html


def test_a_week_his_tradebook_does_not_reach_says_so_and_shows_no_figures(
    client, engine, monkeypatch
):
    _on(monkeypatch, date(2099, 1, 7))
    said = words(client.get(ROUTE).text)
    assert NOT_REACHED.format(monday="29 Dec 2098", friday="02 Jan 2099") in said
    assert SEND in said
    for row in CARD_ROWS:
        assert row not in said


def test_his_rules_this_week_read_the_rules_pages_own_counts(client, engine, monkeypatch):
    """Gate 4: the week's kept days and its trades after the line are the Rules page's, narrowed
    to the week: the same trades /rules/trades lists for that week, at the same net."""
    tid, trips, _ = _trader_and_trips(engine)
    monday, wednesday = _closed_week(trips)
    _on(monkeypatch, wednesday)
    rule_id = _rule(engine, tid)
    html = client.get(ROUTE).text
    said = words(html)
    assert RULES_HEAD in said
    assert re.search(r"Kept on \d+ of \d+ trading days", said)
    after = f"/rules/trades?rule={rule_id}&amp;which=after&amp;week={monday.isoformat()}"
    listed = client.get(after.replace("&amp;", "&"))
    assert listed.status_code == 200
    rows = listed.text.count("<tr><td>")
    if rows:
        assert after in html
        total = re.search(r"net (−?₹[\d,]+|₹[\d,]+|[−+]?₹[\d,]+)\.", words(listed.text))
        assert total is not None
        assert f"After the line: {rows} " in said
        assert f"net {total.group(1)}" in said
    else:
        assert NO_AFTER in said


def test_the_rules_trades_page_narrows_to_one_week_by_trading_day(client, engine, monkeypatch):
    tid, trips, _ = _trader_and_trips(engine)
    monday, _ = _closed_week(trips)
    rule_id = _rule(engine, tid)
    whole = client.get(f"/rules/trades?rule={rule_id}&which=after").text
    week = client.get(f"/rules/trades?rule={rule_id}&which=after&week={monday.isoformat()}").text
    in_week = {
        t.trading_day
        for t in trips
        if monday.isoformat() <= t.trading_day <= (monday + timedelta(days=4)).isoformat()
    }
    shown_days = set(re.findall(r"<tr><td>([^<]+)</td>", week))
    assert shown_days <= {date.fromisoformat(d).strftime("%d %b %Y") for d in in_week}
    assert week.count("<tr><td>") <= whole.count("<tr><td>")
    # a week that is not a date is ignored, never an error
    assert client.get(f"/rules/trades?rule={rule_id}&which=after&week=soon").status_code == 200


def test_without_a_rule_the_page_says_so_and_offers_only_to_set_one(client, engine, monkeypatch):
    _tid, trips, _ = _trader_and_trips(engine)
    _monday, wednesday = _closed_week(trips)
    _on(monkeypatch, wednesday)
    html = client.get(ROUTE).text
    said = words(html)
    assert NO_RULE in said
    assert NEXT_HEAD in said
    assert 'href="/rules/set"' in html
    assert KEEP not in said and CHANGE not in said


def test_next_week_is_one_choice_keep_change_or_add_naming_nothing_for_him(
    client, engine, monkeypatch
):
    tid, trips, _ = _trader_and_trips(engine)
    _monday, wednesday = _closed_week(trips)
    _on(monkeypatch, wednesday)
    _rule(engine, tid)
    html = client.get(ROUTE).text
    said = words(html)
    assert NEXT_HEAD in said and NEXT_LINE in said
    assert KEEP in said
    assert 'action="/week/keep"' in html  # a plain form: works with no script
    assert CHANGE in said and 'href="/rules/set?factor=most_trades"' in html  # the matching kind
    assert SET_A_RULE in said and 'href="/rules/set"' in html
    # no value is filled in for him on any way out
    assert "value=" not in "".join(re.findall(r'href="/rules/set[^"]*"', html))


def test_keep_my_rules_keeps_each_rule_in_force_as_its_cards_keep_it_does(
    client, engine, monkeypatch
):
    from services.production.api.routes_consent import trader_today

    tid, trips, _ = _trader_and_trips(engine)
    _on(monkeypatch, _closed_week(trips)[1])
    first = _rule(engine, tid)
    second = _rule(engine, tid, factor="last_hour", value=14)
    refused = client.post("/week/keep", data={"csrf_token": "nope"}, follow_redirects=False)
    assert refused.status_code == 403
    response = client.post(
        "/week/keep", data={"csrf_token": token_for(client)}, follow_redirects=False
    )
    assert response.status_code == 303 and response.headers["location"] == "/rules"
    with make_session(engine) as sess:
        kept = sess.execute(
            select(m.RuleChoice.rule_id, m.RuleChoice.choice, m.RuleChoice.on_day).where(
                m.RuleChoice.trader_id == tid
            )
        ).all()
    today = trader_today().isoformat()
    assert sorted(kept) == sorted([(first, "keep", today), (second, "keep", today)])


def test_the_days_he_wrote_in_his_journal_that_week_each_open_their_day(
    client, engine, monkeypatch
):
    tid, trips, imp_id = _trader_and_trips(engine)
    monday, wednesday = _closed_week(trips)
    _on(monkeypatch, wednesday)
    said = words(client.get(ROUTE).text)
    assert JOURNAL_HEAD in said and NO_JOURNAL in said
    inside, outside = (monday + timedelta(days=1)).isoformat(), (monday - timedelta(days=3))
    ids = {}
    with make_session(engine) as sess:
        for day in (inside, outside.isoformat()):
            j = m.Journal(
                trader_id=tid,
                import_id=imp_id,
                unit=s.JournalUnit.DAY,
                period_start=day,
                period_end=day,
                version_no=99,
                generated_at=datetime(2000, 1, 1, tzinfo=UTC),
                trip_ids="[]",
                sections="{}",
            )
            sess.add(j)
            sess.flush()
            sess.add(
                m.JournalFieldEntry(
                    journal_id=j.id,
                    field="note",
                    value="made-up note",
                    entered_at=datetime(2000, 1, 1, tzinfo=UTC),
                    capture_phase=s.CapturePhase.AFTER_CLOSE,
                )
            )
            ids[day] = j.id
        sess.commit()
    html = client.get(ROUTE).text
    assert f'href="/journals/{ids[inside]}"' in html
    assert f'href="/journals/{ids[outside.isoformat()]}"' not in html
    assert NO_JOURNAL not in words(html)
    assert "made-up note" not in html  # the day opens; his words stay in his Journal


def test_home_your_week_opens_this_page(client, engine, monkeypatch):
    _tid, trips, _ = _trader_and_trips(engine)
    _on(monkeypatch, _closed_week(trips)[1])
    html = client.get("/").text
    assert f'<a class="link hn-week__link" href="{ROUTE}">Your week ›</a>' in html
    assert 'id="week-card-title"' not in html  # no new card on Home


def test_the_page_names_no_score_grade_streak_cause_or_other_trader(
    client, engine, monkeypatch
):
    tid, trips, _ = _trader_and_trips(engine)
    _on(monkeypatch, _closed_week(trips)[1])
    _rule(engine, tid)
    body = client.get(ROUTE).text
    main = words(body[body.index("<main") : body.index("</main>")]).lower()
    for word in (
        "better",
        "worse",
        "score",
        "grade",
        "streak",
        "would have",
        "could have",
        "because",
        "you should",
        "other traders",
        "average trader",
        "what repeated",
    ):
        assert word not in main, word


def test_signed_out_the_page_sends_him_to_sign_in(engine):
    from fastapi.testclient import TestClient

    from services.production.api.app import create_app

    response = TestClient(create_app()).get(ROUTE, follow_redirects=False)
    assert response.status_code == 303 and response.headers["location"] == "/login"
