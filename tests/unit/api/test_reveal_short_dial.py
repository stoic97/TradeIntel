"""On a record of fewer than five days the reveal prints no share and no percentage.

Ruling (24 Nov 2026, under the founder's delegation): when the reveal shows every day he has, a
share of 100% is true by construction and states no fact (the sentence test, DECISIONS 7 Nov).
It prints what those days came to in the share's place. The reveal draws no dial (1242: only
Scope home does), so the figure stands alone.

Made-up records, worked by hand:
  ONE   1 day:  2026-01-05 -600.                    Total -600.
  TWO   2 days: 2026-01-05 -600, 2026-01-06 -200.   Total -800.
  SIX   6 days: -500, -400, -300, -200, -100, -50.  Worst five -1,500 of losses -1,550: the share
        is shown as before.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta
from decimal import Decimal

import pytest

from services.production.mirror import metrics as mx
from services.shared.schemas import scope_v1 as s
from tests.helpers.reveal_page import reveal


def t(day, net):
    entry = datetime.fromisoformat(f"{day}T10:00:00+05:30")
    return mx.Trip(
        f"{day}-x",
        "CRUDEOIL",
        day,
        entry,
        entry + timedelta(minutes=10),
        600,
        Decimal(net),
        1,
        s.RiskUnitSourceV1.PREMIUM_PAID,
        is_option=True,
        lines=(),
    )


ONE = [t("2026-01-05", -600)]
TWO = [t("2026-01-05", -600), t("2026-01-06", -200)]
SIX = [t(f"2026-01-0{i + 5}", -100 * (5 - i)) for i in range(5)] + [t("2026-02-02", -50)]


def share(trips) -> str | None:
    """What the reveal prints large in place of its old dial (only Scope home draws the dial)."""
    html = reveal(trips)
    assert "reveal__svg" not in html, "the reveal draws no dial"
    m = re.search(r'<p class="reveal__share num">(.*?)</p>', html, re.DOTALL)
    return m.group(1) if m else None


@pytest.mark.parametrize("trips,total", [(ONE, "600"), (TWO, "800")], ids=["one day", "two days"])
def test_a_short_record_draws_no_share(trips, total):
    shown = share(trips)
    assert shown is not None and "%" not in shown
    assert total in re.sub(r"<[^>]+>", "", shown), "it says what his days came to"


def test_six_days_keep_the_share():
    shown = share(SIX)
    assert shown is not None and "%" in shown
