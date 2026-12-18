"""R12's shuffle test: size after a loss against after a win, the same day (TICKET-996).

A page may say he sizes differently after a loss only if this passes on his own file. The test
is R12 as signed in ``framework_v1.yaml`` (F-Behaviour, ``family_registered``), and a test holds
each constant below to the row, word for word:

* **Condition and comparison:** ``r2_condition``, the prior trip lost or won; a trip after a
  level one is in neither group.
* **Measure: lots,** on trades sized in lots (options and futures).
* **Null N-B, the groups worked out again on every draw.** Each day's outcomes move to random
  trades of that day; each trade keeps its lots and its times. Which trade is the prior one
  doesn't move, but whether it lost does, so the groups are recomputed from the shuffled
  outcomes on every draw (DECISIONS, 12 Nov). Shuffling only the labels would test something
  easier.
* **The statistic and the minimum effect, on the median:** log(median lots after a loss /
  median lots after a win), and a finding needs it at least log 1.25 either way.
* **Two-sided:** sizing up and sizing down after a loss are both findings; p counts the draws
  at least as far from zero as the file, either way.
* **At least 50 in each group,** or there is no test.
* **Benjamini-Hochberg within F-Behaviour,** outside the core list, so R12 is never corrected
  with B2 and never counted among the core list's checks. A family check that can't run stays
  in it at p = 1. A finding needs the adjusted p at or below q for "established", 0.05.
* **And the same way in both halves** of his own trading days, in date order, as the finding
  bar asks of every finding (909).

Plain numpy, no research import, so production and research may both read it.
"""

from __future__ import annotations

import math
from collections.abc import Sequence

import numpy as np

from services.shared.conditions import b2_shuffle, multiplicity, r2_condition
from services.shared.conditions.b2_condition import Obs
from services.shared.conditions.b2_shuffle import (
    FINDING,
    NOT_ENOUGH,
    NOTHING,
    WORTH_WATCHING,
    ShuffleResult,
)

# R12 as signed; test_size_matches_r12.py holds each to the row.
CHECK = "R12"
NULL = "N-B"
MEASURE = "lots"
SIDED = "two"
MIN_LOSS, MIN_WIN = 50, 50  # n_min: 50/50
EFFECT_RATIO, EFFECT_ON = 1.25, "median"  # theta_min: "log 1.25, median"
THETA_MIN = math.log(EFFECT_RATIO)
FAMILY = "F-Behaviour"
FAMILY_CHECKS: tuple[str, ...] = (CHECK,)  # the family's registered rows, in the row's order
METHOD = "benjamini_hochberg"
Q = 0.05  # q for "established"

MIN_GROUP = 30
"""The page's own minimum for drawing a group's average (a rate or an average needs 30 in its
group, ``mx.CLOCK_MINIMUM_TRADES``). Not R12's: the test needs ``MIN_LOSS`` and ``MIN_WIN``."""

DRAWS = b2_shuffle.DRAWS
SEED = b2_shuffle.SEED


def effect(after_loss: np.ndarray, after_win: np.ndarray) -> float:
    """log(median lots after a loss / median lots after a win)."""
    return math.log(float(np.median(after_loss)) / float(np.median(after_win)))


def two_sided_p(observed: float, null: np.ndarray) -> float:
    """How often a shuffle came out at least as far from zero as the file, either way."""
    return (1 + int(np.count_nonzero(np.abs(null) >= abs(observed)))) / (len(null) + 1)


def _gap(
    r: np.ndarray, lots: np.ndarray, sized: np.ndarray, prior: np.ndarray
) -> tuple[float, int, int]:
    """R12's statistic on the sized trades, and the two groups' counts; 0 with a group empty."""
    after_loss, after_win = r2_condition.groups(r, prior)
    loss, win = after_loss & sized, after_win & sized
    n_loss, n_win = int(loss.sum()), int(win.sum())
    if not n_loss or not n_win:
        return 0.0, n_loss, n_win
    return effect(lots[loss], lots[win]), n_loss, n_win


def halves(
    obs: Sequence[Obs], lots: np.ndarray, sized: np.ndarray, ids: Sequence[str] | None = None
) -> tuple[float | None, float | None]:
    """The statistic in each half of his own trading days, in date order; None for a half that
    has no trade after a loss or none after a win."""
    days = sorted({o.day for o in obs})
    cut = (len(days) + 1) // 2
    out: list[float | None] = []
    for part in (set(days[:cut]), set(days[cut:])):
        keep = [i for i, o in enumerate(obs) if o.day in part]
        if not keep:
            out.append(None)
            continue
        sub = [obs[i] for i in keep]
        sub_ids = [ids[i] for i in keep] if ids is not None else None
        r = np.array([o.r for o in sub], dtype=float)
        gap, n_loss, n_win = _gap(
            r, lots[keep], sized[keep], r2_condition.last_resolved(sub, sub_ids)
        )
        out.append(gap if n_loss and n_win else None)
    return out[0], out[1]


def null_draws(
    obs: Sequence[Obs],
    lots: np.ndarray,
    sized: np.ndarray,
    ids: Sequence[str] | None = None,
    draws: int = DRAWS,
) -> tuple[np.ndarray, np.ndarray]:
    """R12's null: each draw's statistic, and how many sized trades came after a loss on it."""
    lots = np.asarray(lots, dtype=float)
    sized = np.asarray(sized, dtype=bool)
    r = np.array([o.r for o in obs], dtype=float)
    day = np.array([o.day for o in obs])
    prior = r2_condition.last_resolved(obs, ids)
    rng = np.random.default_rng(SEED)
    null, counts = np.empty(draws), np.empty(draws, dtype=np.int64)
    for b in range(draws):
        moved = b2_shuffle.shuffle_within_days(r, day, rng)
        null[b], counts[b], _ = _gap(moved, lots, sized, prior)
    return null, counts


def r12_test(
    obs: Sequence[Obs],
    lots: Sequence[float],
    sized: Sequence[bool],
    ids: Sequence[str] | None = None,
    draws: int = DRAWS,
) -> ShuffleResult:
    """R12 on this file. ``lots``, ``sized`` and ``ids`` run beside ``obs``: a trip's size,
    whether its size is in lots, and its trip id (for the prior trip's tie). ``difference`` is
    the statistic, log(median after a loss / median after a win); ``p_adjusted`` is
    Benjamini-Hochberg's within F-Behaviour."""
    fam = len(FAMILY_CHECKS)
    if not obs:
        return ShuffleResult(0, 0, None, None, family_size=fam)
    lots_a = np.asarray(lots, dtype=float)
    sized_a = np.asarray(sized, dtype=bool)
    r = np.array([o.r for o in obs], dtype=float)
    observed, n_loss, n_win = _gap(r, lots_a, sized_a, r2_condition.last_resolved(obs, ids))
    if n_loss < MIN_LOSS or n_win < MIN_WIN:
        return ShuffleResult(n_loss, n_win, None, None, level=NOT_ENOUGH, family_size=fam)

    null, _ = null_draws(obs, lots_a, sized_a, ids, draws)
    p = two_sided_p(observed, null)
    adj = multiplicity.benjamini_hochberg({CHECK: p}, FAMILY_CHECKS)[CHECK]
    split = halves(obs, lots_a, sized_a, ids)
    same_way = observed != 0 and all(g is not None and g * observed > 0 for g in split)
    if adj <= Q and abs(observed) >= THETA_MIN and same_way:
        level = FINDING
    elif p <= Q:
        level = WORTH_WATCHING
    else:
        level = NOTHING
    return ShuffleResult(n_loss, n_win, observed, p, adj, split, level, fam)
