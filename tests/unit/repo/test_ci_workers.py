"""CI's Tests step uses every logical CPU of the runner.

The hosted runner has four logical CPUs on two physical cores. With psutil installed,
`-n auto` counts physical cores, so the suite ran on two workers. The count is set in
the step's env, because the command itself carries no -n (test_suite_command.py).
The two Tests steps are exclusive (PRs without coverage, pushes to main with it), so each run sets the count once.
These tests pin the workflow; they never run the suite.
"""

from __future__ import annotations

import re
from pathlib import Path

WORKFLOW = Path(".github/workflows/ci.yml").read_text(encoding="utf-8")
SWITCH = "PYTEST_XDIST_AUTO_NUM_WORKERS"
RUNNER_LOGICAL_CPUS = "4"
TESTS_STEPS = ("Tests", "Tests with coverage")


def _step(name: str) -> str:
    """The text of the workflow step with this name, up to the next step or job."""
    match = re.search(
        rf"^      - name: {re.escape(name)}\n(.*?)(?=^      - |^  \S|\Z)",
        WORKFLOW,
        re.MULTILINE | re.DOTALL,
    )
    assert match, f"no step named '{name}' in ci.yml"
    return match.group(1)


def test_tests_step_sets_one_worker_per_logical_cpu():
    for name in TESTS_STEPS:
        match = re.search(rf'^\s+{SWITCH}: "?(\d+)"?\s*$', _step(name), re.MULTILINE)
        assert match, f"the {name} step does not set {SWITCH}"
        assert match.group(1) == RUNNER_LOGICAL_CPUS, (name, match.group(1))


def test_only_the_tests_step_sets_the_worker_count():
    """The research fits stay on one core, and no job-wide env reaches them.

    TICKET-1231: two Tests steps set the count, one per run, as their ifs are opposites.
    """
    assert SWITCH not in _step("Research fits")
    assert WORKFLOW.count(f"{SWITCH}:") == 2
    assert all(_step(name).count(f"{SWITCH}:") == 1 for name in TESTS_STEPS)
    assert "if: env.COVER != 'true'\n" in _step("Tests") and "if: env.COVER == 'true'\n" in _step(
        "Tests with coverage"
    ), "the two Tests steps are not exclusive"
