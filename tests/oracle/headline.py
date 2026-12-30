"""A second calculation of Scope's headline figures, written from docs/product/definitions_v1.md.

Deliberately plain and slow: standard library only, no helper shared with the product. If the
product and this disagree, one of them is wrong, and which one is a finding for a person.

The input is closed trades, as a broker's record gives them: ``id``, ``entry`` and ``exit``
(ISO times with their offset), ``gross`` and ``charges`` (rupees, as text). Net is gross less
charges. Dates are read in India (+05:30), where every exchange in the product trades
(definitions 1).

Which trades each figure reads, as the definitions and the pages say:
  * the whole record: trades, gross, charges, net, best and worst trade, trading days (a day
    with at least one trade, by the day it opened), and the drop (definitions 13);
  * same-day trades only (definitions 1, 8): the made-money rate, the averages and break-even.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from fractions import Fraction

INDIA = timezone(timedelta(hours=5, minutes=30))


def _two(hundredths: int) -> str:
    sign = "-" if hundredths < 0 else ""
    hundredths = abs(hundredths)
    return f"{sign}{hundredths // 100}.{hundredths % 100:02d}"


def _tenth(value: Fraction | None) -> str | None:
    """To the tenth, half up, as a rate is printed."""
    if value is None:
        return None
    tenths = int(value * 10 + Fraction(1, 2))  # a rate is never negative
    return f"{tenths // 10}.{tenths % 10}"


def _read(trade: dict) -> dict:
    entry = datetime.fromisoformat(trade["entry"]).astimezone(INDIA)
    exit_ = datetime.fromisoformat(trade["exit"]).astimezone(INDIA)
    gross, charges = Fraction(Decimal(trade["gross"])), Fraction(Decimal(trade["charges"]))
    return {
        "id": trade["id"],
        "entry": entry,
        "exit": exit_,
        "gross": gross,
        "charges": charges,
        "net": gross - charges,
        "same_day": entry.date() == exit_.date(),
    }


def _drop(trades: list[dict]) -> dict:
    """Definitions 13: the running net in order of exit (ties by id); the peak is the highest
    running net so far and is 0 before the first trade; the deepest fall is the largest peak minus
    running net, the earlier one when two are equal; days below the peak are the days he closed a
    trade, from the day after the peak to the day he is back at it (or the last day)."""
    order = sorted(trades, key=lambda t: (t["exit"], t["id"]))
    running, total = [], Fraction(0)
    for t in order:
        total += t["net"]
        running.append(total)
    peak, peak_at = Fraction(0), -1
    deepest, deepest_peak_at, bottom_at = Fraction(0), -1, -1
    for i, value in enumerate(running):
        if value > peak:
            peak, peak_at = value, i
        if peak - value > deepest:
            deepest, deepest_peak_at, bottom_at = peak - value, peak_at, i
    if deepest == 0:
        return {"amount": "0.00", "from": None, "to": None, "days_below": 0, "back": None}
    peak_value = running[deepest_peak_at] if deepest_peak_at >= 0 else Fraction(0)
    back_at = None
    for i in range(bottom_at + 1, len(order)):
        if running[i] >= peak_value:
            back_at = i
            break
    peak_day = order[deepest_peak_at]["exit"].date() if deepest_peak_at >= 0 else None
    end_day = order[back_at if back_at is not None else -1]["exit"].date()
    below = {
        t["exit"].date()
        for t in order
        if (peak_day is None or t["exit"].date() > peak_day) and t["exit"].date() <= end_day
    }
    return {
        "amount": _round_paisa(deepest),
        "from": peak_day.isoformat() if peak_day else None,
        "to": order[bottom_at]["exit"].date().isoformat(),
        "days_below": len(below),
        "back": order[back_at]["exit"].date().isoformat() if back_at is not None else None,
    }


def figures(raw_trades: list[dict]) -> dict:
    trades = [_read(t) for t in raw_trades]
    same = [t for t in trades if t["same_day"]]
    held = [t for t in trades if not t["same_day"]]

    def total(rows: list[dict], key: str) -> Fraction:
        return sum((t[key] for t in rows), Fraction(0))

    winners = [t["net"] for t in same if t["net"] > 0]
    losers = [-t["net"] for t in same if t["net"] < 0]
    level = [t for t in same if t["net"] == 0]
    decided = len(winners) + len(losers)
    average_winner = sum(winners, Fraction(0)) / len(winners) if winners else None
    average_loser = sum(losers, Fraction(0)) / len(losers) if losers else None
    break_even = None
    if average_winner is not None and average_loser is not None:
        break_even = average_loser / (average_winner + average_loser) * 100
    return {
        "trades": len(trades),
        "same_day": len(same),
        "held": len(held),
        "trading_days": len({t["entry"].date() for t in trades}),
        "gross": _round_paisa(total(trades, "gross")),
        "charges": _round_paisa(total(trades, "charges")),
        "net": _round_paisa(total(trades, "net")),
        "same_day_gross": _round_paisa(total(same, "gross")),
        "same_day_charges": _round_paisa(total(same, "charges")),
        "same_day_net": _round_paisa(total(same, "net")),
        "held_net": _round_paisa(total(held, "net")),
        "winners": len(winners),
        "losers": len(losers),
        "level": len(level),
        "made_money_of_100": _tenth(Fraction(len(winners), decided) * 100) if decided else None,
        "average_winner": _round_paisa(average_winner),
        "average_loser": _round_paisa(average_loser),
        "break_even_of_100": _tenth(break_even),
        "best_trade": _round_paisa(max(t["net"] for t in trades)),
        "worst_trade": _round_paisa(min(t["net"] for t in trades)),
        "drop": _drop(trades),
    }


def _round_paisa(value: Fraction | None) -> str | None:
    """To the paisa, half away from zero."""
    if value is None:
        return None
    half = Fraction(1, 2) if value >= 0 else Fraction(-1, 2)
    return _two(int(value * 100 + half))


def _whole(value: Fraction) -> int:
    """To the rupee, half away from zero (definitions 1, rounding)."""
    half = Fraction(1, 2) if value >= 0 else Fraction(-1, 2)
    return int(value + half)


def printed(raw_trades: list[dict]) -> dict:
    """The rupee figures as a page prints them: each worked exactly, then rounded once to the
    rupee, half away from zero. The charges are what lies between the two printed ends (Before
    less After), so the printed lines add up (definitions 18, "added as printed")."""
    trades = [_read(t) for t in raw_trades]
    before = _whole(sum((t["gross"] for t in trades), Fraction(0)))
    after = _whole(sum((t["net"] for t in trades), Fraction(0)))
    return {
        "gross": str(before),
        "charges": str(before - after),
        "net": str(after),
        "best_trade": str(_whole(max(t["net"] for t in trades))),
        "worst_trade": str(_whole(min(t["net"] for t in trades))),
    }
