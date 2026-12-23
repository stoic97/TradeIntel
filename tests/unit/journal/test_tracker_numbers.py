"""The Journal's tracker: numbers only his look-back taps can make [TICKET-1388].

Gate (approved by rikk, 22 Dec 2026):
1. "Ended at your stop or target" = of his trades answered "How did it end?" with At my stop / At my
   target / I closed it, the share at stop or target, per 100, over his last 10 days looked back
   at. "Remembered why" = of his trades answered "What was the trade?", the share not "Don't
   remember", per 100, same window. Each shows only from 10 answers of its question.
2. The up/down "from N" compares those last 10 days against all his look-back days before
   them, and shows only once he has 11 or more days looked back at; until then the line reads
   "Up or down shows after {n} more days looked back at".
3. "How your trades ended" shows both sides' trade counts (all answers so far), and "{n} made
   money" on each side only when each side holds 10 or more trades; until then one line. His
   reason is never set beside a result (fields.COUNTED, ask never score, 12 Nov).
4. "What you called your trades": each reason's share of named trades, "Don't remember" left
   out; the "{a}% -> {b}% lately" comparison only when both the last 10 days and the days before
   hold 10 or more named trades. Below 10 named trades it says how many more are needed.
5. Every locked number says which question to answer, how many more, and what it then shows
   (the D9 sentences). Nothing is stored: every figure is counted when the page is read.

Every expected value below is worked by hand from the gate, in the comment beside it, before
the module was run. Every trade, day and rupee is made up. A "day looked back at" is a trading
day with at least one answered trade on it.
"""

from __future__ import annotations

import ast
import dataclasses
import re
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path

from services.production.journal import fields
from services.production.journal import tracker as tr
from services.production.mirror.metrics import Trip
from services.shared.schemas import scope_v1 as s
from tests.helpers.no_claims import NEVER_USED

# Made-up trading days, oldest first: D[0] .. D[11].
D = [f"2026-03-{d:02d}" for d in (2, 3, 4, 5, 6, 9, 10, 11, 12, 13, 16, 17)]


def _trip(tid: str, day: str, net: int, k: int = 0) -> Trip:
    entry = datetime.fromisoformat(f"{day}T10:00:00") + timedelta(minutes=5 * k)
    return Trip(
        trip_id=tid,
        symbol="OPT",
        trading_day=day,
        entry_ts=entry,
        exit_ts=entry + timedelta(minutes=2),
        holding_seconds=120,
        net=Decimal(net),
        lots=1,
        risk_unit_source=s.RiskUnitSourceV1.PREMIUM_PAID,
    )


# ---------- The window scenario: 12 days looked back at ----------
#
# D[0]: a1 stop / reason dont_remember, a2 closed / reason setup      (before the window)
# D[1]: b1 closed, b2 closed                                         (before the window)
# D[2]..D[11]: one trade each (w2..w11), the last 10 days looked back at:
#   exit:   stop, target, closed, stop, closed, target, closed, expiry, stop, dont_remember
#   reason: setup, setup, dont_remember, tip, saw_moving, setup, dont_remember, win_back, setup, be_in
WINDOW_EXITS = (
    "stop",
    "target",
    "closed",
    "stop",
    "closed",
    "target",
    "closed",
    "expiry",
    "stop",
    "dont_remember",
)
WINDOW_REASONS = (
    "setup",
    "setup",
    "dont_remember",
    "tip",
    "saw_moving",
    "setup",
    "dont_remember",
    "win_back",
    "setup",
    "be_in",
)


def _window_scenario():
    record = [
        _trip("a1", D[0], -300, 0),
        _trip("a2", D[0], 200, 1),
        _trip("b1", D[1], 150, 0),
        _trip("b2", D[1], -50, 1),
    ]
    given = {
        "a1": {"exit_how": "stop", "reason": "dont_remember"},
        "a2": {"exit_how": "closed", "reason": "setup"},
        "b1": {"exit_how": "closed"},
        "b2": {"exit_how": "closed"},
    }
    for i in range(10):
        tid = f"w{i + 2}"
        record.append(_trip(tid, D[i + 2], 100 if i % 2 else -100))
        given[tid] = {"exit_how": WINDOW_EXITS[i], "reason": WINDOW_REASONS[i]}
    return record, given


def test_ended_by_your_plan_is_counted_over_the_last_ten_days_looked_back_at():
    record, given = _window_scenario()
    t = tr.count(record, given)
    # Window D[2]..D[11]: counted exits (stop/target/closed) = 10 - expiry - dont_remember = 8;
    # at stop or target = stop, target, stop, target, stop = 5. 5/8 = 62.5 -> 63 (half up).
    assert t.plan.now == 63
    # Shows: counted exits in all = 8 + a1, a2, b1, b2 = 12, at least 10.
    assert t.plan.shown and t.plan.need == 0
    assert t.days == 12


def test_ended_by_your_plan_moves_against_the_days_before_the_window():
    record, given = _window_scenario()
    t = tr.count(record, given)
    # Before: a1 stop, a2 closed, b1 closed, b2 closed -> 1 of 4 = 25. 63 > 25: up, "from 25".
    assert t.plan.before == 25
    assert t.plan.trend == "up"
    assert t.trend_need == 0


def test_remembered_why_is_the_share_not_dont_remember_in_the_window():
    record, given = _window_scenario()
    t = tr.count(record, given)
    # Window reason answers: 10, of them dont_remember 2 -> 8/10 = 80.
    assert t.remembered.now == 80
    # Shows: reason answers in all = 10 + a1 + a2 = 12, at least 10.
    assert t.remembered.shown and t.remembered.need == 0
    # Before: a1 dont_remember, a2 setup -> 1 of 2 = 50. 80 > 50: up.
    assert t.remembered.before == 50
    assert t.remembered.trend == "up"


def test_down_and_same_as_before():
    record, given = _window_scenario()
    # Before the window, make all four exits at stop or target: 4/4 = 100 before, 63 now: down.
    for tid in ("a2", "b1", "b2"):
        given[tid] = {**given[tid], "exit_how": "target"}
    t = tr.count(record, given)
    assert (t.plan.now, t.plan.before, t.plan.trend) == (63, 100, "down")
    # Reason before: a1 setup, a2 setup -> 2/2 = 100; set the window to 10 named of 10 -> 100: same.
    given["a1"] = {**given["a1"], "reason": "setup"}
    for i in range(10):
        given[f"w{i + 2}"] = {**given[f"w{i + 2}"], "reason": "tip"}
    t = tr.count(record, given)
    assert (t.remembered.now, t.remembered.before, t.remembered.trend) == (100, 100, "same")


def test_up_or_down_waits_for_eleven_days_looked_back_at():
    record, given = _window_scenario()
    # Only the window's ten days: drop D[0] and D[1].
    for tid in ("a1", "a2", "b1", "b2"):
        del given[tid]
    # Two more counted exits on D[2] so the number still shows: closed, closed.
    record += [_trip("x1", D[2], 10, 1), _trip("x2", D[2], 10, 2)]
    given["x1"] = {"exit_how": "closed"}
    given["x2"] = {"exit_how": "closed"}
    t = tr.count(record, given)
    # 10 days looked back at; counted exits 8 + 2 = 10, at plan 5 -> 50.
    assert t.days == 10
    assert t.plan.shown and t.plan.now == 50
    # Up or down needs 11 days: 1 more.
    assert t.trend_need == 1
    assert t.plan.trend is None and t.plan.before is None
    assert tr.say(tr.TREND_SOON, t.trend_need) == "Up or down shows after 1 more day looked back at"
    assert tr.say(tr.TREND_SOON, 4) == "Up or down shows after 4 more days looked back at"


# ---------- Locked: fewer than 10 answers of its question ----------


def test_ended_by_your_plan_is_locked_below_ten_counted_answers():
    record = [_trip(f"t{i}", D[i], 100, 0) for i in range(11)]
    exits = (
        "stop",
        "closed",
        "target",
        "closed",
        "closed",
        "stop",
        "closed",
        "closed",
        "stop",
        "expiry",
        "dont_remember",
    )
    given = {f"t{i}": {"exit_how": e} for i, e in enumerate(exits)}
    t = tr.count(record, given)
    # Counted answers: 11 - expiry - dont_remember = 9 -> 1 more.
    assert not t.plan.shown and t.plan.now is None
    assert t.plan.need == 1
    # No reason answered at all: 10 more.
    assert not t.remembered.shown and t.remembered.need == 10


def test_a_number_shows_from_exactly_ten_answers():
    record = [_trip(f"t{i}", D[0], 100, i) for i in range(10)]
    given = {f"t{i}": {"exit_how": "stop" if i < 3 else "closed"} for i in range(10)}
    t = tr.count(record, given)
    # 10 counted answers on one day: shows; 3 of 10 = 30.
    assert t.plan.shown and t.plan.now == 30 and t.plan.need == 0
    # One day looked back at: up or down after 10 more.
    assert t.trend_need == 10


def test_an_answer_on_a_trade_not_in_his_record_is_not_counted():
    record = [_trip(f"t{i}", D[0], 100, i) for i in range(9)]
    given = {f"t{i}": {"exit_how": "stop"} for i in range(9)}
    given["gone"] = {"exit_how": "stop"}
    t = tr.count(record, given)
    assert t.plan.need == 1 and not t.plan.shown


# ---------- Gate 3: how your trades ended ----------


def _sides_scenario(closed_n: int = 10):
    # Plan side (stop/target): 10 trades, nets +100, +250, +40 then seven of -60 -> 3 made money.
    # Closed side: +10, +20, +30, +40, +50, 0, -10, -20, -30, -40 -> 5 made money (0 did not).
    plan_nets = (100, 250, 40, -60, -60, -60, -60, -60, -60, -60)
    closed_nets = (10, 20, 30, 40, 50, 0, -10, -20, -30, -40)[:closed_n]
    record, given = [], {}
    k = 0
    for i, n in enumerate(plan_nets):
        record.append(_trip(f"p{i}", D[0], n, k))
        given[f"p{i}"] = {"exit_how": "stop" if i % 2 else "target", "reason": "tip"}
        k += 1
    for i, n in enumerate(closed_nets):
        record.append(_trip(f"c{i}", D[0], n, k))
        given[f"c{i}"] = {"exit_how": "closed", "reason": "setup"}
        k += 1
    return record, given


def test_both_sides_count_their_trades_and_what_made_money_from_ten_each():
    record, given = _sides_scenario()
    t = tr.count(record, given)
    plan, closed = t.sides
    assert (plan.label, plan.trades, plan.made_money) == ("At my stop or target", 10, 3)
    assert (closed.label, closed.trades, closed.made_money) == ("I closed it myself", 10, 5)
    assert t.made_money_shows


def test_made_money_waits_until_each_side_has_ten():
    record, given = _sides_scenario(closed_n=9)
    t = tr.count(record, given)
    plan, closed = t.sides
    assert (plan.trades, closed.trades) == (10, 9)
    assert plan.made_money is None and closed.made_money is None
    assert not t.made_money_shows
    assert tr.MADE_MONEY_SOON == (
        "How many of each made money shows once each side has 10 trades, so a few trades can't mislead you."
    )


def test_his_reason_is_never_set_beside_a_result():
    """Ask, never score (12 Nov 2026): only fields.COUNTED answers stand beside a result."""
    assert "reason" not in fields.COUNTED and "exit_how" in fields.COUNTED
    reason_fields = {f.name for f in dataclasses.fields(tr.Reason)}
    assert not reason_fields & {"net", "won", "made_money", "result", "money"}, reason_fields
    side_fields = {f.name for f in dataclasses.fields(tr.Side)}
    assert not side_fields & {"reason", "reasons"}, side_fields
    record, given = _sides_scenario()
    t = tr.count(record, given)
    for r in t.reasons:
        assert not any(isinstance(v, Decimal) for v in dataclasses.astuple(r))


# ---------- Gate 4: what you called your trades ----------


def test_each_reason_is_a_share_of_named_trades_and_lately_compares_ten_and_ten():
    # D[0]: 10 trades, setup x5, tip x5, plus one dont_remember (left out).
    # D[1]..D[10]: one trade each, setup x8, tip x2 (the last 10 days looked back at).
    record, given = [], {}
    for i in range(11):
        record.append(_trip(f"e{i}", D[0], 10, i))
        given[f"e{i}"] = {"reason": "dont_remember" if i == 10 else ("setup" if i < 5 else "tip")}
    for i in range(10):
        record.append(_trip(f"l{i}", D[i + 1], 10))
        given[f"l{i}"] = {"reason": "setup" if i < 8 else "tip"}
    t = tr.count(record, given)
    # Named in all: 20 (dont_remember left out). setup 5 + 8 = 13 -> 65; tip 5 + 2 = 7 -> 35.
    assert t.named == 20 and t.reasons_need == 0
    assert [(r.label, r.share) for r in t.reasons] == [
        ("My setup", 65),
        ("Someone's call or tip", 35),
    ]
    # Before: setup 5/10 = 50, tip 50. Lately: setup 8/10 = 80, tip 2/10 = 20.
    assert t.reasons_compare
    assert [(r.before, r.lately) for r in t.reasons] == [(50, 80), (50, 20)]
    assert tr.say_lately(50, 80) == "50% → 80% lately"


def test_lately_waits_for_ten_named_in_the_window_and_ten_before():
    record, given = [], {}
    for i in range(10):
        record.append(_trip(f"e{i}", D[0], 10, i))
        given[f"e{i}"] = {"reason": "setup"}
    for i in range(10):
        record.append(_trip(f"l{i}", D[i + 1], 10))
        # 9 named in the window: the tenth is "Don't remember".
        given[f"l{i}"] = {"reason": "dont_remember" if i == 9 else "tip"}
    t = tr.count(record, given)
    assert not t.reasons_compare
    assert all(r.before is None and r.lately is None for r in t.reasons)
    # Shares still show: 19 named, setup 10/19 = 52.6 -> 53, tip 9/19 = 47.4 -> 47.
    assert [(r.label, r.share) for r in t.reasons] == [
        ("My setup", 53),
        ("Someone's call or tip", 47),
    ]


def test_below_ten_named_trades_it_says_how_many_more():
    record = [_trip(f"t{i}", D[0], 10, i) for i in range(9)]
    given = {f"t{i}": {"reason": "setup"} for i in range(7)}
    given["t7"] = {"reason": "dont_remember"}
    given["t8"] = {"reason": "dont_remember"}
    t = tr.count(record, given)
    # Named: 7 -> 3 more. Reason answers: 9 -> "Remembered why" needs 1 more.
    assert t.named == 7 and t.reasons_need == 3
    assert t.remembered.need == 1


# ---------- Gate 5: the locked words, and nothing stored ----------


def test_every_locked_number_names_its_question_how_many_more_and_what_it_shows():
    record = [_trip(f"t{i}", D[0], 10, i) for i in range(4)]
    given = {f"t{i}": {"exit_how": "stop", "reason": "setup"} for i in range(4)}
    t = tr.count(record, given)
    assert t.plan.question == "How did it end?" and t.plan.need == 6
    assert t.remembered.question == "What was the trade?" and t.remembered.need == 6
    # The D9 sentences, typed from the ticket.
    assert tr.say(tr.PLAN_LOCKED, 6) == (
        'Only your answers can tell. 6 more to "How did it end?" and Scope starts counting.'
    )
    assert tr.say(tr.PLAN_LOCKED_WIDE, 6) == (
        'Your file can\'t tell these; only your answers can. Answer "How did it end?" on 6 more '
        "trades and Scope fills them in. Then, week by week, you see them move."
    )
    assert tr.say(tr.PLAN_LOCKED_WIDE, 1).count("on 1 more trade and") == 1
    assert tr.say(tr.REMEMBERED_LOCKED, 6) == (
        'Answer "What was the trade?" on 6 more trades to see how often you can say why you took one.'
    )
    assert tr.PLAN_LOCKED_TITLE == "How many of your trades end at your stop or target?"
    assert tr.BASIS == "Your last 10 days looked back at, against the days before them."
    assert (
        tr.MIX_SOON
        == "Name 10 trades in your last 10 days and 10 before them, and you'll see how this changes."
    )
    assert tr.MIX_NEVER_BESIDE == "Your own words, never set beside a result."
    assert tr.say(tr.UP, 25) == "▲ from 25" and tr.say(tr.DOWN, 25) == "▼ from 25"
    assert tr.SAME == "same as before"


def test_nothing_is_stored_the_numbers_are_counted_when_read():
    source = Path(tr.__file__).read_text(encoding="utf-8")
    imported = {
        node.module
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.ImportFrom) and node.module
    }
    assert not any("db" in name.split(".") for name in imported), imported
    record, given = _window_scenario()
    assert tr.count(record, given) == tr.count(record, given)


def test_no_answers_at_all():
    t = tr.count([_trip("t0", D[0], 10)], {})
    assert t.days == 0 and t.plan.need == 10 and t.remembered.need == 10
    assert t.named == 0 and t.reasons == () and t.trend_need == 11


def test_enough_answers_but_none_in_the_window_waits_for_one_there():
    # D[0]: 10 trades answered "At my stop". D[1]..D[10]: one trade each, a reason only. His last
    # 10 days looked back at are D[1]..D[10], with no answer to "How did it end?": nothing to
    # show over the window, so one more answer there shows it.
    record = [_trip(f"e{i}", D[0], 10, i) for i in range(10)]
    given = {f"e{i}": {"exit_how": "stop"} for i in range(10)}
    for i in range(10):
        record.append(_trip(f"l{i}", D[i + 1], 10))
        given[f"l{i}"] = {"reason": "setup"}
    t = tr.count(record, given)
    assert t.days == 11
    assert not t.plan.shown and t.plan.now is None and t.plan.need == 1


def test_a_sentence_splits_at_its_count_so_a_page_can_mark_it():
    assert tr.parts(tr.TREND_SOON, 1) == ("Up or down shows after ", " more day looked back at")
    assert tr.parts(tr.UP, 25) == ("▲ from ", "")
    # A sentence with another number in it still splits at its own count.
    assert tr.parts("Name 10 of {n} more trades", 10) == ("Name 10 of ", " more trades")


def test_every_tracker_sentence_passes_the_never_use_check():
    """TR-006 (tests/helpers/no_claims.py): the engine never attributes a behaviour to his
    intention, so "your plan" and the rest of the never-use list are refused in the words this
    module holds, as test_no_claims refuses them in a template. Whole words, case ignored."""
    held = {
        name: value for name, value in vars(tr).items() if name.isupper() and isinstance(value, str)
    }
    assert "PLAN_TITLE" in held and "PLAN_LOCKED_TITLE" in held, "control: the sentences are read"
    for name, value in held.items():
        for word in NEVER_USED:
            assert not re.search(rf"\b{re.escape(word)}\b", value.lower()), (name, word)
