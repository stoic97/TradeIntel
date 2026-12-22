"""The Journal's tracker (stub: the RED commit's shape only)."""

from __future__ import annotations

from dataclasses import dataclass

from services.production.mirror import metrics as mx

PLAN_LOCKED = PLAN_LOCKED_WIDE = PLAN_LOCKED_TITLE = REMEMBERED_LOCKED = TREND_SOON = ""
BASIS = MIX_SOON = MIX_NEVER_BESIDE = UP = DOWN = SAME = MADE_MONEY_SOON = ""


@dataclass(frozen=True)
class Number:
    question: str
    shown: bool
    now: int | None
    need: int
    before: int | None
    trend: str | None


@dataclass(frozen=True)
class Side:
    key: str
    label: str
    trades: int
    made_money: int | None


@dataclass(frozen=True)
class Reason:
    value: str
    label: str
    share: int
    before: int | None
    lately: int | None


@dataclass(frozen=True)
class Tracker:
    plan: Number
    remembered: Number
    days: int
    trend_need: int
    sides: tuple[Side, Side]
    made_money_shows: bool
    reasons: tuple[Reason, ...]
    named: int
    reasons_need: int
    reasons_compare: bool


def say(sentence: str, n: int) -> str:
    return ""


def say_lately(before: int, lately: int) -> str:
    return ""


def count(record: list[mx.Trip], given: dict[str, dict[str, str]]) -> Tracker:
    empty = Number("", False, None, 0, None, None)
    side = Side("", "", 0, None)
    return Tracker(empty, empty, 0, 0, (side, side), False, (), 0, 0, False)
