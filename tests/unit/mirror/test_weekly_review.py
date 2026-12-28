"""TICKET-1241: the weekly review page, his week against his rules and beside his earlier weeks.

The gate is the ticket's, narrowed by the founder's comments: 18894 (the weekly ritual: the week's
figures beside the middle of his earlier weeks, which rules held, one keep / change / add choice
for next week), 18915 (Q1-Q5: the week card's week, the middle of his last 8 weeks and gate 2's
five rows dropped, trades not days, "what repeated" left out with no placeholder, build now) and
18927 (Home's "Your week ›" opens this page; no new card). Since 1452 the Journal opens it.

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
CARD_DATES = "{monday} to {friday}"  # the page names its week; the under line is the card's
CARD_ROWS = ("Trades", "Result after charges", "Made money")
HIDE = "Hide until next week"

# --- the Rules page's words (1350, on main) ---
AFTER = "After the line: {n} {noun} · net {net} · {made} of {n} made money"
NO_RULE = "You haven't set a rule yet"
CHANGE = "Change it"
KEEP_IT = "Keep it"  # the rule card's own button (_rule_card.html)
SET_A_RULE = "Set a rule"
SEND = "Send us a tradebook"

# --- this page's new words, pending D9 on this ticket ---
RULES_HEAD = "Your rules this week"
KEPT = "Kept on {k} of {n} trading days"
NO_TRADES_UNDER = "No trades under it this week"
NO_AFTER = "No trades after the line this week"
DAYS_HEAD = "Your days this week"  # 1452 (comment 19318): the days card holds the Journal days
NO_JOURNAL = "Nothing written in your Journal this week."
NEXT_HEAD = "Next week"
NO_RULE_HERE = NO_RULE + "."  # rikk's review of 22 Dec, point 5: a full stop, as the page's others
GONE = "Keep my rules"  # rikk's review of 22 Dec, point 3: one choice per rule, never one for all
SECOND_NAME = re.compile(r"If I've|→ stop for the day|→ no new trade")  # 1375's guard
NOT_REACHED = "Your tradebook ends before"  # gone since 1451
NO_WEEK_YET = "Your week shows once your tradebook has a full week of trades."  # 1452's D9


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


def test_the_rules_week_runs_monday_to_sunday():
    """rikk's review of 22 Dec, point 4: a trading day on a Saturday (a special session) sits in
    its week; Monday to Friday left it in none."""
    assert mod().week_days(MONDAY) == ("2026-03-16", "2026-03-22")


def test_a_saturday_session_counts_in_its_week():
    # 21 Mar is a Saturday the calendar says is open (a special session): s1 +5, s2 +6 -> broken.
    # The week's days: 16 kept, 18 broken, 20 broken, 21 broken -> kept on 1 of 4.
    # After the line: b2 -50, c2 +40, c3 -10, s2 +6 -> 4 trades, net -14, 2 made money.
    sat = [
        trip("s1", "2026-03-21", "09:20", "09:40", 5),
        trip("s2", "2026-03-21", "10:00", "10:20", 6),
    ]
    trips = TRIPS + sat
    nets = {t.trip_id: t.net for t in trips}

    def is_open(d: date) -> bool:
        return d.weekday() < 5 or d == date(2026, 3, 21)

    (card,) = mod().week_cards(A.count([RULE], trips), MONDAY, "2026-03-23", is_open, nets)
    assert [d.day for d in card.marks][-1] == "2026-03-21"
    assert (card.kept_days, card.traded_days) == (1, 4)
    assert (card.after.n, card.after.net, card.after.made_money) == (4, D(-14), 2)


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
        CARD_DATES.format(monday=monday.strftime("%d %b %Y"), friday=friday.strftime("%d %b %Y"))
        in said
    )
    for row in CARD_ROWS:
        assert row in said
    assert HIDE not in said  # the page is not the card Home hid
    assert '<h1 class="title">Your week</h1>' in response.text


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
    assert f'href="{card.trades_href}"'.replace("&", "&amp;") in html
    assert f'href="{card.made_money_href}"'.replace("&", "&amp;") in html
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


def test_a_tradebook_that_ends_long_before_today_still_shows_its_last_week(
    client, engine, monkeypatch
):
    """1451: the week is read from his tradebook, never from today's calendar week."""
    _tid, trips, _ = _trader_and_trips(engine)
    monday, _ = _closed_week(trips)
    _on(monkeypatch, date(2099, 1, 7))
    said = words(client.get(ROUTE).text)
    assert NOT_REACHED not in said
    friday = monday + timedelta(days=4)
    assert f"{monday:%d %b %Y} to {friday:%d %b %Y}" in said
    for row in CARD_ROWS:
        assert row in said


def test_with_no_closed_week_in_his_tradebook_the_page_says_so_and_shows_no_figures(
    client, engine, monkeypatch
):
    _tid, trips, _ = _trader_and_trips(engine)
    first = min(t.exit_ts.date() for t in trips)
    _on(monkeypatch, first + timedelta(days=1))  # his first week has not ended
    said = words(client.get(ROUTE).text)
    assert NO_WEEK_YET in said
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
        total = re.search(r"net ([−+]?₹[\d,]+) ?\.", words(listed.text))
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
        if monday.isoformat() <= t.trading_day <= (monday + timedelta(days=6)).isoformat()
    }
    shown_days = set(re.findall(r"<tr><td>([^<]+)</td>", week))
    assert shown_days <= {date.fromisoformat(d).strftime("%d %b %Y") for d in in_week}
    assert week.count("<tr><td>") <= whole.count("<tr><td>")
    # a week that is not a date is ignored, never an error
    assert client.get(f"/rules/trades?rule={rule_id}&which=after&week=soon").status_code == 200
    # the week it narrows to is the whole week, Monday to Sunday (review point 4)
    sunday = monday + timedelta(days=6)
    assert f"{monday:%d %b %Y} to {sunday:%d %b %Y}:" in words(week)


def _count_line(html: str) -> str:
    """The trades page's count line as he reads it: tags dropped with nothing put in their place,
    so a space missing between two tags shows (words() puts one in, which hid it)."""
    line = re.search(r'<h1 class="title">.*?</h1>\s*<p class="body">(.*?)</p>', html, re.DOTALL)
    assert line is not None
    return re.sub(r"<[^>]+>", "", line.group(1))


def test_the_trades_pages_count_line_has_its_space_after_the_colon(client, engine, monkeypatch):
    """rikk's review of 22 Dec, point 2: every rule's trades page read "since 01 Sep 2026:18
    trades". With and without week=, the colon is followed by a space and the count."""
    tid, trips, _ = _trader_and_trips(engine)
    monday, _ = _closed_week(trips)
    rule_id = _rule(engine, tid)
    for which in ("after", "kept"):
        for extra in ("", f"&week={monday.isoformat()}"):
            line = _count_line(
                client.get(f"/rules/trades?rule={rule_id}&which={which}{extra}").text
            )
            assert re.search(r"\d{4}: \d+ trades?\b", line), line
            assert not re.search(r":\S", line), line


def test_without_a_rule_the_page_says_so_and_offers_only_to_set_one(client, engine, monkeypatch):
    _tid, trips, _ = _trader_and_trips(engine)
    _monday, wednesday = _closed_week(trips)
    _on(monkeypatch, wednesday)
    html = client.get(ROUTE).text
    said = words(html)
    assert NO_RULE_HERE in said
    assert NEXT_HEAD in said
    assert 'href="/rules/set"' in html
    assert GONE not in said and KEEP_IT not in said and CHANGE not in said


def test_next_week_is_one_choice_keep_change_or_add_naming_nothing_for_him(
    client, engine, monkeypatch
):
    tid, trips, _ = _trader_and_trips(engine)
    _monday, wednesday = _closed_week(trips)
    _on(monkeypatch, wednesday)
    first = _rule(engine, tid)
    second = _rule(engine, tid, factor="last_hour", value=14)
    html = client.get(ROUTE).text
    said = words(html)
    assert NEXT_HEAD in said
    next_week = html[html.index('data-section="next-week"') :]
    # review point 3: no one tap for all; each rule in force has the card's own Keep it (the same
    # form the card posts, a plain form that works with no script) beside its Change it
    assert GONE not in said and "/week/keep" not in html
    for rule_id, kind in ((first, "most_trades"), (second, "last_hour")):
        form = re.search(
            rf'<form method="post" action="/rules/choice"[^>]*>(?:(?!</form>).)*?'
            rf'name="rule" value="{rule_id}"(?:(?!</form>).)*</form>',
            next_week,
            re.DOTALL,
        )
        assert form is not None, rule_id
        assert 'name="choice" value="keep">Keep it</button>' in form.group(0)
        assert f'href="/rules/set?factor={kind}">Change it</a>' in form.group(0)
        assert 'value="pause"' not in form.group(0)  # keep or change; pausing stays on its card
    assert next_week.count(">Keep it</button>") == 2
    assert next_week.count('href="/rules/set"') == 1  # Set a rule, once
    assert SET_A_RULE in said
    # no value is filled in for him on any way out
    assert "value=" not in "".join(re.findall(r'href="/rules/set[^"]*"', html))


def test_keep_it_keeps_only_that_rule_and_week_keep_is_gone(client, engine, monkeypatch):
    """Review point 3: Keep it beside a rule writes the one keep row the card's Keep it writes, for
    that rule only; POST /week/keep (one keep for every rule) no longer exists."""
    from services.production.api.routes_consent import trader_today

    tid, trips, _ = _trader_and_trips(engine)
    _on(monkeypatch, _closed_week(trips)[1])
    first = _rule(engine, tid)
    second = _rule(engine, tid, factor="last_hour", value=14)
    gone = client.post("/week/keep", data={"csrf_token": token_for(client)}, follow_redirects=False)
    assert gone.status_code in (404, 405)
    html = client.get(ROUTE).text
    assert f'name="rule" value="{first}"' in html  # the form posted below is on the page
    response = client.post(
        "/rules/choice",
        data={"csrf_token": token_for(client), "rule": str(first), "choice": "keep"},
        follow_redirects=False,
    )
    assert response.status_code == 303
    with make_session(engine) as sess:
        kept = sess.execute(
            select(m.RuleChoice.rule_id, m.RuleChoice.choice, m.RuleChoice.on_day).where(
                m.RuleChoice.trader_id == tid
            )
        ).all()
    assert kept == [(first, "keep", trader_today().isoformat())]
    assert second not in {k[0] for k in kept}


KEPT_NEXT = "Kept for next week."  # rikk's review of 22 Dec 11:01, D9 signed there as written
BAD_NEXT = ("https://evil.example", "//x", "/admin", "/week?x=1", "/rules/../admin", "")


def _keep(client, rule_id, **extra):
    data = {"csrf_token": token_for(client), "rule": str(rule_id), "choice": "keep", **extra}
    return client.post("/rules/choice", data=data, follow_redirects=False)


def _next_week_row(html: str, rule_id: int) -> str:
    """The Next week section's form for one rule."""
    next_week = html[html.index('data-section="next-week"') :]
    form = re.search(
        rf'<form method="post" action="/rules/choice"[^>]*>(?:(?!</form>).)*?'
        rf'name="rule" value="{rule_id}"(?:(?!</form>).)*</form>',
        next_week,
        re.DOTALL,
    )
    assert form is not None, rule_id
    return form.group(0)


def test_keep_it_on_your_week_comes_back_to_your_week(client, engine, monkeypatch):
    """rikk's review of 22 Dec 11:01, point 1: Keep it on /week returns to /week, not /rules."""
    tid, trips, _ = _trader_and_trips(engine)
    _on(monkeypatch, _closed_week(trips)[1])
    first = _rule(engine, tid)
    row = _next_week_row(client.get(ROUTE).text, first)
    assert '<input type="hidden" name="next" value="/week">' in row
    response = _keep(client, first, next="/week")
    assert response.status_code == 303
    assert response.headers["location"] == "/week"


def test_back_on_your_week_a_kept_rule_says_so_and_offers_no_second_keep(
    client, engine, monkeypatch
):
    """Review 11:01, point 2: the rule he kept reads "Kept for next week." in place of Keep it,
    with Change it still beside it; the rule he did not keep still offers Keep it."""
    tid, trips, _ = _trader_and_trips(engine)
    _on(monkeypatch, _closed_week(trips)[1])
    first = _rule(engine, tid)
    second = _rule(engine, tid, factor="last_hour", value=14)
    assert KEPT_NEXT not in words(client.get(ROUTE).text)
    assert _keep(client, first, next="/week").status_code == 303
    html = client.get(ROUTE).text
    kept_row, other_row = _next_week_row(html, first), _next_week_row(html, second)
    assert KEPT_NEXT in words(kept_row)
    assert ">Keep it</button>" not in kept_row
    assert 'href="/rules/set?factor=most_trades">Change it</a>' in kept_row
    assert ">Keep it</button>" in other_row and KEPT_NEXT not in words(other_row)
    assert words(html).count(KEPT_NEXT) == 1


def test_a_keep_made_before_the_week_closed_is_not_a_keep_for_next_week(
    client, engine, monkeypatch
):
    """Only a keep chosen on a day after the closed week's Sunday counts; one on that Sunday or
    before was a choice about an earlier week, so Keep it is still offered."""
    tid, trips, _ = _trader_and_trips(engine)
    monday, wednesday = _closed_week(trips)
    _on(monkeypatch, wednesday)
    first = _rule(engine, tid)
    sunday = (monday + timedelta(days=6)).isoformat()
    with make_session(engine) as sess:
        sess.add(
            m.RuleChoice(
                trader_id=tid,
                rule_id=first,
                choice="keep",
                on_day=sunday,
                chosen_at=datetime(2000, 1, 1, tzinfo=UTC),
            )
        )
        sess.commit()
    row = _next_week_row(client.get(ROUTE).text, first)
    assert ">Keep it</button>" in row and KEPT_NEXT not in words(row)


def test_a_next_that_is_not_rules_or_week_goes_to_rules(client, engine, monkeypatch):
    """Review 11:01: redirect only to exactly /rules or /week; anything else goes to /rules, so
    the form is never an open redirect."""
    tid, trips, _ = _trader_and_trips(engine)
    _on(monkeypatch, _closed_week(trips)[1])
    first = _rule(engine, tid)
    for bad in BAD_NEXT:
        response = _keep(client, first, next=bad)
        assert response.status_code == 303, bad
        assert response.headers["location"] == "/rules", bad


def test_the_cards_own_keep_it_on_rules_still_comes_back_to_rules(client, engine, monkeypatch):
    tid, trips, _ = _trader_and_trips(engine)
    _on(monkeypatch, _closed_week(trips)[1])
    first = _rule(engine, tid)
    from services.production.api.app import TEMPLATES

    # the card's form (rules.html and the card both call it with no back) goes back to /rules;
    # the card shows it only when it asks, which this fixture's rule may not, so read the macro
    card_form = str(TEMPLATES.env.get_template("_rule_card.html").module.choices(first, "x"))
    assert '<input type="hidden" name="next" value="/rules">' in card_form
    assert ">Keep it</button>" in card_form and KEPT_NEXT not in card_form
    html = client.get("/rules").text
    assert 'name="next" value="/week"' not in html
    assert html.count('action="/rules/choice"') == html.count('name="next" value="/rules"')
    assert KEPT_NEXT not in words(html)
    assert _keep(client, first, next="/rules").headers["location"] == "/rules"
    assert _keep(client, first).headers["location"] == "/rules"  # no next at all


def test_each_rule_shows_by_its_one_name_in_both_sections(client, engine, monkeypatch):
    """Review point 1 (1375 on main): the rule's own name, as the Rules page shows it, in "Your
    rules this week" and in "Next week"; never its old if-then name."""
    tid, trips, _ = _trader_and_trips(engine)
    _on(monkeypatch, _closed_week(trips)[1])
    _rule(engine, tid)
    html = client.get(ROUTE).text
    rules_part = html[
        html.index('data-section="week-rules"') : html.index('data-section="next-week"')
    ]
    next_part = html[html.index('data-section="next-week"') :]
    assert "At most 1 trade in a day" in words(rules_part)
    assert "At most 1 trade in a day" in words(next_part)
    assert not SECOND_NAME.search(words(html))


def test_the_days_he_wrote_in_his_journal_that_week_each_open_their_day(
    client, engine, monkeypatch
):
    tid, trips, imp_id = _trader_and_trips(engine)
    monday, wednesday = _closed_week(trips)
    _on(monkeypatch, wednesday)
    said = words(client.get(ROUTE).text)
    assert DAYS_HEAD in said and NO_JOURNAL in said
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


def test_home_no_longer_opens_this_page(client, engine, monkeypatch):
    """1452: the week left Home; the Journal's Your week card opens it (walked in
    test_week_in_journal, on a record with day Journals)."""
    _tid, trips, _ = _trader_and_trips(engine)
    _on(monkeypatch, _closed_week(trips)[1])
    home = client.get("/").text
    assert "Your week ›" not in words(home) and f'href="{ROUTE}"' not in home


def test_the_page_names_no_score_grade_streak_cause_or_other_trader(client, engine, monkeypatch):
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


def test_signed_out_the_page_sends_him_to_sign_in(client):
    client.cookies.clear()
    response = client.get(ROUTE, follow_redirects=False)
    assert response.status_code == 303 and response.headers["location"] == "/login"
