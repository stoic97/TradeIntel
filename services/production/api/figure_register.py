"""The figure register: every figure a trader can see, listed once.

Each entry has a stable key, the section of ``docs/product/definitions_v1.md`` that defines it,
the function that produces it, and the places that print it. The pages are not typed in: they
are read from the templates, so the register cannot say a page prints a figure it does not.

A site is where ``Figure(<expression>, ...)`` is written. A pattern is either the expression on
its own (every page that writes it) or ``<path tail>::<expression>`` for an expression that
means different things on different pages. A figure printed that no entry claims fails
``tests/unit/api/test_figure_register.py``; the figures printed before the register existed
are listed in that test's baseline and come off it as they are registered.
"""

from __future__ import annotations

from dataclasses import dataclass

M = "services.production.mirror.metrics"


@dataclass(frozen=True)
class RegisteredFigure:
    key: str
    definition: str
    """The number of the section in definitions_v1.md, e.g. "8"."""
    producer: str
    """Dotted path of the function that works the figure out."""
    sites: tuple[str, ...]


REGISTER: tuple[RegisteredFigure, ...] = (
    RegisteredFigure("winners", "8", f"{M}.strike_rate", ("strike.wins",)),
    RegisteredFigure("losers", "8", f"{M}.strike_rate", ("strike.losses",)),
    RegisteredFigure("level_trades", "8", f"{M}.strike_rate", ("strike.scratches",)),
    RegisteredFigure(
        "win_rate",
        "8",
        f"{M}.strike_rate",
        ("strike.rate_percent", "row.win_percent"),
    ),
    RegisteredFigure(
        "break_even_win_rate",
        "8",
        f"{M}.break_even",
        ("break_even.percent", "w.break_even_percent", "row.break_even_percent"),
    ),
    RegisteredFigure(
        "average_winner", "8", f"{M}.break_even", ("break_even.average_winner", "w.average_winner")
    ),
    RegisteredFigure("average_loser", "8", f"{M}.break_even", ("break_even.average_loser",)),
    RegisteredFigure(
        "median_hold_winners",
        "8",
        f"{M}.holding_time",
        ("holding.winners_median_seconds", "w.winners_median_seconds"),
    ),
    RegisteredFigure(
        "median_hold_losers",
        "8",
        f"{M}.holding_time",
        ("holding.losers_median_seconds", "w.losers_median_seconds"),
    ),
    RegisteredFigure("held_past_day_trades", "1", f"{M}.held_past_day", ("f.held.count",)),
    RegisteredFigure("held_past_day_net", "1", f"{M}.held_past_day", ("f.held.net",)),
    RegisteredFigure("same_day_trades", "1", f"{M}.money_found", ("f.found.same_day_count",)),
    RegisteredFigure("same_day_net", "1", f"{M}.money_found", ("f.found.same_day_net",)),
    RegisteredFigure(
        "gross_before_charges",
        "15",
        "services.production.api.charges_view.view",
        ("scope/facts/charges.html::f.before", "spot.gross"),
    ),
    RegisteredFigure(
        "charges",
        "15",
        "services.production.api.charges_view.view",
        ("scope/facts/charges.html::r.stepped", "0 - spot.charges"),
    ),
    RegisteredFigure(
        "net_after_charges",
        "15",
        "services.production.api.charges_view.view",
        ("scope/facts/charges.html::f.after", "spot.net"),
    ),
    RegisteredFigure(
        "cost_drag",
        "15",
        "services.production.api.charges_view.cost_drag",
        ("scope/facts/charges.html::f.drag",),
    ),
    RegisteredFigure(
        "charges_stated_by_file",
        "15",
        "services.production.charges.tie_out.tie_out",
        ("scope/facts/charges.html::r.stated",),
    ),
)


def _tail_and_expression(pattern: str) -> tuple[str, str]:
    tail, sep, expression = pattern.rpartition("::")
    return (tail, expression) if sep else ("", pattern)


def _hits(pattern: str, site: str) -> bool:
    tail, expression = _tail_and_expression(pattern)
    path, _, shown = site.rpartition("::")
    return shown == expression and (not tail or path.endswith(tail))


def matching(pattern: str, sites) -> list[str]:
    """The sites in ``sites`` a pattern names."""
    return [s for s in sites if _hits(pattern, s)]


def keys_for(site: str) -> list[str]:
    """The register keys that claim a site: none if it is unregistered, more than one is a bug."""
    return [f.key for f in REGISTER if any(_hits(p, site) for p in f.sites)]


def pages_of(key: str, sites) -> list[str]:
    """Where a figure is printed, read from the templates and code, never typed in."""
    entry = next(f for f in REGISTER if f.key == key)
    return sorted({s.rpartition("::")[0] for p in entry.sites for s in matching(p, sites)})
