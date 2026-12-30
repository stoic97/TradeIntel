"""One helper rounds every printed rupee figure: once, from the exact value, half away from zero.

Gate 3. Every value below was worked by hand before the run. Half away from zero: a figure exactly
half way between two rupees goes to the one further from zero, on either side of it; anything
else goes to the nearer rupee.
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from services.production.api import formatting

D = Decimal


@pytest.mark.parametrize(
    ("exact", "rupee"),
    [
        ("0.50", 1),  # half way: away from zero, up
        ("-0.50", -1),  # half way: away from zero, down
        ("2.49", 2),  # under half: the nearer rupee
        ("-2.50", -3),  # half way: away from zero
        ("-2.49", -2),
        ("2.51", 3),
        ("1084.80", 1085),  # over half: the nearer rupee, not cut to 1,084
        ("-0.49", 0),
        ("0", 0),
    ],
)
def test_the_helper_rounds_half_away_from_zero(exact, rupee):
    assert formatting.to_the_rupee(D(exact)) == rupee


def test_a_float_is_read_through_its_written_digits():
    # A float is read as its written digits, as every filter reads one: 2.5 is half way, so 3;
    # 1084.8 is over half, so 1,085.
    assert formatting.to_the_rupee(2.5) == 3
    assert formatting.to_the_rupee(1084.8) == 1085
    assert formatting.to_the_rupee(-0.5) == -1


@pytest.mark.parametrize(
    ("exact", "written"),
    [
        ("0.50", "+₹1"),
        ("-0.50", "−₹1"),
        ("2.49", "+₹2"),
        ("-2.50", "−₹3"),
        ("123456.50", "+₹1,23,457"),
    ],
)
def test_the_rupee_filter_writes_the_helpers_figure(exact, written):
    assert formatting.rupees(D(exact)) == written


def test_an_amount_has_no_plus_and_rounds_the_same():
    assert formatting.rupees(D("1499.50"), signed=False) == "₹1,500"


def test_a_figure_half_a_rupee_below_zero_is_toned_as_the_loss_it_prints():
    # -0.50 prints −₹1, so it is a loss on the page, not plain.
    assert formatting.tone(D("-0.50")) == "loss"
    assert formatting.tone(D("-0.49")) == "plain"


def test_whole_is_the_helper():
    assert formatting.whole(D("-2.50")) == -3
    assert formatting.whole(D("2.49")) == 2


def test_rounded_once_from_the_exact_sum_not_each_part_first():
    # 0.30 + 0.30 = 0.60, exact, rounds to 1. Each part rounded first would be 0 + 0 = 0.
    parts = [D("0.30"), D("0.30")]
    assert formatting.to_the_rupee(sum(parts, D(0))) == 1


def test_printed_parts_still_add_up_to_their_total_rounded_once():
    # Parts 0.50, 0.50, -0.25: exact total 0.75, which rounds to 1. Each part rounds to
    # 1, 1, 0 = 2, one rupee over, so the part whose rounding added the most gives a rupee
    # back: 0.50 -> 1 added 0.50, the first of the tie, so it prints 0. Printed 0 + 1 + 0 = 1.
    shown = formatting.printed_parts([D("0.50"), D("0.50"), D("-0.25")])
    assert shown == [D(0), D(1), D(0)]
    assert sum(shown, D(0)) == 1


def test_a_trade_under_half_a_rupee_keeps_its_paise_and_one_at_half_prints_a_rupee():
    assert formatting.rupees_on_a_trade(D("0.40")) == "+₹0.40"
    assert formatting.rupees_on_a_trade(D("-0.50")) == "−₹1"
