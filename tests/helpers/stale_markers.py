"""TICKET-1165: the stale review markers a template must not carry (rule 20's sweep, as a test).

Not written yet: the RED tests in tests/unit/repo/test_no_stale_markers.py fail on this stub.
"""

from __future__ import annotations

PATTERNS: list = []


def scan(text: str, path: str) -> list[tuple[str, int, str]]:
    return []
