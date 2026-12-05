"""Shards: the suite split by test file across CI jobs that run at once.

Not built yet: these are the names tests/unit/repo/test_shards.py asks for, each doing
nothing, so the tests fail on what they assert and not on a missing import.
"""
from __future__ import annotations

from pathlib import Path

TOTALS_SWITCH = "TEST_SHARD_TOTALS"


def parse(text: str):
    return None


def is_test_file(path: Path) -> bool:
    return False


def all_test_files(root: Path) -> list[str]:
    return []


def recorded_weights() -> dict[str, float]:
    return {}


def weigh(files: list[str], recorded: dict[str, float]) -> dict[str, int]:
    return {}


def split(weights: dict[str, int], count: int) -> list[list[str]]:
    return []


def share(root: Path, index: int, count: int) -> frozenset[str]:
    return frozenset()


def ignore(collection_path: Path, config):
    return None


def total_line(documents: list[dict]) -> str:
    return ""


def merge_ledgers(documents: list[dict]) -> dict:
    return {}


def main(argv: list[str]) -> int:
    return 0
