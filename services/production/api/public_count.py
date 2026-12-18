"""Stub: replaced in the GREEN commit."""

from __future__ import annotations

import time

KEEP_SECONDS = 3600


def _now() -> float:
    return time.monotonic()


def forget() -> None:
    return None


def tradebooks_read(sess, admin_login_ids) -> int:
    return 0


def shown(n: int) -> int | None:
    return None


def cached(engine, admin_login_ids) -> int:
    return 0
