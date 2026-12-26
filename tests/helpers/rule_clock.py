"""The clock the rules pages read, set to a moment in India, so what a tap before or after the
session's close saves never hangs on when the tests run."""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from services.production.api import routes_rules

IST = ZoneInfo("Asia/Kolkata")


def set_clock(monkeypatch, day: str, at: str) -> datetime:
    """Make it ``at`` (HH:MM, India) on ``day`` for the rules pages; returns that moment."""
    now = datetime.fromisoformat(f"{day}T{at}").replace(tzinfo=IST)
    # raising=False: before the change the rules pages read no time of day
    monkeypatch.setattr(routes_rules, "trader_now", lambda: now, raising=False)
    monkeypatch.setattr(routes_rules, "trader_today", now.date)
    return now
