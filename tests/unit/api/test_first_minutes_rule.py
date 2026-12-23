"""TICKET-1366: a new checkable rule kind, "No trades in the first N minutes".

Sources, each independent of the code under test:
- the gate and build lines of the ticket's description (N from 5 to 120, default 30; the window
  from his exchange session's open, NSE 09:15, MCX the morning open with the evening counted as
  the same session; a trade opened inside the window breaks it, a day with no trades in the
  window keeps it, a day with no trades isn't counted; "after the line" counts the trades
  opened inside the window);
- the words, as signed in the founder's D9 comment 18926 on the Home ticket:
  "No trades in the first N minutes", where N is the rule's value, as every N on that list (the
  founder's ruling on this PR): a set rule reads with its value, the kind before a value is chosen
  reads "No trades in the first … minutes", and a literal "first N minutes" never reaches a page;
- every figure below is worked by hand on a made-up record and typed before the code ran; the
  arithmetic is in the comment beside it.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from html import unescape
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import select

from services.production.db import models as m
from services.production.db.session import make_session
from services.production.mirror import metrics as mx
from services.production.rules import adherence as A
from services.production.rules import chips, rule_adherence
from services.production.rules import your_rules as YR
from tests.helpers.read_again import send
from tests.helpers.upload import CSRF

IST = ZoneInfo("Asia/Kolkata")
KIND = "first_minutes"
SIGNED = "No trades in the first N minutes"  # comment 18926, as signed; N is the value
UNCHOSEN = "No trades in the first … minutes"  # the founder's ruling on this PR: no value yet
LITERAL_N = "first N minutes"  # must never reach a page

D1, D2, D3, D4, D5 = "2026-10-05", "2026-10-06", "2026-10-07", "2026-10-08", "2026-10-09"
DAYS = [D1, D2, D3, D4, D5]  # Mon..Fri; D3 has no trades


def _trip(trip_id: str, symbol: str, day: str, hh: int, mm: int, net: int) -> mx.Trip:
    y, mo, d = map(int, day.split("-"))
    opened = datetime(y, mo, d, hh, mm, tzinfo=IST)
    return mx.Trip(
        trip_id=trip_id,
        symbol=symbol,
        trading_day=day,
        entry_ts=opened,
        exit_ts=opened + timedelta(minutes=5),
        holding_seconds=300,
        net=Decimal(net),
        lots=1,
        risk_unit_source=mx.s.RiskUnitSourceV1.PREMIUM_PAID,
    )


# A made-up record: NIFTY (NSE, opens 09:15) and CRUDEOIL (MCX, opens 09:00, evening the same
# session). XYZ is a symbol no exchange profile gives an open for.
TRIPS = [
    _trip("n1", "NIFTY", D1, 9, 20, -400),
    _trip("m1", "CRUDEOIL", D1, 9, 29, -150),
    _trip("n2", "NIFTY", D1, 9, 44, 100),
    _trip("n3", "NIFTY", D1, 9, 45, 250),
    _trip("m2", "CRUDEOIL", D2, 9, 30, 200),
    _trip("n4", "NIFTY", D2, 10, 0, 50),
    _trip("m3", "CRUDEOIL", D2, 18, 10, -300),
    _trip("m4", "CRUDEOIL", D4, 9, 5, 600),
    _trip("x1", "XYZ", D5, 9, 20, 70),
]
NETS = {t.trip_id: t.net for t in TRIPS}
SET_AT = datetime(2026, 10, 1, 8, 0, tzinfo=IST)


def _rule(rid: int, factor: str, value: int) -> A.Rule:
    return A.Rule(rid, factor, value, SET_AT, "2026-10-01", None, f"{factor} {value}")


FM30 = _rule(1, KIND, 30)
FM15 = _rule(2, KIND, 15)
MT2 = _rule(3, "most_trades", 2)

# By hand, "no trades in the first 30 minutes":
#  D1 NSE window 09:15-09:45 (09:45 itself is outside), MCX window 09:00-09:30
#     n1 NIFTY 09:20 inside  -> BROKE      m1 CRUDEOIL 09:29 inside -> BROKE
#     n2 NIFTY 09:44 inside  -> BROKE      n3 NIFTY 09:45 outside   -> kept
#  D2 m2 CRUDEOIL 09:30 outside -> kept; n4 NIFTY 10:00 -> kept; m3 CRUDEOIL 18:10, the evening of
#     the same session, outside -> kept. A day with no trades in the window: kept.
#  D3 no trades: not counted.
#  D4 m4 CRUDEOIL 09:05 inside -> BROKE
#  D5 x1 XYZ: no profile gives an open, so the rule cannot judge it: not governed; no trades.
KEPT30 = {"n1": False, "m1": False, "n2": False, "n3": True, "m2": True, "n4": True, "m3": True}
KEPT30["m4"] = False
STRIP30 = ["broken", "kept", "no-trades", "broken", "no-trades"]
# After the line: n1, m1, n2, m4 = -400 -150 +100 +600 = +150; made money: n2, m4 = 2
AFTER30 = ({"n1", "m1", "n2", "m4"}, Decimal(150), 2)

# By hand, "no trades in the first 15 minutes": NSE 09:15-09:30, MCX 09:00-09:15
#  D1 n1 09:20 BROKE; m1 09:29 (MCX, past 09:15) kept; n2 09:44 kept; n3 kept
#  D2 all kept; D4 m4 09:05 BROKE
#  After the line: n1, m4 = -400 +600 = +200; made money: m4 = 1
STRIP15 = ["broken", "kept", "no-trades", "broken", "no-trades"]
AFTER15 = ({"n1", "m4"}, Decimal(200), 1)


def _counts(rules):
    return {c.rule.id: c for c in A.count(rules, TRIPS)}


# ---------- the kind ----------


def test_the_kind_is_checkable_with_n_from_5_to_120():
    f = chips.FACTORS[KIND]
    assert min(f.values) == 5 and max(f.values) == 120
    assert 30 in f.values
    assert chips.FIRST_MINUTES_DEFAULT == 30  # the ticket's default
    assert all(5 <= v <= 120 for v in f.values)


def test_the_words_are_the_signed_words_token_for_token():
    f = chips.FACTORS[KIND]
    for v in f.values:
        assert f.words(v) == SIGNED.replace(" N ", f" {v} ")
    assert f.label == UNCHOSEN
    # a set rule is named by its one name, value and all, wherever it is shown (1375)
    assert chips.name(KIND, 30, "x") == "No trades in the first 30 minutes"
    for v in f.values:
        assert LITERAL_N not in f.words(v) and LITERAL_N not in f.chip(v)
    # no second name: the card reads the rule's own words
    assert not hasattr(f, "if_then")


# ---------- gate 1: kept/broken per day and after the line, exact ----------


def test_each_trade_is_kept_or_broken_from_its_own_exchanges_open():
    c = _counts([FM30])[1]
    assert {ch.trip_id: ch.kept for ch in c.trades} == KEPT30
    assert "x1" not in {ch.trip_id for ch in c.trades}  # no open known: never judged


def test_n_is_the_rules_own_value():
    c = _counts([FM15])[2]
    broke = {ch.trip_id for ch in c.trades if not ch.kept}
    assert broke == {"n1", "m4"}


@pytest.mark.parametrize(
    ("rule", "strip", "after"), [(FM30, STRIP30, AFTER30), (FM15, STRIP15, AFTER15)]
)
def test_the_day_strip_and_after_the_line_are_exact(rule, strip, after):
    count = _counts([rule])[rule.id]
    card = YR.card(count, DAYS, NETS)
    assert [mk.state for mk in card.marks] == strip
    ids, net, made = after
    line = YR.after_the_line(count, NETS)
    assert set(line.trip_ids) == ids
    assert (line.n, line.net, line.made_money) == (len(ids), net, made)
    # D1 and D2 and D4 had trades under it: 3 traded days, 1 kept (D2)
    assert (card.traded_days, card.kept_days, card.broken_days) == (3, 1, 2)


def test_the_day_row_says_where_it_broke_and_by_which_trade():
    rows = {r.rule.id: r for r in YR.day_rows(list(_counts([FM30]).values()), D1, TRIPS)}
    # D1 in time order: n1 09:20 = trade 1, m1 = 2, n2 = 3, n3 = 4; only n3 kept
    assert (rows[1].state, rows[1].at, rows[1].trade_no) == ("broken", "09:20", 1)
    assert (rows[1].kept, rows[1].governed) == (1, 4)


# ---------- gate 2: the 1350 totals still add up, each trade once ----------


def test_the_totals_add_up_with_each_trade_counted_once_across_rules():
    # "At most 2 trades in a day" beside it, by hand, trades in time order each day:
    #  D1 n1 1st, m1 2nd kept; n2 3rd, n3 4th BROKE.  D2 m2, n4 kept; m3 3rd BROKE.
    #  D4 m4 kept.  D5 x1 kept (a trade count judges every trade).
    rules = [FM30, MT2]
    counts = _counts(rules)
    mt_after = YR.after_the_line(counts[3], NETS)
    assert set(mt_after.trip_ids) == {"n2", "n3", "m3"}
    assert mt_after.net == Decimal(50)  # +100 +250 -300
    whole = rule_adherence.reckon(rules, TRIPS, NETS)
    # governed by at least one rule: all nine trades
    assert whole.governed == 9
    # kept every rule: m2, n4, x1
    assert whole.kept == 3 and whole.broke == 6
    # the union {n1, m1, n2, n3, m3, m4}, n2 once though it broke both:
    # -400 -150 +100 +250 -300 +600 = +100
    assert whole.breach_pnl == Decimal(100)
    union = set(YR.after_the_line(counts[1], NETS).trip_ids) | set(mt_after.trip_ids)
    assert sum(NETS[i] for i in union) == whole.breach_pnl
    # the two cards' own sums (+150 and +50) are each the rule's; n2 sits in both
    assert YR.after_the_line(counts[1], NETS).net + mt_after.net == Decimal(200)
    (n2,) = [g for g in whole.trades if g.trip_id == "n2"]
    assert len(n2.broke) == 2


# ---------- the Your focus offer ----------


def test_your_focus_offers_it_only_when_the_first_30_minutes_is_worse_per_trade():
    from services.production.api import numbers as N

    # first 30 minutes (by the clock's own split, 30 minutes from each open):
    #   n1 -400, m1 -150, n2 +100, m4 +600 = +150 on 4 trades = +37.5 a trade
    # the rest: n3 +250, m2 +200, n4 +50, m3 -300 = +200 on 4 = +50 a trade; x1 is apart
    assert N.first_minutes_offer(TRIPS, NETS) == (KIND, 30)
    better = [t for t in TRIPS if t.trip_id != "n1"]
    # without n1: +550 on 3 = +183.3 a trade against +50: not worse, nothing offered
    assert N.first_minutes_offer(better, NETS) is None
    assert N.first_minutes_offer([t for t in TRIPS if t.trip_id in {"n3", "m3"}], NETS) is None


# ---------- through the routes: Set a rule, Your rules, the clock's rule place ----------
# tests.helpers.read_again.FILE, NIFTY options, no charges:
#   02 Jan 09:30 -500 (trade 1)  10:00 -300 (trade 2)
#   03 Jan 09:30 +100            10:00 +500
#   04 Jan 09:30  +40            10:00  +60
# "No trades in the first 30 minutes", NSE window 09:15-09:45: each day's 09:30 trade breaks it.
#   After the line: 3 trades, -500 +100 +40 = -360 net, 2 of 3 made money (+100, +40).
#   Kept on 0 of 3 trading days since 01 Jan 2024.


def _words(html: str) -> str:
    said = re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", " ", html))).strip()
    return re.sub(r" ([,.:])", r"\1", said)


def _main(html: str) -> str:
    return html.split("<main", 1)[1].split("</main>", 1)[0]


def _first_thirty(engine, screen: str = "standing") -> int:
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader)).one()
        row = m.RuleDeclaration(
            trader_id=trader.id,
            text="No trades in the first 30 minutes",
            declared_at=datetime(2024, 1, 1, tzinfo=UTC),
            factor=KIND,
            value=30,
            applies_from="2024-01-01",
            applies_to=None,
            screen=screen,
        )
        sess.add(row)
        sess.commit()
        return row.id


def test_your_rules_shows_the_kind_with_its_days_and_after_the_line(client, engine):
    send(client)
    _first_thirty(engine)
    page = client.get("/rules").text
    # Since 1396 the rule is a row of "Your rules": its name, the days he traded and kept it, and
    # since when; the trades after its line open on its own trades page.
    card = re.search(r'<div class="rx-card"[^>]*>(.*?)<details', page, re.S)
    said = _words(card.group(1))
    assert said.startswith("No trades in the first 30 minutes")
    assert "0 of 3 days you traded, kept" in said and "since 01 Jan 2024" in said
    rid = re.search(r'name="rule" value="(\d+)"', card.group(1)).group(1)
    after = _words(client.get(f"/rules/trades?rule={rid}&which=after").text)
    assert "3 trades" in after


def test_set_a_rule_offers_the_kind_and_saves_only_its_own_values(client, engine):
    send(client)
    plain = _main(client.get("/rules/set").text)
    assert f'href="/rules/set?factor={KIND}"' in plain
    assert UNCHOSEN in _words(plain)
    chosen = _main(client.get(f"/rules/set?factor={KIND}").text)
    for v in chips.FACTORS[KIND].values:
        assert f"No trades in the first {v} minutes" in _words(chosen)
    token = CSRF.search(client.get("/rules/today").text).group(1)
    for bad in ("4", "121", "25", "0"):
        r = client.post("/rules/set", data={"factor": KIND, "value": bad, "csrf_token": token})
        assert r.status_code == 400, bad
    r = client.post(
        "/rules/set",
        data={"factor": KIND, "value": "30", "csrf_token": token},
        follow_redirects=False,
    )
    assert r.status_code == 303
    with make_session(engine) as sess:
        row = sess.scalars(select(m.RuleDeclaration)).one()
        assert (row.factor, row.value, row.text) == (KIND, 30, "No trades in the first 30 minutes")


def test_the_clocks_rule_place_opens_set_a_rule_with_the_kind_among_its_own(client, engine):
    send(client)
    opened = _main(client.get("/rules/set?back=/scope/hero/clock").text)
    own = re.findall(r'<input type="hidden" name="factor" value="([\w_]+)">', opened)
    assert own[:2] == ["last_hour", KIND]
    _first_thirty(engine, screen="clock")
    place = client.get("/scope/hero/clock").text
    rules_part = place[place.index('data-hero-part="rule"') :]
    assert "No trades in the first 30 minutes" in _words(rules_part)


def test_no_banned_word_on_the_pages_that_carry_the_kind(client, engine):
    send(client)
    _first_thirty(engine)
    banned = ("would have", "could have", "saved", "cost you", "well done", "great", "streak")
    for url in ("/rules", f"/rules/set?factor={KIND}", "/rules/set?back=/scope/hero/clock"):
        said = _words(_main(client.get(url).text)).lower()
        for word in banned:
            assert word not in said, (url, word)


def test_homes_rule_line_names_the_rule_with_its_value(client, engine):
    send(client)  # no export date: 04 Jan may still be open, so 03 Jan is the latest complete
    _first_thirty(engine)
    home = client.get("/").text
    line = re.search(r'<p class="[^"]*rules-line[^"]*".*?</p>', home, re.S)
    # 03 Jan: its 09:30 trade is its first, inside 09:15-09:45: broken at trade 1
    assert (
        _words(line.group(0)) == "03 Jan 2024: No trades in the first 30 minutes broken at trade 1"
    )


def test_no_page_ever_prints_a_literal_first_n_minutes(client, engine, monkeypatch):
    from datetime import date

    from services.production.api import routes_rules

    send(client)
    rid = _first_thirty(engine, screen="clock")
    monkeypatch.setattr(routes_rules, "trader_today", lambda: date(2024, 1, 3))
    urls = [
        "/",
        "/rules",
        "/rules?day=2024-01-02",
        "/rules/today",
        "/rules/kept",
        f"/rules/trades?rule={rid}&which=after",
        "/rules/set",
        f"/rules/set?factor={KIND}",
        "/rules/set?back=/scope/hero/clock",
        "/scope/hero/clock",
    ]
    for url in urls:
        r = client.get(url)
        assert r.status_code == 200, url
        assert LITERAL_N not in _words(r.text), url
        assert LITERAL_N not in r.text, url
