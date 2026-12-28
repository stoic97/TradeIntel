"""Moved out of tests/unit/api/test_scope_home_verdict.py by TICKET-945, so that no test file imports another.

The verdict fixture's records and Scope home rendered over them (options, stocks, page,
verdict_line) moved here too when test_scope_home_fits_and_adds_up read them from that file.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from decimal import Decimal

from services.production.api import home_money
from services.production.api import scope_facts as SF
from services.production.mirror import metrics as mx
from services.shared.schemas import scope_v1 as sc
from tests.helpers.scope_chapters import IMP, readable
from tests.unit.api.templating import template_env


def t(day, net, symbol="CRUDEOIL", is_option=True, held_days=0, at="10:00"):
    entry = datetime.fromisoformat(f"{day}T{at}:00+05:30")
    exit_ts = entry + timedelta(days=held_days, minutes=10)
    lines = () if is_option else (mx.TradeLine(symbol, "EQ", "Buy", 1, None, None, Decimal(net)),)
    return mx.Trip(
        f"{symbol}-{day}-{at}",
        symbol,
        day,
        entry,
        exit_ts,
        int((exit_ts - entry).total_seconds()),
        Decimal(net),
        1,
        sc.RiskUnitSourceV1.PREMIUM_PAID,
        is_option=is_option,
        lines=lines,
    )


def days_from(start: date, n: int) -> list[str]:
    return [(start + timedelta(days=i)).isoformat() for i in range(n)]


def options() -> list[mx.Trip]:
    crude = [t("2026-01-05", -500)] + [t(d, -100) for d in days_from(date(2026, 1, 6), 19)]
    nifty = (
        [t(d, 50, "NIFTY") for d in days_from(date(2026, 3, 1), 10)]
        + [t(d, -50, "NIFTY") for d in days_from(date(2026, 4, 1), 9)]
        + [t("2026-02-02", -150, "NIFTY")]
    )
    other = [t(d, -10, "SENSEX") for d in days_from(date(2026, 5, 1), 3)] + [
        t(d, 5, "BANKNIFTY") for d in days_from(date(2026, 5, 4), 2)
    ]
    return crude + nifty + other


def stocks() -> list[mx.Trip]:
    return [
        t("2025-01-01", 1300, "Shree Cement", is_option=False, held_days=300),
        t("2026-06-01", -100, "INFY", is_option=False),
        t("2026-06-02", -100, "INFY", is_option=False),
    ]


def page(trips=None, imp=IMP, opened=frozenset()) -> str:
    trips = options() + stocks() if trips is None else trips
    ctx = SF.record_context(trips)
    return (
        template_env()
        .get_template("scope/home.html")
        .render(
            title="Scope",
            imp=imp,
            trade_count=len(trips),
            trading_day_count=len(ctx["days"].counts),
            # where the money went, as the route gives it (no charges on these trades)
            money_beat=home_money.beat(trips, ctx, ctx["charges"], gross_only=True),
            **SF.home_context(ctx, imp, opened),
        )
    )


def verdict_line(trips) -> str:
    html = page(trips=trips)
    h1 = html[html.index('<h1 class="title fact__title') :]
    h1 = h1[h1.index(">") + 1 :]
    return readable(h1[: h1.index("</h1>")])
