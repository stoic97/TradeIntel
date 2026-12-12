"""TICKET-996: "Your size after a loss" is tested as R12 is signed in framework_v1.yaml.

R12 sits in the F-Behaviour family, outside the core list. Word for word, the row says:
condition, the latest same-day round trip that closed strictly before this one opened was a
loss, "prior trip" as the definitions page has it; comparison, that prior trip was a win, and
a trip after a level one is in neither group; measure, lots; null N-B; at least 50 in each
group; a minimum effect of log 1.25 on the median; two-sided; Benjamini-Hochberg within its
family. Every trade here is made up and every expected value is worked by hand in a comment.
"""

from __future__ import annotations

import math
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import numpy as np
import pytest
import yaml

from services.production.mirror import metrics as mx
from services.shared.conditions import b2_shuffle, multiplicity, r2_condition
from services.shared.conditions import r2_shuffle as T
from services.shared.prereg import reader
from services.shared.schemas import scope_v1 as s

IST = ZoneInfo("Asia/Kolkata")
FRAMEWORK = Path("services/research/prereg/framework_v1.yaml")


def trip(tid: str, day: str, opened: str, closed: str, net: str, lots: int = 1) -> mx.Trip:
    entry = datetime.fromisoformat(f"{day}T{opened}:00").replace(tzinfo=IST)
    leave = datetime.fromisoformat(f"{day}T{closed}:00").replace(tzinfo=IST)
    return mx.Trip(
        trip_id=tid,
        symbol="WIDGET",
        trading_day=day,
        entry_ts=entry,
        exit_ts=leave,
        holding_seconds=int((leave - entry).total_seconds()),
        net=Decimal(net),
        lots=lots,
        risk_unit_source=s.RiskUnitSourceV1.PREMIUM_PAID,
        is_option=True,
        lines=(mx.TradeLine("WIDGET", "OPT", "Buy", lots, None, None, Decimal(net)),),
    )


# Each day, six trades one after another, each closed before the next opens:
#   k  net   lots        its prior trip   group
#   0  -60   base        none             not in the population
#   1  +40   after_loss  k0, a loss       after a loss
#   2  -30   base        k1, a win        after a win
#   3  +70   base        k2, a loss       after a loss
#   4  -20   base        k3, a win        after a win
#   5  +15   after_loss  k4, a loss       after a loss
# So a day gives 3 trades after a loss (lots after_loss, base, after_loss) and 2 after a win
# (base, base). With after_loss > base, two of every three trades after a loss are at
# after_loss: the median after a loss is after_loss and the median after a win is base.
def book(days: int, after_loss: int, base: int) -> list[mx.Trip]:
    seq = ["-60", "40", "-30", "70", "-20", "15"]
    lots = [base, after_loss, base, base, base, after_loss]
    out = []
    start = datetime(2026, 1, 5, tzinfo=IST)
    for n in range(days):
        day = (start + timedelta(days=n)).date().isoformat()
        for k, net in enumerate(seq):
            o = 9 * 60 + 15 + 12 * k
            out.append(
                trip(
                    f"q{n:03d}{k}",
                    day,
                    f"{o // 60:02d}:{o % 60:02d}",
                    f"{(o + 5) // 60:02d}:{(o + 5) % 60:02d}",
                    net,
                    lots[k],
                )
            )
    return out


def run(trips: list[mx.Trip], draws: int = 400) -> b2_shuffle.ShuffleResult:
    return T.r12_test(
        mx.b2_observations(trips),
        [float(t.lots) for t in trips],
        [mx.sized_in_lots(t) for t in trips],
        [t.trip_id for t in trips],
        draws=draws,
    )


def r12_row() -> tuple[dict, dict]:
    framework = yaml.safe_load(FRAMEWORK.read_text(encoding="utf-8"))
    found = []

    def walk(node):
        if isinstance(node, dict):
            if "family_registered" in node:
                found.append(node)
            for value in node.values():
                walk(value)

    walk(framework)
    assert len(found) == 1, "the F-* families are written down once"
    multiplicity_ = found[0]
    rows = [
        r for rows in multiplicity_["family_registered"].values() for r in rows if r["id"] == "R12"
    ]
    assert len(rows) == 1
    return multiplicity_, rows[0]


# ---------- the code's constants are R12's, read from the row ----------


def test_the_constants_are_the_signed_r12_row_word_for_word():
    _, row = r12_row()
    assert row["id"] == T.CHECK == "R12"
    assert row["q"] == "post_loss_size_change_same_day"
    assert row[None] == T.NULL == "N-B"  # `null:` in the YAML parses to the None key
    assert row["measure"] == T.MEASURE == "lots"
    assert row["sided"] == T.SIDED == "two"
    n_min = reader.parse_n_min(row["n_min"])
    assert (n_min.condition, n_min.comparison) == (T.MIN_LOSS, T.MIN_WIN) == (50, 50)
    assert row["theta_min"] == f"log {T.EFFECT_RATIO}, {T.EFFECT_ON}" == "log 1.25, median"
    assert T.THETA_MIN == math.log(1.25)
    assert "closed strictly before this one opened was a loss" in row["condition"]
    assert "TICKET-1083" in row["condition"]
    assert "a trip after a level one is in neither group" in row["comparison"]


def test_it_is_corrected_by_benjamini_hochberg_in_f_behaviour_outside_the_core_list():
    mult, _ = r12_row()
    assert mult["method"] == T.METHOD == "benjamini_hochberg"
    assert T.FAMILY == "F-Behaviour" and T.FAMILY in mult["families"]
    assert tuple(r["id"] for r in mult["family_registered"][T.FAMILY]) == T.FAMILY_CHECKS
    assert mult["q"]["established"] == T.Q == 0.05
    assert T.CHECK not in multiplicity.family()


# ---------- Benjamini-Hochberg, worked by hand ----------


def test_benjamini_hochberg_worked_by_hand():
    # m = 4. Sorted: A 0.01, C 0.03, B 0.04, D 0.20. p * m / rank: A 0.04, C 0.06, B 0.0533,
    # D 0.20; then the running minimum from the largest down: D 0.20, B 0.0533, C 0.0533, A 0.04.
    got = multiplicity.benjamini_hochberg(
        {"A": 0.01, "B": 0.04, "C": 0.03, "D": 0.20}, ("A", "B", "C", "D")
    )
    assert got["A"] == pytest.approx(0.04)
    assert got["B"] == pytest.approx(0.04 * 4 / 3)
    assert got["C"] == pytest.approx(0.04 * 4 / 3)
    assert got["D"] == pytest.approx(0.20)


def test_a_check_that_cannot_run_stays_in_its_family_at_p_one():
    # m = 2: A 0.01 * 2 / 1 = 0.02; B sits at 1.
    got = multiplicity.benjamini_hochberg({"A": 0.01, "B": None}, ("A", "B"))
    assert got == {"A": pytest.approx(0.02), "B": 1.0}
    # R12 alone in F-Behaviour: m = 1, so its adjusted p is its own.
    assert multiplicity.benjamini_hochberg({"R12": 0.03}, ("R12",)) == {"R12": pytest.approx(0.03)}


# ---------- two-sided, on the median, at least log 1.25 ----------


def test_the_p_value_is_two_sided():
    # Null draws -3, -1, 0, 2, 4. Observed -2: |draw| >= 2 for -3, 2 and 4, so (1 + 3) / (5 + 1).
    null = np.array([-3.0, -1.0, 0.0, 2.0, 4.0])
    assert T.two_sided_p(-2.0, null) == pytest.approx(4 / 6)
    assert T.two_sided_p(2.0, null) == pytest.approx(4 / 6)


def test_the_effect_is_the_log_of_the_ratio_of_the_two_medians():
    # After a loss 1, 2, 4: median 2. After a win 1, 1: median 1. log(2 / 1).
    assert T.effect(np.array([1.0, 2.0, 4.0]), np.array([1.0, 1.0])) == pytest.approx(math.log(2))


def test_sizing_down_after_losses_is_a_finding_too():
    # After a loss 1, 3, 1 a day: median 1. After a win 3, 3: median 3. log(1 / 3) = -log 3.
    got = run(book(60, after_loss=1, base=3))
    assert got.difference == pytest.approx(-math.log(3))
    assert got.passes, got


def test_an_effect_at_log_one_point_two_five_clears_the_minimum():
    # Median 5 after a loss against 4 after a win: log(5 / 4) = log 1.25, the row's minimum.
    got = run(book(60, after_loss=5, base=4))
    assert got.difference == pytest.approx(math.log(1.25))
    assert got.passes, got


def test_an_effect_below_log_one_point_two_five_is_never_a_finding():
    # Median 6 against 5: log 1.2, below log 1.25. The shuffle can call it unusual; it stays
    # short of a finding however small its p.
    got = run(book(60, after_loss=6, base=5))
    assert got.difference == pytest.approx(math.log(1.2))
    assert got.p is not None and got.p <= T.Q
    assert not got.passes and got.level == b2_shuffle.WORTH_WATCHING


def test_no_difference_is_nothing():
    got = run(book(60, after_loss=2, base=2))
    assert got.difference == pytest.approx(0.0)
    assert not got.passes


# ---------- 50 in each group, not 30 ----------


def test_under_fifty_after_a_win_there_is_no_test():
    # 24 days: 72 after a loss, 48 after a win. Both clear 30; 48 is short of 50.
    got = run(book(24, after_loss=3, base=1))
    assert (got.n_condition, got.n_comparison) == (72, 48)
    assert got.level == b2_shuffle.NOT_ENOUGH and got.p is None


def test_fifty_in_each_group_is_enough_to_test():
    # 25 days: 75 after a loss, 50 after a win.
    got = run(book(25, after_loss=3, base=1))
    assert (got.n_condition, got.n_comparison) == (75, 50)
    assert got.level != b2_shuffle.NOT_ENOUGH and got.p is not None


def test_the_page_says_how_many_more_each_group_needs_against_fifty():
    from services.production.api import scope_facts as SF
    from tests.helpers.scope_chapters import IMP

    # 10 days: 30 after a loss, 20 after a win; 50 less each: 20 and 30.
    trips = book(10, after_loss=3, base=1)
    view = SF.facts(SF.record_context(trips), IMP)["size"]
    assert view["size_needs"] == {"loss": 20, "win": 30}


# ---------- the checks-run count is what actually ran ----------


def test_checks_run_holds_only_core_list_checks_that_run():
    assert mx.CHECKS_RUN == ("B2",)
    assert set(mx.CHECKS_RUN) <= set(multiplicity.family())


def test_r12_is_not_corrected_with_b2():
    # B2's answer on a file is exactly its own test's, whatever R12 does on that file.
    trips = book(60, after_loss=3, base=1)
    mx._post_loss_gate.cache_clear()
    assert mx.post_loss_check(trips) == b2_shuffle.shuffle_test(tuple(mx.b2_observations(trips)))


# ---------- prior trip, as the definitions page has it ----------


def test_a_tie_on_exit_goes_to_the_higher_trip_id():
    # q-b (a win) and q-a (a loss) both close at 09:20, before q-c opens at 09:30. The prior trip
    # is the one with the latest exit, a tie going to the higher trip id: q-b. So q-c comes after
    # a win, whatever order the trips arrive in.
    day = "2026-03-02"
    trips = [
        trip("q-b", day, "09:15", "09:20", "50"),
        trip("q-a", day, "09:16", "09:20", "-50"),
        trip("q-c", day, "09:30", "09:35", "10"),
    ]
    obs = mx.b2_observations(trips)
    _, after_loss, after_win = r2_condition.population_and_condition(
        obs, [t.trip_id for t in trips]
    )
    assert list(after_win) == [False, False, True] and not after_loss.any()
    assert mx.size_after_loss(trips).group_of == {"q-c": "win"}
    assert mx.next_trades(trips).group_of == {"q-c": "win"}  # B1's own prior trip agrees


# ---------- the sentence says "bigger" only when it is bigger ----------


def test_a_size_down_finding_never_reads_as_trading_bigger(monkeypatch):
    monkeypatch.setattr(mx, "R12_SIGNED", True)
    down = SimpleNamespace(passes=True, difference=-math.log(3))
    monkeypatch.setattr(mx, "size_after_check", lambda trips: down)
    assert mx.size_sentence_may_show([object()]) is False
