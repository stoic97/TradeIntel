"""TICKET-1120: the timing ledger - what each test cost, with setup apart from the test.

pytest runs in a subprocess on a throwaway project of two made-up tests, with the repo's real
tests/conftest.py loaded, once with the switch on and once with it off. No network.
"""

from __future__ import annotations

import importlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from _pytest.reports import TestReport

ROOT = Path(__file__).resolve().parents[3]
SWITCH = "TEST_TIMING_LEDGER"
HELPER = ROOT / "tests" / "helpers" / "timing_ledger.py"
SECTIONS = (
    "seconds by phase",
    "seconds by test folder",
    "30 slowest tests",
    "30 slowest setups",
    "CPU against wall time",
)
TIMES = tuple(
    f"{phase}_{clock}" for phase in ("setup", "test", "teardown") for clock in ("wall", "cpu")
)

TINY = """import time
from pathlib import Path

import pytest


@pytest.fixture()
def slow_setup():
    time.sleep(0.2)


def test_tiny(slow_setup):
    start = time.process_time()
    while time.process_time() - start < 0.05:
        pass


@pytest.mark.parametrize("where", [Path(__file__).parent.as_posix()])
def test_named_after_a_path(where):
    pass
"""


def run_tiny(project: Path, ledger: Path | None) -> str:
    (project / "tests").mkdir(parents=True)
    (project / "tests" / "test_tiny.py").write_text(TINY, encoding="utf-8")
    (project / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if k not in (SWITCH, "PYTEST_ADDOPTS")}
    env.update(PYTHONPATH=str(ROOT), PYTHONUTF8="1")
    if ledger is not None:
        env[SWITCH] = str(ledger)
    run = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-p",
            "no:hypothesispytest",
            "-p",
            "no:zarr",
            "-p",
            "no:cacheprovider",
            "-p",
            "tests.conftest",
            "-c",
            "pytest.ini",
            "tests",
        ],
        cwd=project,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    assert run.returncode == 0, run.stdout + run.stderr
    return run.stdout


@pytest.fixture(scope="module")
def switched_on(tmp_path_factory) -> tuple[Path, str]:
    project = tmp_path_factory.mktemp("on")
    ledger = project / "out" / "ledger.json"
    return ledger, run_tiny(project, ledger)


def written(ledger: Path) -> dict:
    assert ledger.is_file(), "the switch was on and no file was written"
    return json.loads(ledger.read_text(encoding="utf-8"))


def helper():
    assert HELPER.is_file(), "no tests/helpers/timing_ledger.py"
    return importlib.import_module("tests.helpers.timing_ledger")


def test_the_file_lists_each_test_with_wall_and_cpu_per_phase(switched_on):
    tests = {t["id"]: t for t in written(switched_on[0])["tests"]}
    assert len(tests) == 2, sorted(tests)
    tiny = tests["tests/test_tiny.py::test_tiny"]
    assert all(isinstance(tiny[key], float) for key in TIMES), tiny
    # The sleep is setup's, and costs wall time but no CPU; the busy loop is the test's.
    assert tiny["setup_wall"] >= 0.18 > tiny["setup_cpu"], tiny
    assert tiny["test_cpu"] >= 0.03, tiny


def test_the_file_has_the_collection_time_and_the_run_totals(switched_on):
    document = written(switched_on[0])
    assert document["collection"]["wall"] > 0 and document["collection"]["cpu"] >= 0
    assert document["run"]["wall"] > 0.2 and document["run"]["cpu"] >= 0.03


def test_the_file_holds_no_path_from_the_machine(switched_on):
    text = written(switched_on[0]) and switched_on[0].read_text(encoding="utf-8")
    project = switched_on[0].parents[1]
    assert project.name not in text, text
    assert Path.home().as_posix().lower() not in text.lower(), text


def test_the_run_ends_with_the_table(switched_on):
    output = switched_on[1]
    missing = [s for s in SECTIONS if s not in output]
    assert not missing, f"the run's output has no: {missing}\n{output}"


def test_switched_off_it_writes_nothing(tmp_path):
    output = run_tiny(tmp_path / "off", None)
    assert [p.name for p in (tmp_path / "off").rglob("*.json")] == []
    assert not [s for s in SECTIONS if s in output], output


def test_a_workers_report_keeps_its_times_on_the_way_to_the_controller(tmp_path):
    """What -n rests on: a report crosses processes as pytest's own serialised form, and the
    controller, which collects nothing itself, takes CPU and collection time off each one."""
    recorder = helper().Recorder(tmp_path / "l.json", ROOT)
    for worker, collected in (("gw0", 2.0), ("gw1", 3.0)):
        report = TestReport(
            nodeid=f"tests/unit/a/test_{worker}.py::test_x",
            location=("f", 0, "test_x"),
            keywords={},
            outcome="passed",
            longrepr=None,
            when="call",
            duration=1.5,
        )
        report.timing_ledger = {
            "worker": worker,
            "cpu": 1.0,
            "collection": {"wall": collected, "cpu": 0.5},
        }
        recorder.pytest_runtest_logreport(TestReport._from_json(report._to_json()))
    document = recorder.document()
    assert [(t["test_wall"], t["test_cpu"]) for t in document["tests"]] == [(1.5, 1.0)] * 2
    # Workers collect side by side: the longest is the wait, the CPU adds up.
    assert (document["collection"]["wall"], document["collection"]["cpu"]) == (3.0, 1.0)
    assert document["run"]["cpu"] == 3.0


def test_ci_turns_the_switch_on_uploads_the_file_and_writes_the_summary():
    workflow = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    checks = workflow.split("\n  research-fits:")[0]
    for wanted in (SWITCH, "actions/upload-artifact@", "GITHUB_STEP_SUMMARY"):
        assert wanted in checks, f"the checks job has no {wanted}"


def test_the_readme_says_how_to_make_and_read_the_file():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert SWITCH in readme and "before and after" in readme.lower()
