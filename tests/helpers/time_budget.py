"""The suite's time budget [TICKET-1127]: the timing ledger read against tests/time_budget.toml.

The ledger (tests/helpers/timing_ledger.py, 1120) says what each test cost in CPU seconds. The
budget file holds two numbers: the whole run's CPU seconds, and the most CPU seconds any one
test may take (setup, test and teardown together), plus the tolerance for runner noise.
Wall time is never counted: the same code has taken 1,039 s and 1,408 s of wall time an hour
apart on CI's runners.

    uv run python -m tests.helpers.time_budget out/timing_ledger.json [tests/time_budget.toml]

prints a markdown report (what went over, the ten tests that cost most) and exits 1 when
anything is over budget, 0 when nothing is.

The budget only tightens: a number may go down freely; a number that goes up needs a new
entry in the file's [[change]] list, dated, saying why, and carrying the new number.
unexplained_raises() says which raises lack one; tests/unit/repo reads the file against
the one on main with it.
"""

from __future__ import annotations

import datetime as dt
import json
import sys
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BUDGET_FILE = ROOT / "tests" / "time_budget.toml"
# The numbers that may only go down without a reason line.
NUMBERS = ("total_cpu_seconds", "slowest_test_cpu_seconds", "tolerance")
TOP = 10
CPU_PHASES = ("setup_cpu", "test_cpu", "teardown_cpu")


def load(path: Path = BUDGET_FILE) -> dict:
    return tomllib.loads(path.read_text(encoding="utf-8"))


def cpu_of(test: dict) -> float:
    """One ledger row's CPU seconds, its three phases together; a phase never run is 0."""
    return sum(test.get(phase) or 0.0 for phase in CPU_PHASES)


@dataclass
class Over:
    what: str
    spent: float
    allowed: float  # the budget's number, before the tolerance


@dataclass
class Verdict:
    total_cpu: float
    budget: dict
    over: list[Over] = field(default_factory=list)
    costliest: list[tuple[str, float]] = field(default_factory=list)

    @property
    def within(self) -> bool:
        return not self.over


def compare(ledger: dict, budget: dict) -> Verdict:
    """Read one run's ledger against the budget. Over means above the number plus tolerance."""
    numbers = budget["budget"]
    slack = 1.0 + float(numbers["tolerance"])
    total_cpu = float(ledger["run"]["cpu"])
    verdict = Verdict(total_cpu=total_cpu, budget=numbers)
    if total_cpu > numbers["total_cpu_seconds"] * slack:
        verdict.over.append(Over("the whole run", total_cpu, numbers["total_cpu_seconds"]))
    costs = sorted(((t["id"], cpu_of(t)) for t in ledger["tests"]), key=lambda c: -c[1])
    limit = numbers["slowest_test_cpu_seconds"]
    verdict.over += [Over(name, cpu, limit) for name, cpu in costs if cpu > limit * slack]
    verdict.costliest = costs[:TOP]
    return verdict


def report(verdict: Verdict) -> str:
    numbers = verdict.budget
    tolerance = float(numbers["tolerance"])
    head = (
        "**Within the time budget.**"
        if verdict.within
        else f"**Over the time budget: {len(verdict.over)} over.**"
    )
    lines = [
        "### Time budget (CPU seconds, tests/time_budget.toml)",
        "",
        head,
        "",
        (
            f"Whole run: {verdict.total_cpu:.2f} CPU s against {numbers['total_cpu_seconds']:.2f}"
            f"; one test at most {numbers['slowest_test_cpu_seconds']:.2f}"
            f"; tolerance {tolerance:.0%} above either."
        ),
    ]
    if verdict.over:
        lines += [
            "",
            "What went over",
            "",
            "| what | CPU s | budget | over by |",
            "|---|---:|---:|---:|",
        ]
        lines += [
            f"| `{o.what}` | {o.spent:.2f} | {o.allowed:.2f} | {o.spent - o.allowed:.2f} |"
            for o in verdict.over
        ]
    lines += ["", f"The {TOP} tests that cost most", "", "| test | CPU s |", "|---|---:|"]
    lines += [f"| `{name}` | {cpu:.2f} |" for name, cpu in verdict.costliest]
    return "\n".join(lines) + "\n"


def _is_date(value) -> bool:
    if isinstance(value, dt.date):
        return True
    try:
        dt.date.fromisoformat(str(value))
    except ValueError:
        return False
    return True


def unexplained_raises(before: dict, after: dict) -> list[str]:
    """Each number raised from `before` to `after` with no new dated change line saying why."""
    added = [c for c in after.get("change", []) if c not in before.get("change", [])]
    found = []
    for name in NUMBERS:
        old, new = before["budget"][name], after["budget"][name]
        if new <= old:
            continue
        if not any(
            _is_date(c.get("date")) and str(c.get("why", "")).strip() and c.get(name) == new
            for c in added
        ):
            found.append(
                f"{name} went up from {old} to {new} with no new [[change]] line, "
                "dated, saying why and carrying the new number"
            )
    return found


def main(argv: list[str]) -> int:
    ledger = json.loads(Path(argv[0]).read_text(encoding="utf-8"))
    budget = load(Path(argv[1])) if len(argv) > 1 else load()
    verdict = compare(ledger, budget)
    sys.stdout.write(report(verdict))
    return 0 if verdict.within else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
