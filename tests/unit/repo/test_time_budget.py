"""TICKET-1127: the suite's time budget - a run's timing ledger read against tests/time_budget.toml.

Gate lines 2, 4 and 5: the comparison fails a ledger over budget, with a table of what went
over and the ten tests that cost most, and passes one under it; it counts CPU seconds, never
wall time, with the tolerance written in the file; CI writes the report to the job summary
and, until five green runs of main are on the ticket, never fails the job.
Ledgers here are made up, in the ledger's own format (tests/helpers/timing_ledger.py).
"""

from __future__ import annotations

import importlib
import json
import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
HELPER = ROOT / "tests" / "helpers" / "time_budget.py"
BUDGET_FILE = ROOT / "tests" / "time_budget.toml"
WORKFLOW = ROOT / ".github" / "workflows" / "ci.yml"

BUDGET = {
    "budget": {"total_cpu_seconds": 100.0, "slowest_test_cpu_seconds": 5.0, "tolerance": 0.05},
    "change": [
        {
            "date": "2026-12-03",
            "why": "first",
            "total_cpu_seconds": 100.0,
            "slowest_test_cpu_seconds": 5.0,
            "tolerance": 0.05,
        }
    ],
}
BUDGET_TOML = """[budget]
total_cpu_seconds = 100.0
slowest_test_cpu_seconds = 5.0
tolerance = 0.05

[[change]]
date = 2026-12-03
why = "first"
total_cpu_seconds = 100.0
slowest_test_cpu_seconds = 5.0
tolerance = 0.05
"""


def helper():
    assert HELPER.is_file(), "no tests/helpers/time_budget.py"
    return importlib.import_module("tests.helpers.time_budget")


def row(name: str, cpu: float, wall: float | None = None) -> dict:
    """One ledger row: the CPU split over setup and test, teardown nil as a skipped one's."""
    wall = cpu if wall is None else wall
    return {
        "id": name,
        "setup_wall": wall / 2,
        "setup_cpu": cpu / 2,
        "test_wall": wall / 2,
        "test_cpu": cpu / 2,
        "teardown_wall": None,
        "teardown_cpu": None,
    }


def ledger(rows: list[dict], collection_cpu: float = 1.0, wall: float | None = None) -> dict:
    cpu = collection_cpu + sum(r["setup_cpu"] + r["test_cpu"] for r in rows)
    return {
        "format": 1,
        "run": {"wall": cpu if wall is None else wall, "cpu": cpu},
        "collection": {
            "wall": collection_cpu,
            "cpu": collection_cpu,
            "processes": {"main": {"wall": collection_cpu, "cpu": collection_cpu}},
        },
        "tests": rows,
    }


def run_cli(tmp_path: Path, document: dict, capsys) -> tuple[int, str]:
    ledger_file, budget_file = tmp_path / "ledger.json", tmp_path / "budget.toml"
    ledger_file.write_text(json.dumps(document), encoding="utf-8")
    budget_file.write_text(BUDGET_TOML, encoding="utf-8")
    code = helper().main([str(ledger_file), str(budget_file)])
    return code, capsys.readouterr().out


UNDER = ledger([row(f"tests/unit/a/test_x.py::test_{i}", 2.0) for i in range(20)])  # 41 s
WHOLE_OVER = ledger([row(f"tests/unit/a/test_x.py::test_{i}", 4.0) for i in range(30)])  # 121 s
ONE_OVER = ledger(
    [row("tests/unit/a/test_x.py::test_fast", 1.0), row("tests/unit/b/test_y.py::test_crawl", 9.0)]
)


# ---------- line 4: over budget fails, under passes ----------


def test_a_ledger_under_budget_passes(tmp_path, capsys):
    assert helper().compare(UNDER, BUDGET).within
    code, out = run_cli(tmp_path, UNDER, capsys)
    assert code == 0, out
    assert "Within the time budget" in out


def test_a_whole_run_over_budget_fails(tmp_path, capsys):
    verdict = helper().compare(WHOLE_OVER, BUDGET)
    assert not verdict.within
    assert [o.what for o in verdict.over] == ["the whole run"]
    code, out = run_cli(tmp_path, WHOLE_OVER, capsys)
    assert code == 1, out
    assert "Over the time budget" in out


def test_one_test_over_its_limit_fails_though_the_total_is_under(tmp_path, capsys):
    verdict = helper().compare(ONE_OVER, BUDGET)
    assert [o.what for o in verdict.over] == ["tests/unit/b/test_y.py::test_crawl"]
    code, out = run_cli(tmp_path, ONE_OVER, capsys)
    assert code == 1, out


def test_the_report_tables_what_went_over_and_the_ten_that_cost_most(tmp_path, capsys):
    rows = [row(f"tests/unit/a/test_x.py::test_{i:02d}", float(i)) for i in range(1, 13)]
    code, out = run_cli(tmp_path, ledger(rows), capsys)
    assert code == 1
    over, _, top = out.partition("tests that cost most")
    assert "What went over" in over
    # 78 + 1 collection against 100: the total is within; tests 06 to 12 are over 5 * 1.05.
    for i in range(6, 13):
        assert f"`tests/unit/a/test_x.py::test_{i:02d}` | {float(i):.2f} | 5.00 |" in over, over
    assert "test_05`" not in over and "the whole run" not in over
    listed = re.findall(r"test_x\.py::test_(\d\d)", top)
    assert listed == [f"{i:02d}" for i in range(12, 2, -1)], listed  # ten, costliest first


# ---------- line 5: CPU seconds, not wall, with the tolerance in the file ----------


def test_wall_time_is_never_counted():
    slow_wall = ledger([row("tests/unit/a/test_x.py::test_sleeps", 0.5, wall=500.0)], wall=900.0)
    assert helper().compare(slow_wall, BUDGET).within


def test_the_tolerance_lets_runner_noise_through_and_no_more():
    def total(cpu: float) -> dict:
        return ledger([row(f"t.py::test_{i}", cpu / 40) for i in range(40)], collection_cpu=0.0)

    assert helper().compare(total(104.0), BUDGET).within
    assert not helper().compare(total(106.0), BUDGET).within


def test_the_budget_file_holds_the_two_numbers_the_tolerance_and_its_change_list():
    assert BUDGET_FILE.is_file(), "no tests/time_budget.toml"
    text = BUDGET_FILE.read_text(encoding="utf-8")
    budget = tomllib.loads(text)
    numbers = budget["budget"]
    assert numbers["total_cpu_seconds"] > 0 and numbers["slowest_test_cpu_seconds"] > 0
    assert 0 <= numbers["tolerance"] < 1
    assert budget["change"], "the file's change list is empty"
    for change in budget["change"]:
        assert change.get("date") and str(change.get("why", "")).strip(), change
    assert "wall" not in "".join(numbers)  # every number counts CPU seconds


def test_ci_reports_the_budget_after_the_tests_and_never_fails_the_job_yet():
    checks = WORKFLOW.read_text(encoding="utf-8").split("\n  research-fits:")[0]
    assert "tests.helpers.time_budget" in checks, "the checks job never reads the budget"
    start = checks.rindex("- name:", 0, checks.index("tests.helpers.time_budget"))
    step = checks[start:].split("\n      - ", 1)[0]
    assert checks.index("- name: Tests") < start
    assert "GITHUB_STEP_SUMMARY" in step and "if: always()" in step
    # Report-only until five green runs of main are on the ticket (gate line 5).
    assert "continue-on-error: true" in step


def test_the_readme_says_what_the_budget_is_and_that_it_only_tightens():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "tests/time_budget.toml" in readme
    assert "only tightens" in readme.lower()
