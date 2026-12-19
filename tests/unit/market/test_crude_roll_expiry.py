"""TICKET-1302: the crude near-month roll reads MCX's own day for each future, not the 19th.

MCX ties a crude future's last day to NYMEX's crude contract, so 2026's ran from the 16th to the
21st. The CRUDEOIL profile lists each contract's day (added for month-only contract names, its
``month_expiry`` block, cited there). The roll and the futures expiry read that list; the 19th
(or the working day before) is kept only for a month the list doesn't hold.

The expected days below are worked by hand from the calendar (1 Jan 2026 is a Thursday,
1 Apr 2026 a Wednesday, 1 Sep 2026 a Tuesday) and the listed days, never read from the code.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

from services.production.market import bar_figures as BF
from services.production.mirror import prior_minute as pm

NONE_CLOSED: frozenset[date] = frozenset()


def test_january_2026_expired_on_friday_the_16th_not_monday_the_19th():
    assert pm.crude_future_expiry(2026, 1, NONE_CLOSED) == date(2026, 1, 16)
    # 16 Jan is the January future's last day; from the next session the series is February's.
    assert pm.near_month(date(2026, 1, 16), NONE_CLOSED) == (2026, 1)
    assert pm.near_month(date(2026, 1, 19), NONE_CLOSED) == (2026, 2)  # the old rule said January


def test_april_2026_expired_on_monday_the_20th_not_friday_the_17th():
    # The 19th was a Sunday, so the old rule took Friday the 17th; MCX's day was Monday the 20th.
    assert pm.crude_future_expiry(2026, 4, NONE_CLOSED) == date(2026, 4, 20)
    assert pm.near_month(date(2026, 4, 17), NONE_CLOSED) == (2026, 4)
    assert pm.near_month(date(2026, 4, 20), NONE_CLOSED) == (2026, 4)  # the old rule said May
    assert pm.near_month(date(2026, 4, 21), NONE_CLOSED) == (2026, 5)


def test_september_2026_expired_on_monday_the_21st():
    assert pm.crude_future_expiry(2026, 9, NONE_CLOSED) == date(2026, 9, 21)
    assert pm.near_month(date(2026, 9, 21), NONE_CLOSED) == (2026, 9)  # the old rule said October


def test_a_month_the_list_does_not_hold_keeps_the_19th_or_the_working_day_before():
    assert pm.crude_future_expiry(2025, 6, NONE_CLOSED) == date(2025, 6, 19)  # a Thursday
    assert pm.crude_future_expiry(2025, 10, NONE_CLOSED) == date(2025, 10, 17)  # 19th a Sunday
    assert pm.crude_future_expiry(2025, 6, frozenset({date(2025, 6, 19)})) == date(2025, 6, 18)


def test_bar_figures_uses_the_same_one_definition():
    assert BF.crude_future_expiry is pm.crude_future_expiry
    assert BF.near_month is pm.near_month


def test_no_second_copy_of_the_days_and_no_old_rule_named_in_bar_figures():
    root = Path(__file__).resolve().parents[3]
    source = (root / "services/production/mirror/prior_minute.py").read_text(encoding="utf-8")
    assert "2026, 1, 16" not in source and "2026-01-16" not in source
    bar_figures = (root / "services/production/market/bar_figures.py").read_text(
        encoding="utf-8"
    )
    assert "monthly_day_19" not in bar_figures
    assert "is the 19th of its month" not in bar_figures
