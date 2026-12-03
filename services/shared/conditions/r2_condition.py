"""R12's condition: "the next trade after a loss", defined once (TICKET-996).

Written the way ``b2_condition`` is, beside it, so the Mirror and the research library count
one rule (methodology Rule 5 keeps it out of research). It is the condition and comparison of
R12, registered in ``framework_v1.yaml`` under the F-Behaviour family:

* **In the population:** a round trip with a **prior trip**, as the definitions page has it
  (``docs/product/definitions_v1.md``, section 9): the latest trip the **same trading day**
  that **closed strictly before this one opened**, a tie on exit going to the higher trip id.
  An overlapping trip, still open at this entry, never counts, however it later ends. Nothing
  carries across the day.
* **After a loss / after a win:** that prior trip lost or made money. ``Obs.r`` is read for
  its **sign** only, as B2 reads it.
* **A trip after a level one** (exactly zero) is in neither group; it is still in the
  population, and counted.
"""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np

from services.shared.conditions.b2_condition import Obs


def last_resolved(obs: Sequence[Obs], ids: Sequence[str] | None = None) -> np.ndarray:
    """Each trip's prior trip, by position; -1 for none. The one rule for "prior trip": the
    latest same-day trip with ``exit < entry``, ties to the higher trip id (``ids``, beside
    ``obs``), as ``metrics.next_trades`` picks B1's. Without ids a tie goes to the later
    position. Times don't move in a shuffle, so this is worked out once."""
    prior = np.full(len(obs), -1, dtype=np.int64)
    by_day: dict[int, list[int]] = {}
    for i, o in enumerate(obs):
        by_day.setdefault(o.day, []).append(i)

    def tie(j: int) -> tuple[float, str, int]:
        return obs[j].exit_at, ids[j] if ids is not None else "", j

    for members in by_day.values():
        for i in members:
            closed = [j for j in members if j != i and obs[j].exit_at < obs[i].entry_at]
            if closed:
                prior[i] = max(closed, key=tie)
    return prior


def groups(r: np.ndarray, prior: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """After a loss, after a win, from each trip's prior trip and these outcomes. A shuffle
    calls this on every draw: the groups depend on which trades lost."""
    has = prior >= 0
    sign = np.where(has, r[np.where(has, prior, 0)], 0.0)
    return has & (sign < 0), has & (sign > 0)


def population_and_condition(obs: Sequence[Obs], ids: Sequence[str] | None = None,
                             ) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """The population, and the after-a-loss and after-a-win groups, per trip, in the order given."""
    prior = last_resolved(obs, ids)
    r = np.array([o.r for o in obs], dtype=float)
    after_loss, after_win = groups(r, prior)
    return prior >= 0, after_loss, after_win
