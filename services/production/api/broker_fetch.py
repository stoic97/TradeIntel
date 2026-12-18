"""The fetch on a visit: a skeleton until the build lands."""

from __future__ import annotations

from datetime import timedelta

RECONNECT = "/connect/dhan?again=1"
FETCH_GAP = timedelta(minutes=15)
FIRST_LOOKBACK_DAYS = 365
