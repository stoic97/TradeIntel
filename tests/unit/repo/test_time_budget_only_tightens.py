"""TICKET-1127, gate line 3: the time budget only tightens.

A PR may lower a number in tests/time_budget.toml freely. Raising one needs a new line in the
file's own [[change]] list, dated, saying why, and carrying the new number. The repo test
reads this branch's file against the one where it left main; the unit tests feed the rule
made-up files.
"""
from __future__ import annotations

import copy
import importlib
import subprocess
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
HELPER = ROOT / "tests" / "helpers" / "time_budget.py"
BUDGET_PATH = "tests/time_budget.toml"

FIRST = {"date": "2026-12-03", "why": "first reading plus a tenth",
         "total_cpu_seconds": 100.0, "slowest_test_cpu_seconds": 5.0, "tolerance": 0.05}
BEFORE = {"budget": {"total_cpu_seconds": 100.0, "slowest_test_cpu_seconds": 5.0,
                     "tolerance": 0.05},
          "change": [FIRST]}


def helper():
    assert HELPER.is_file(), "no tests/helpers/time_budget.py"
    return importlib.import_module("tests.helpers.time_budget")


def after(**numbers) -> dict:
    budget = copy.deepcopy(BEFORE)
    budget["budget"].update(numbers)
    return budget


def test_lowering_a_number_needs_no_reason():
    assert helper().unexplained_raises(BEFORE, after(total_cpu_seconds=90.0, tolerance=0.02)) == []


@pytest.mark.parametrize("name, raised", [("total_cpu_seconds", 120.0),
                                          ("slowest_test_cpu_seconds", 8.0),
                                          ("tolerance", 0.2)])
def test_a_raise_without_a_change_line_is_refused(name, raised):
    found = helper().unexplained_raises(BEFORE, after(**{name: raised}))
    assert len(found) == 1 and name in found[0], found


def test_a_raise_with_a_dated_reason_carrying_the_new_number_is_allowed():
    raised = after(total_cpu_seconds=120.0)
    raised["change"].append({"date": "2026-12-20", "total_cpu_seconds": 120.0,
                             "why": "the import tests now load the real broker fixtures"})
    assert helper().unexplained_raises(BEFORE, raised) == []


@pytest.mark.parametrize("line", [
    {"total_cpu_seconds": 120.0, "why": "no date"},
    {"date": "soon", "total_cpu_seconds": 120.0, "why": "not a date"},
    {"date": "2026-12-20", "total_cpu_seconds": 120.0, "why": "  "},
    {"date": "2026-12-20", "total_cpu_seconds": 110.0, "why": "names another number"},
])
def test_a_change_line_missing_its_date_reason_or_number_does_not_explain_a_raise(line):
    raised = after(total_cpu_seconds=120.0)
    raised["change"].append(line)
    assert helper().unexplained_raises(BEFORE, raised), line


def test_an_old_change_line_does_not_explain_a_new_raise():
    raised = after(total_cpu_seconds=100.0)
    raised["change"][0] = dict(FIRST)  # the same line as before, nothing added
    before = copy.deepcopy(BEFORE)
    before["budget"]["total_cpu_seconds"] = 90.0  # lowered once, now back up
    assert helper().unexplained_raises(before, raised)


def _git(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True,
                          encoding="utf-8", check=False)


def test_this_branch_raises_no_number_without_a_dated_reason():
    assert (ROOT / BUDGET_PATH).is_file(), f"no {BUDGET_PATH}"
    now = tomllib.loads((ROOT / BUDGET_PATH).read_text(encoding="utf-8"))
    base = _git("merge-base", "HEAD", "origin/main")
    if base.returncode != 0:
        pytest.skip("no origin/main in this checkout to read the budget against")
    on_main = _git("show", f"{base.stdout.strip()}:{BUDGET_PATH}")
    # The file's first appearance is read against itself: there is nothing on main to raise.
    then = tomllib.loads(on_main.stdout) if on_main.returncode == 0 else now
    found = helper().unexplained_raises(then, now)
    assert not found, "\n".join(found)
