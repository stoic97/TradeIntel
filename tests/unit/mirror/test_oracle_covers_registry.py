"""Every figure the registry writes down is either checked by the oracle or has a written reason.

``figure_registry.ENTRIES`` (TICKET-1497) is the list of figures Scope prints. This test holds the
oracle to it: each entry's key is mapped to the oracle figure that checks it (and the equality
tests in ``test_oracle_headline.py`` compare that figure with production), or is listed with the
reason no oracle exists yet. A new registry entry fails here until someone does one or the other,
so a new figure cannot skip the oracle. Nothing in this module reads the registry except
``registry_keys``.
"""

from __future__ import annotations

import json
from pathlib import Path

from tests.oracle import headline

CASES = json.loads(Path("tests/fixtures/oracle/headline_cases.json").read_text(encoding="utf-8"))
SAMPLE = CASES["cases"]["mixed_days_with_a_level_trade"]["trades"]


def registry_keys() -> list[str]:
    """The one place this test reads the registry: its entries' keys, in order."""
    from services.production.mirror import figure_registry

    return [entry.key for entry in figure_registry.ENTRIES]


# registry key -> (where in the oracle's output, which figure). "figures" is ``headline.figures``
# (to the paisa, a rate to the tenth); "printed" is ``headline.printed`` (to the rupee, as a page
# prints it).
CHECKED_BY = {
    "net-pnl": ("printed", "net"),
    "before-charges": ("printed", "gross"),
    "charges": ("printed", "charges"),
    "held-past-day-trades": ("figures", "held"),
    "held-past-day-net": ("figures", "held_net"),
    "same-day-trades": ("figures", "same_day"),
    "same-day-net": ("figures", "same_day_net"),
    "winners": ("figures", "winners"),
    "losers": ("figures", "losers"),
    "level-trades": ("figures", "level"),
    "win-rate": ("figures", "made_money_of_100"),
    "break-even": ("figures", "break_even_of_100"),
    "average-winner": ("figures", "average_winner"),
    "average-loser": ("figures", "average_loser"),
}

# registry key -> why the oracle does not check it yet. Each is a gap to close, not a verdict.
NO_ORACLE_YET = {
    "money-line-charges": "reads the charges page's rule; the oracle checks that rule on the Charges tile, not on the money line itself",
    "per-trade": "no oracle figure yet: the net over the trades it reads",
    "cost-drag": "the charges oracle is paused (TICKET-1371, gate line 4)",
    "day-trades-group": "the grouping oracle has no by-trade-count dimension",
    "winner-needed": "no oracle figure yet",
    "winner-gap": "no oracle figure yet",
    "more-winners": "no oracle figure yet",
    "median-winner": "the oracle has no medians yet",
    "median-loser": "the oracle has no medians yet",
    "median-hold-winners": "the oracle has no hold durations yet",
    "median-hold-losers": "the oracle has no hold durations yet",
}


def test_every_registry_entry_is_checked_by_the_oracle_or_has_a_written_reason():
    keys = registry_keys()
    neither = [k for k in keys if k not in CHECKED_BY and k not in NO_ORACLE_YET]
    both = [k for k in keys if k in CHECKED_BY and k in NO_ORACLE_YET]
    assert not neither, f"registry entries with no oracle figure and no reason: {neither}"
    assert not both, f"registry entries both mapped and listed as unchecked: {both}"


def test_the_map_names_only_registry_entries_and_oracle_figures_that_exist():
    keys = set(registry_keys())
    stale = sorted((set(CHECKED_BY) | set(NO_ORACLE_YET)) - keys)
    assert not stale, f"named here, gone from the registry: {stale}"
    oracle = {"figures": headline.figures(SAMPLE), "printed": headline.printed(SAMPLE)}
    missing = sorted(f"{k} -> {w}.{f}" for k, (w, f) in CHECKED_BY.items() if f not in oracle[w])
    assert not missing, f"the oracle has no such figure: {missing}"
    assert all(NO_ORACLE_YET.values()), "a reason must be written"
