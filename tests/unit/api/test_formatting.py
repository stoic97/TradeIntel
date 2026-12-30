"""How a figure is written on a page: one place, for every page (handoff section 7).

Pages format and never compute (T7). So a figure reaches a template as a value and
leaves through one of four filters: rupees, tone, count, minutes. Each is decided
here and nowhere else, which is what lets a test say how every rupee in the product
reads.

Rupees are Indian: ₹12,34,567, grouped as Indian brokers and every trader's own P&L
group them, with the true minus (U+2212), not a hyphen. A result carries its sign,
+₹ or −₹, as the kit draws it; an amount (a budget, a price) does not. Figures are cut
to whole rupees toward zero, exactly as the templates have always cut them, so no
figure on any page changes; only how it is written does.
"""

from __future__ import annotations

import re
from decimal import Decimal
from pathlib import Path

import pytest

from services.production.api import formatting
from services.production.api.formatting import count, indian_grouping, minutes, rupees, tone

MINUS = "\u2212"


@pytest.mark.parametrize(
    "n,written",
    [
        (0, "0"),
        (7, "7"),
        (999, "999"),
        (1000, "1,000"),
        (99999, "99,999"),
        (100000, "1,00,000"),
        (1234567, "12,34,567"),
        (123456789, "12,34,56,789"),
    ],
)
def test_indian_grouping_is_three_digits_then_pairs(n, written):
    assert indian_grouping(n) == written


@pytest.mark.parametrize(
    "value,written",
    [
        (Decimal("-12345.67"), f"{MINUS}₹12,346"),  # .67 is past half: away from zero
        (Decimal(4500), "+₹4,500"),
        (Decimal(1234567), "+₹12,34,567"),
        (0, "₹0"),
        (-3, f"{MINUS}₹3"),
    ],
)
def test_a_result_is_written_with_its_sign_and_the_rupee_sign(value, written):
    assert rupees(value) == written


def test_the_minus_is_the_true_minus_not_a_hyphen():
    assert "-" not in rupees(Decimal(-1)) and MINUS in rupees(Decimal(-1))


def test_an_amount_is_written_without_a_plus():
    """A budget or a price is not a result; it has no sign to show."""
    assert rupees(1500000, signed=False) == "₹15,00,000"


def test_figures_are_rounded_once_half_away_from_zero():
    """To the nearer rupee; exactly half way, away from zero on either side."""
    assert rupees(Decimal("999.99")) == "+₹1,000"  # .99 is past half: up to 1,000
    assert rupees(Decimal("-999.99")) == f"{MINUS}₹1,000"  # past half: away from zero
    assert rupees(Decimal("-0.40")) == "₹0"  # under half: the nearer rupee, 0
    assert rupees(Decimal("-0.50")) == f"{MINUS}₹1"  # half way: away from zero


@pytest.mark.parametrize(
    "value,expected",
    [
        (Decimal(-12345), "loss"),
        (Decimal(4500), "gain"),
        (0, "plain"),
        (Decimal("-0.40"), "plain"),  # printed as ₹0, so it is not coloured as a loss
    ],
)
def test_the_tone_follows_the_figure_as_printed(value, expected):
    assert tone(value) == expected


def test_a_count_is_grouped_the_same_way():
    assert count(40) == "40"
    assert count(123456) == "1,23,456"


@pytest.mark.parametrize(
    "seconds,written",
    [
        (1800, "30"),
        (1799, "29"),
        (Decimal("5400.0"), "90"),
        (59, "0"),
    ],
)
def test_minutes_are_whole_minutes_cut_as_before(seconds, written):
    assert minutes(seconds) == written


@pytest.mark.parametrize(
    ("seconds", "written"),
    [
        (0, "0 min"),
        (59, "0 min"),
        (60, "1 min"),
        (22500, "375 min"),
        (86399, "1,439 min"),  # the last second under a day
        (86400, "1 day"),
        (172799, "1 day"),  # a day cuts down, as a minute does
        (172800, "2 days"),
        (29 * 86400, "29 days"),
        (30 * 86400 - 1, "29 days"),
        (30 * 86400, "1 month"),
        (31 * 86400, "1 month 1 day"),
        (32 * 86400, "1 month 2 days"),
        (59 * 86400, "1 month 29 days"),
        (60 * 86400, "2 months"),
        (61 * 86400, "2 months 1 day"),
        (359 * 86400, "11 months 29 days"),
        (360 * 86400, "12 months"),
        (400 * 86400, "13 months 10 days"),
        (Decimal("5400.0"), "90 min"),
    ],
)
def test_a_hold_reads_in_minutes_then_days_then_months(seconds, written):
    """Worked by hand: a day is 86,400 seconds, a month is 30 days, and each cuts down."""
    assert formatting.hold(seconds) == written


def test_the_apps_templates_have_the_filters():
    from services.production.api.app import TEMPLATES

    rendered = TEMPLATES.env.from_string(
        "{{ a|rupees }} {{ a|tone }} {{ b|rupees(signed=False) }} {{ c|count }} {{ s|minutes }}"
    ).render(a=Decimal(-1234), b=500000, c=123456, s=600)
    assert rendered == f"{MINUS}₹1,234 loss ₹5,00,000 1,23,456 10"


# Pages format, they don't compute (T7). For every page on layout.html, an expression
# printed into the page may call a filter but may not do arithmetic: a sum, a ratio or
# an int() cut belongs in mirror/metrics.py or in the filters above, where it is tested.

ARITHMETIC = re.compile(r"\s[-+*/%]\s|//|\|\s*(?:int|float|round|sum|abs)\b|\.format\(")
EXPRESSION = re.compile(r"{{(.*?)}}", re.DOTALL)
STRING = re.compile(r"\"[^\"]*\"|'[^']*'")


def arithmetic_in(source: str) -> list[str]:
    """Each printed expression that computes, with its string literals ignored."""
    return [e.strip() for e in EXPRESSION.findall(source) if ARITHMETIC.search(STRING.sub("", e))]


def test_the_arithmetic_check_catches_what_the_old_templates_did():
    assert arithmetic_in("{{ (holding.winners_median_seconds / 60)|int }}")
    assert arithmetic_in('{{ "{:,}".format(day.net|int) }}')
    assert arithmetic_in('{{ "%.1f"|format(day.trips / days.normal_day|float) }}')
    assert arithmetic_in("{{ risk.counts[a] + risk.counts[b] }}")


def test_the_arithmetic_check_lets_formatting_through():
    assert not arithmetic_in("{{ day.net|rupees }} {{ trades|count }} {{ s|minutes }}")
    assert not arithmetic_in('{{ "num--" ~ day.net|tone }} {{ "vt-in - x" }}')


def layout_templates() -> list[Path]:
    root = Path("services/production/api/templates")
    return [
        p
        for p in sorted(root.rglob("*.html"))
        if p.name in {"layout.html", "_components.html"}
        or "scope" in p.relative_to(root).parts  # the Scope's pages and their parts
        or '{% extends "layout.html" %}' in p.read_text()
    ]


def test_no_page_on_the_layout_computes_a_figure():
    assert layout_templates(), "layout.html itself must be found"
    for path in layout_templates():
        assert not arithmetic_in(path.read_text()), path


@pytest.mark.parametrize(
    ("value", "written"),
    [
        (Decimal("-911.76"), f"{MINUS}₹911.76"),  # an average, as metrics decided it
        (Decimal(-900), f"{MINUS}₹900"),  # metrics trims a whole average, and so does this
        (Decimal("1234567.5"), "+₹12,34,567.5"),
        (Decimal("-0.5"), f"{MINUS}₹0.5"),  # under a rupee still has its sign
    ],
)
def test_an_exact_figure_keeps_the_paise_metrics_decided(value, written):
    """The long page printed an average as metrics returned it; cutting it to whole
    rupees would change the figure, not only how it is written."""
    assert rupees(value, exact=True) == written


@pytest.mark.parametrize(
    ("rate", "other", "said", "said_other"),
    [
        (
            Decimal("44.5"),
            Decimal("45.4"),
            "44.5 of 100",
            "45.4 of 100",
        ),  # 44.5 prints 45, as 45.4 does
        (Decimal("45.4"), Decimal("44.5"), "45.4 of 100", "44.5 of 100"),
        (Decimal(45), Decimal("45.3"), "45.0 of 100", "45.3 of 100"),
        (Decimal(50), Decimal(50), "50 of 100", "50 of 100"),  # an exact tie hides nothing: whole
        (Decimal("45.0"), Decimal(45), "45 of 100", "45 of 100"),
        (
            Decimal("44.4"),
            Decimal("44.5"),
            "44 of 100",
            "45 of 100",
        ),  # 44 and 45 print apart: whole
        (Decimal("43.6"), Decimal("44.5"), "44 of 100", "45 of 100"),
        (Decimal(40), None, "40 of 100", "40 of 100"),  # no break-even to read it against
    ],
)
def test_two_rates_that_print_the_same_whole_number_show_one_decimal_on_both(
    rate, other, said, said_other
):
    """The tie is decided by what is printed, not by rounding the value a second way."""
    assert formatting.out_of_a_hundred_beside(rate, other) == said
    assert (
        formatting.out_of_a_hundred_beside(other, rate) == said_other if other is not None else True
    )
