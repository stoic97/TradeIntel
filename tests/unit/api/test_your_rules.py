"""TICKET-1350: "Your rules", one place for what he chose (1236 folded in, comment 18842).

The gate is the ticket's description, amended by comment 18844 (rupees only on the trades after the
line, never on whole days) and, for 1236, comment 18843 (P&L on a breach is allowed; never a
saving or "would have"). Every figure below is worked by hand from the rules' own definitions
(``rules.adherence``'s check, the chips' values) and typed before the code ran; the arithmetic is in
the comment beside it. Nothing is read back from the module under test to pin itself.
"""

from __future__ import annotations

import importlib
import importlib.util
import re
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import select

from services.production.api import routes_rules
from services.production.db import models as m
from services.production.db.session import make_session
from services.production.rules import adherence as A
from services.production.rules import chips
from tests.helpers.read_again import send
from tests.helpers.read_again import words as _words
from tests.helpers.upload import CSRF

MODULE = "services.production.rules.your_rules"
CSS = Path("services/production/api/static/css")
IST = timezone(timedelta(hours=5, minutes=30))


def words(page: str) -> str:
    return _words(page).replace(" .", ".")


def home_line(page: str) -> str:
    found = re.search(r'<p class="[^"]*rules-line[^"]*".*?</p>', page, re.DOTALL)
    assert found, "no home line"
    return found.group(0)


def mod():
    assert importlib.util.find_spec(MODULE) is not None, "no your_rules module yet"
    return importlib.import_module(MODULE)


# ---------- the hand-worked fixture: five rules, four trading days ----------


@dataclass(frozen=True)
class T:
    trip_id: str
    trading_day: str
    entry_ts: datetime
    exit_ts: datetime
    net: Decimal
    lots: int = 1

    @property
    def is_loss(self) -> bool:
        return self.net < 0


D1, D2, D3, D4 = "2026-10-01", "2026-10-02", "2026-10-05", "2026-10-06"  # Thu, Fri, Mon, Tue
DAYS = [D1, D2, D3, D4]


def _t(trip_id, day, opened, closed, net, lots=1):
    at = date.fromisoformat(day)
    return T(
        trip_id,
        day,
        datetime(at.year, at.month, at.day, *opened, tzinfo=IST),
        datetime(at.year, at.month, at.day, *closed, tzinfo=IST),
        Decimal(net),
        lots,
    )


TRIPS = [
    _t("a1", D1, (9, 15), (9, 30), -600),
    _t("a2", D1, (9, 45), (10, 0), -500),
    _t("a3", D1, (10, 15), (10, 30), 300, lots=3),
    _t("a4", D1, (14, 10), (14, 20), 200),
    _t("b1", D2, (9, 20), (9, 40), 100),
    _t("b2", D2, (10, 0), (10, 10), -50),
    # D3: no trades
    _t("c1", D4, (15, 5), (15, 10), -700, lots=2),
]
NETS = {t.trip_id: t.net for t in TRIPS}
SET_AT = datetime(2026, 9, 30, 9, 0, tzinfo=IST)


def _rule(i, factor, value):
    return A.Rule(i, factor, value, SET_AT, "2026-09-30", None, chips.FACTORS[factor].words(value))


R1 = _rule(1, "most_trades", 2)  # at most 2 trades in a day
R2 = _rule(2, "day_down", 1)  # stop once down ₹1,000
R3 = _rule(3, "losses_in_a_row", 2)  # stop after 2 losses in a row
R4 = _rule(4, "last_hour", 14)  # no new trade from 14:00
R5 = _rule(5, "most_lots", 2)  # at most 2 lots a trade
RULES = [R1, R2, R3, R4, R5]

# adherence's check, trade by trade (worked by hand):
#  D1 a1 09:15: 1st trade; closed so far 0; run 0; 09h; 1 lot            -> keeps all five
#     a2 09:45: 2nd trade (2<=2); closed a1 -600 > -1000; run 1 < 2; 09h  -> keeps all five
#     a3 10:15: 3rd trade (3>2) BROKE R1; closed -1100 <= -1000 BROKE R2; run 2 BROKE R3; 3 lots
#               BROKE R5; 10h keeps R4
#     a4 14:10: 4th trade BROKE R1; closed -800 > -1000 keeps R2; last closed a3 a win, run 0
#               keeps R3; 14h BROKE R4; 1 lot keeps R5
#  D2 b1, b2: two trades, nothing down a thousand, one loss, before 14:00, 1 lot -> keep all five
#  D4 c1 15:05: 1st trade, 2 lots, nothing closed -> keeps R1 R2 R3 R5; 15h BROKE R4
AFTER = {  # rule id -> (trades after the line, net, made money)
    1: ({"a3", "a4"}, Decimal(500), 2),  # +300 +200; both made money
    2: ({"a3"}, Decimal(300), 1),
    3: ({"a3"}, Decimal(300), 1),
    4: ({"a4", "c1"}, Decimal(-500), 1),  # +200 -700 = -500; one of two made money
    5: ({"a3"}, Decimal(300), 1),
}
STRIP = {  # rule id -> D1, D2, D3, D4
    1: ["broken", "kept", "no-trades", "kept"],
    2: ["broken", "kept", "no-trades", "kept"],
    3: ["broken", "kept", "no-trades", "kept"],
    4: ["broken", "kept", "no-trades", "broken"],
    5: ["broken", "kept", "no-trades", "kept"],
}


def _counts():
    return {c.rule.id: c for c in A.count(RULES, TRIPS)}


@pytest.mark.parametrize("rule_id", [1, 2, 3, 4, 5])
def test_after_the_line_is_exactly_the_governed_trades_that_broke_it(rule_id):
    after = mod().after_the_line(_counts()[rule_id], NETS)
    ids, net, made = AFTER[rule_id]
    assert set(after.trip_ids) == ids
    assert (after.n, after.net, after.made_money) == (len(ids), net, made)
    # a day's earlier trades, which kept the rule, are never in it
    assert not {"a1", "a2"} & set(after.trip_ids)


def test_the_sum_over_every_rule_is_p_and_l_on_rule_breaches_each_trade_once():
    from services.production.rules import rule_adherence

    whole = rule_adherence.reckon(RULES, TRIPS, NETS)
    union: set[str] = set()
    for c in _counts().values():
        union |= set(mod().after_the_line(c, NETS).trip_ids)
    assert union == {"a3", "a4", "c1"}
    # a3 broke four rules and a4 two; each counts once: +300 +200 -700 = -200
    assert sum(NETS[i] for i in union) == whole.breach_pnl == Decimal(-200)


@pytest.mark.parametrize("rule_id", [1, 2, 3, 4, 5])
def test_each_day_is_kept_broken_or_no_trades_from_adherences_own_check(rule_id):
    card = mod().card(_counts()[rule_id], DAYS, NETS)
    assert [d.state for d in card.marks] == STRIP[rule_id]
    assert [d.day for d in card.marks] == DAYS
    # traded under it on D1, D2, D4; R4 broke on two of them, the others on one
    assert card.traded_days == 3
    assert card.kept_days == (1 if rule_id == 4 else 2)


def test_a_rule_set_later_shows_nothing_from_before_its_set_date():
    later = A.Rule(9, "most_trades", 1, datetime(2026, 10, 2, 9, 0, tzinfo=IST), D2, None, "x")
    (c,) = [c for c in A.count([later], TRIPS) if c.rule.id == 9]
    card = mod().card(c, [D2, D3, D4], NETS)
    assert [d.day for d in card.marks] == [D2, D3, D4]
    # b1 is D2's first trade (kept), b2 its second (broke "at most 1"); c1 D4's first (kept)
    after = mod().after_the_line(c, NETS)
    assert set(after.trip_ids) == {"b2"} and after.net == Decimal(-50)
    assert not {t for t in after.trip_ids if t.startswith("a")}


def test_the_day_rows_say_where_each_rule_broke_and_by_which_trade():
    rows = {r.rule.id: r for r in mod().day_rows(list(_counts().values()), D1, TRIPS)}
    # D1's trades in time order: a1 = trade 1, a2 = 2, a3 = 3 (10:15), a4 = 4 (14:10)
    assert (rows[1].state, rows[1].at, rows[1].trade_no) == ("broken", "10:15", 3)
    assert (rows[4].state, rows[4].at, rows[4].trade_no) == ("broken", "14:10", 4)
    # kept on k of n of that day's trades it governed: R1 governed 4, kept 2 (a1, a2)
    assert (rows[1].kept, rows[1].governed) == (2, 4)
    assert (rows[2].kept, rows[2].governed) == (3, 4)
    d2 = mod().day_rows(list(_counts().values()), D2, TRIPS)
    assert {r.state for r in d2} == {"kept"} and len(d2) == 5
    assert mod().day_rows(list(_counts().values()), D3, TRIPS) == []


def test_in_force_today_a_rule_with_no_trade_yet_says_no_trades_yet():
    today = "2026-10-07"
    rows = mod().day_rows(
        list(_counts().values()), today, TRIPS, in_force=mod().in_force(RULES, today)
    )
    assert [r.state for r in rows] == ["no-trades"] * 5
    # newest of each kind that applies today: a one-day rule set today takes its kind's place
    one_day = A.Rule(
        7, "most_trades", 1, datetime(2026, 10, 7, 8, 0, tzinfo=IST), today, today, "x"
    )
    ids = {r.id for r in mod().in_force([*RULES, one_day], today)}
    assert ids == {7, 2, 3, 4, 5}
    assert mod().in_force([*RULES, one_day], "2026-10-08") == sorted(
        RULES, key=lambda r: list(chips.FACTORS).index(r.factor)
    )


def test_the_home_line_lists_breaks_first_then_kept():
    rows = mod().day_rows(list(_counts().values()), D4, TRIPS)
    line = mod().home_line(D4, rows, trades=1)
    assert not line.all_kept
    # R4 (Hour) broke on c1, D4's 1st trade; the four others kept, in the chips' own order
    assert [(r.rule.factor, r.state) for r in line.rows] == [
        ("last_hour", "broken"),
        ("day_down", "kept"),
        ("most_trades", "kept"),
        ("losses_in_a_row", "kept"),
        ("most_lots", "kept"),
    ]
    assert mod().home_line(D2, mod().day_rows(list(_counts().values()), D2, TRIPS), 2).all_kept


def _day_counts(broken_on: list[bool]):
    """One trade a day under "at most 1 lot": a 2-lot trade breaks it that day."""
    rule = A.Rule(1, "most_lots", 1, SET_AT, "2026-09-30", None, "x")
    days, trips = [], []
    day = date(2026, 10, 1)
    for i, broke in enumerate(broken_on):
        while day.weekday() >= 5:
            day += timedelta(days=1)
        iso = day.isoformat()
        days.append(iso)
        at = datetime(day.year, day.month, day.day, 10, 0, tzinfo=IST)
        trips.append(T(f"t{i}", iso, at, at + timedelta(minutes=5), Decimal(10), 2 if broke else 1))
        day += timedelta(days=1)
    (c,) = A.count([rule], trips)
    return mod().card(c, days, {t.trip_id: t.net for t in trips}), days


def test_keep_change_or_pause_is_asked_at_ten_days_with_six_broken():
    card, days = _day_counts([True] * 6 + [False] * 4)  # 10 days, 6 broken
    ask = mod().ask(card, kept_on=None)
    assert (ask.broken, ask.of, ask.since) == (6, 10, days[0])
    assert mod().ask(_day_counts([True] * 6 + [False] * 3)[0], kept_on=None) is None  # 9 days
    assert mod().ask(_day_counts([True] * 5 + [False] * 5)[0], kept_on=None) is None  # 5 broken
    # after Keep, only the days after it count: none yet, so nothing is asked
    assert mod().ask(card, kept_on=days[-1]) is None


def test_the_first_trading_day_of_the_month():
    def weekdays(d: date) -> bool:
        return d.weekday() < 5

    assert mod().first_trading_day_of_month(date(2026, 12, 1), weekdays)  # a Tuesday
    assert not mod().first_trading_day_of_month(date(2026, 12, 2), weekdays)
    assert mod().first_trading_day_of_month(  # 1 Nov 2026 is a Sunday, the 2nd a Monday
        date(2026, 11, 2), weekdays
    )
    assert not mod().first_trading_day_of_month(date(2026, 11, 1), weekdays)


def test_one_loss_in_a_row_is_said_in_the_singular():
    f = chips.FACTORS["losses_in_a_row"]
    assert f.words(1) == "Stop for the day after 1 loss in a row"
    assert f.words(2) == "Stop for the day after 2 losses in a row"


# ---------- through the routes, on the six-trade file ----------
# tests.helpers.read_again.FILE, NIFTY options, no charges (January 2024, before the rate table):
#   02 Jan 09:30 buy 5000 sell 4500 = -500 (trade 1)   10:00 buy 5000 sell 4700 = -300 (trade 2)
#   03 Jan 09:30 buy 5000 sell 5100 = +100 (trade 1)   10:00 sell 6000 buy 5500 = +500 (trade 2)
#   04 Jan 09:30 buy 5000 sell 5040 =  +40 (trade 1)   10:00 buy 5000 sell 5060 =  +60 (trade 2)
# "At most 1 trade in a day", set 01 Jan 2024 (NSE open; no trades): each day's 2nd trade breaks it.
#   After the line: 3 trades, -300 +500 +60 = +260 net, 2 of 3 made money (+500, +60).
#   Kept on 0 of 3 trading days since 01 Jan 2024; the strip: 01 grey, 02 03 04 broken.
#   Governed: 6, under 30, so "Rule adherence appears after 30 governed trades: 6 so far".


def _most_one(engine, screen="standing"):
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader)).one()
        row = m.RuleDeclaration(
            trader_id=trader.id,
            text="At most 1 trade in a day",
            declared_at=datetime(2024, 1, 1, tzinfo=UTC),
            factor="most_trades",
            value=1,
            applies_from="2024-01-01",
            applies_to=None,
            screen=screen,
        )
        sess.add(row)
        sess.commit()
        return row.id


def token(client) -> str:
    return CSRF.search(client.get("/rules/today").text).group(1)


def _section(page: str, heading: str) -> str:
    found = re.search(
        rf'<section[^>]*data-section="{heading}"[^>]*>(.*?)</section>', page, re.DOTALL
    )
    assert found, heading
    return found.group(1)


def _card(page: str) -> str:
    """The first rule's row on "Your rules" (1396), up to its folded Trade by trade."""
    found = re.search(r'<div class="rx-card"[^>]*>(.*?)<details', page, re.DOTALL)
    assert found, "no rule card"
    return found.group(1)


def _block(page: str, name: str) -> str:
    found = re.search(rf'<section[^>]*data-block="{name}"[^>]*>(.*?)</section>', page, re.DOTALL)
    assert found, name
    return found.group(1)


# Since 1396 the tab is one story: the broker line, the title, the challenge hero, "Does keeping
# it pay?" beside "Your rules", his notes before a trade, the quiet links.
ORDER = [
    "rx-line",
    "Your rules</h1>",
    "rx-hero",
    'data-block="pay"',
    'data-block="rules"',
    "rx-more",
]


def test_the_page_is_your_rules_in_the_gates_order(client, engine):
    send(client)
    _most_one(engine)
    page = client.get("/rules").text
    assert "<h1" in page and "Your rules</h1>" in page
    places = [page.index(k) for k in ORDER]
    assert places == sorted(places)


def test_the_card_has_its_parts(client, engine):
    """Since 1396 the card is its name, the days he traded and kept it, the choices and since
    when: no day strip and no after-the-line figure (the trades page still prints them)."""
    send(client)
    rid = _most_one(engine)
    card = _card(client.get("/rules").text)
    said = words(card)
    assert said.startswith("At most 1 trade in a day")
    assert "0 of 3 days you traded, kept" in said  # broken on 02, 03 and 04 Jan
    assert "since 01 Jan 2024" in said
    assert "day-strip" not in card and "After the line" not in said
    assert f'name="rule" value="{rid}"' in card


def test_from_a_hero_screen_the_card_says_so(client, engine):
    send(client)
    _most_one(engine, screen="behaviour")
    # Since 1396 the card no longer says where he set it: one name, its days, since when.
    said = words(_card(client.get("/rules").text))
    assert said.startswith("At most 1 trade in a day")
    assert "From:" not in said


def test_no_trade_after_the_line_says_so(client, engine):
    send(client)
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader)).one()
        sess.add(
            m.RuleDeclaration(
                trader_id=trader.id,
                text="x",
                declared_at=datetime(2024, 1, 1, tzinfo=UTC),
                factor="most_trades",
                value=2,
                applies_from="2024-01-01",
                applies_to=None,
                screen="standing",
            )
        )
        sess.commit()
    said = words(_card(client.get("/rules").text))
    assert "3 of 3 days you traded, kept" in said and "since 01 Jan 2024" in said
    assert "after the line" not in said.lower()  # 1396: no after-the-line figure on the card


def test_the_after_the_line_trades_page_prints_what_the_card_counted(client, engine):
    send(client)
    rid = _most_one(engine)
    said = words(client.get(f"/rules/trades?rule={rid}&which=after").text)
    assert "3 trades" in said
    for net in ("−₹300", "+₹500", "+₹60"):
        assert net in said
    assert "−₹500" not in said and "+₹100" not in said  # each day's first trade kept it


def test_across_your_rules_counts_as_the_kept_page(client, engine):
    send(client)
    _most_one(engine)
    across = words(_block(client.get("/rules").text, "pay"))  # 1399: "Does keeping it pay?"
    kept = words(client.get("/rules/kept").text)
    assert "Not enough trades yet: 6 of 30 trades" in kept  # 3 kept and 3 broke on the card
    # the three breaches, -300 +500 +60, on both pages
    assert "Broke it 3 trades Total +₹260" in across
    assert "+₹260 on the 3 trades that broke a rule" in kept
    # the three that kept it, -500 +100 +40
    assert "Kept the rule 3 trades Total \u2212₹360" in across


def test_today_says_no_trades_yet_and_a_day_says_where_it_broke(client, engine, monkeypatch):
    send(client)
    _most_one(engine)
    monkeypatch.setattr(routes_rules, "trader_today", lambda: date(2024, 1, 5))
    # Since 1396 the tab draws a day, today included, only when it is asked for
    today = words(_section(client.get("/rules?day=2024-01-05").text, "today"))
    assert "At most 1 trade in a day No trades yet" in today
    monkeypatch.setattr(routes_rules, "trader_today", lambda: date(2024, 1, 3))
    page = client.get("/rules?day=2024-01-03").text
    today = words(_section(page, "today"))
    assert "Broken at 10:00 · trade 2" in today
    day = words(_section(client.get("/rules?day=2024-01-02").text, "today"))
    assert day.startswith("02 Jan 2024")
    assert "Broken at 10:00 · trade 2 · kept on 1 of 2 trades" in day
    # the trades in time order, and the ways on: that day's Journal, Before the session
    table = day[day.index("Rule broken") :]
    assert table.index("09:30") < table.index("10:00")
    day_page = client.get("/rules?day=2024-01-02").text
    assert 'href="/rules/today"' in _section(day_page, "today")
    # his Journal of the day, or the day's page; never the Journal list (TICKET-1441)
    assert re.search(r'href="(/journals/\d+|/mirror/day/2024-01-02)"', _section(day_page, "today"))


def test_a_day_with_no_trades_says_so_in_one_line(client, engine):
    send(client)
    _most_one(engine)
    day = words(_section(client.get("/rules?day=2024-01-01").text, "today"))
    assert "No trades on 01 Jan 2024." in day


def test_home_says_the_latest_complete_day_once(client, engine):
    send(client)  # no export date: 04 Jan may still be open, so 03 Jan is the latest complete
    _most_one(engine)
    home = client.get("/").text
    line = re.search(r'<p class="[^"]*rules-line[^"]*".*?</p>', home, re.DOTALL)
    assert line, "no home line"
    said = words(line.group(0))
    assert said == "03 Jan 2024: At most 1 trade in a day broken at trade 2"
    assert 'href="/rules?day=2024-01-03#day"' in line.group(0)
    assert home.count("rules-line") == 1


def test_home_waits_for_the_close_and_counts_the_days_trades(client, engine):
    send(client, export_date="2024-01-05")  # the export ran after 04 Jan, so it is complete
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader)).one()
        sess.add(
            m.RuleDeclaration(
                trader_id=trader.id,
                text="x",
                declared_at=datetime(2024, 1, 1, tzinfo=UTC),
                factor="most_trades",
                value=2,
                applies_from="2024-01-01",
                applies_to=None,
                screen="standing",
            )
        )
        sess.commit()
    said = words(home_line(client.get("/").text))
    assert said == "04 Jan 2024: 1 rule, kept · 2 trades"


def test_the_bottom_bar_has_rules_between_journal_and_account(client, engine):
    send(client)
    tabs = re.findall(
        r'<a class="bottom-nav__item" href="([^"]+)"[^>]*>([^<]+)'
        r'(?:<span class="nav-due"[^>]*></span>)?</a>',  # the Journal tab's count
        client.get("/journals").text,
    )
    assert tabs == [
        ("/", "Home"),
        ("/mirror", "Scope"),
        ("/journals", "Journal"),
        ("/rules", "Rules"),
        ("/account", "Account"),
    ]
    app = (CSS / "app.css").read_text(encoding="utf-8")
    assert ".bottom-nav { grid-template-columns: repeat(5, minmax(0, 1fr)); }" in app


# Hero screens left this list: they mark Scope (1483's ruling, comment 19490, amending 1350's gate
# line 6 for hero screens only; pinned in test_hero_tab_marks_scope).
@pytest.mark.parametrize(
    "url",
    ["/rules", "/rules/set", "/rules/today", "/challenge", "/rules/kept"],
)
def test_rules_is_the_current_item_on_its_pages(client, engine, url):
    send(client)
    page = client.get(url).text
    assert re.findall(r'href="([^"]+)" aria-current="page"', page) == ["/rules"], url


def test_pause_ends_the_rule_today_and_keeps_its_period(client, engine, monkeypatch):
    send(client)
    rid = _most_one(engine)
    monkeypatch.setattr(routes_rules, "trader_today", lambda: date(2024, 1, 3))
    r = client.post(
        "/rules/choice",
        data={"rule": str(rid), "choice": "pause", "csrf_token": token(client)},
        follow_redirects=False,
    )
    assert r.status_code == 303
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader)).one()
        (rule,) = routes_rules._rules(sess, trader)
        assert rule.applies_to == "2024-01-03"
    page = client.get("/rules").text
    assert 'class="rx-card"' not in page  # no standing card for it now
    # Since 1396 Earlier rules is folded at the tab's foot
    earlier = words(_section(page, "earlier"))
    assert "At most 1 trade in a day" in earlier
    assert "Counted from 01 Jan 2024 to 03 Jan 2024" in earlier


def test_a_choice_on_someone_elses_or_no_rule_is_refused(client, engine):
    send(client)
    bad = client.post(
        "/rules/choice", data={"rule": "999", "choice": "pause", "csrf_token": token(client)}
    )
    assert bad.status_code == 404
    rid = _most_one(engine)
    odd = client.post(
        "/rules/choice", data={"rule": str(rid), "choice": "drop", "csrf_token": token(client)}
    )
    assert odd.status_code == 400


BANNED = (
    "streak",
    "score",
    "grade",
    "badge",
    "level",
    "discipline",
    "clean",
    "perfect",
    "failed",
    "violation",
    "slip",
    "tilt",
    "would have",
    "if you had followed",
    "you should",
    "great job",
    "well done",
    "traders like you",
    "top %",
)


def test_the_words_guard(client, engine, monkeypatch):
    send(client)
    _most_one(engine)
    monkeypatch.setattr(routes_rules, "trader_today", lambda: date(2024, 1, 3))
    pages = [
        client.get("/rules").text,
        client.get("/rules?day=2024-01-02").text,
        client.get("/rules/trades?rule=1&which=after").text,
    ]
    line = home_line(client.get("/").text)
    for text in [*(re.search(r"<main.*</main>", p, re.S)[0] for p in pages), line]:
        said = words(text).lower()
        for word in BANNED:
            assert not re.search(rf"\b{re.escape(word)}", said), word
        assert "saving" not in said and "saved" not in said and "cost you" not in said


def test_empty_sections_are_one_line_with_their_way_in(client, engine):
    """Since 1396 there is no empty card: with no rule, the hero (its own way in: Set a rule)
    and the quiet links."""
    send(client)
    page = client.get("/rules").text
    hero = re.search(r"<section[^>]*rx-hero.*?</section>", page, re.DOTALL).group(0)
    assert 'href="/rules/set"' in hero
    more = re.search(r"<nav[^>]*rx-more.*?</nav>", page, re.DOTALL).group(0)
    assert 'href="/rules/click"' in more and 'href="/rules/today"' in more
    assert 'data-block="pay"' not in page and 'data-block="rules"' not in page


def test_before_a_click_and_what_you_told_us_show_his_latest(client, engine):
    send(client)
    client.post(
        "/rules/click", data={"book": "Other", "reason": "News", "csrf_token": token(client)}
    )
    client.post(
        "/scope/hero/clock/feedback", data={"answer": "accurate", "csrf_token": token(client)}
    )
    page = client.get("/rules").text
    assert "Other · News" in words(_block(page, "notes"))
    # Since 1396 "What you told us" left the tab (it has no page of its own); his answer is kept.
    assert "What you told us" not in words(page)
    with make_session(engine) as sess:
        assert sess.scalars(select(m.HeroFeedback.screen)).all() == ["clock"]
