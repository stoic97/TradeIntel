"""The suite in shards: every test file in exactly one, and one check to require.

CI splits the suite by test file across jobs that run at once. These tests pin the split
(tests/helpers/shards.py), the option that applies it, the line the last job prints, and
the workflow that ties them together. They never run the suite.
"""

from __future__ import annotations

import ast
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from tests.helpers import shards

ROOT = Path.cwd()
WORKFLOW = Path(".github/workflows/ci.yml").read_text(encoding="utf-8")
CI_SHARDS = 4


def _job(name: str) -> str:
    """The text of the workflow job with this key, up to the next job."""
    match = re.search(
        rf"^  {re.escape(name)}:\n(.*?)(?=^  [\w-]+:\n|\Z)", WORKFLOW, re.MULTILINE | re.DOTALL
    )
    assert match, f"no job named '{name}' in ci.yml"
    return match.group(1)


def _config(shard: str | None):
    return SimpleNamespace(rootpath=ROOT, getoption=lambda name, default=None: shard)


# --- the split ---


@pytest.mark.parametrize("count", [1, 2, 3, 4, 5, 6, 8])
def test_every_test_file_is_in_exactly_one_shard(count):
    files = shards.all_test_files(ROOT)
    assert files, "no test files found under tests/"
    held = [file for index in range(1, count + 1) for file in shards.share(ROOT, index, count)]
    assert sorted(held) == files


def test_the_split_puts_the_heaviest_first_and_evens_the_load():
    weights = {"a": 5, "b": 4, "c": 3, "d": 3, "e": 1}
    assert shards.split(weights, 2) == [["a", "d"], ["b", "c", "e"]]


def test_the_split_does_not_depend_on_the_order_it_is_given():
    weights = {f"tests/test_{n}.py": (n * 7) % 5 + 1 for n in range(40)}
    backwards = dict(reversed(list(weights.items())))
    assert shards.split(weights, 4) == shards.split(backwards, 4)


def test_a_file_with_no_recorded_weight_gets_the_middle_one():
    weights = shards.weigh(["a", "b", "c", "new"], {"a": 1.0, "b": 2.0, "c": 9.0, "gone": 50.0})
    assert weights == {"a": 10, "b": 20, "c": 90, "new": 20}


def test_no_weights_at_all_still_places_every_file():
    assert shards.weigh(["a", "b"], {}) == {"a": 10, "b": 10}


def test_the_recorded_weights_are_seconds_by_test_file():
    recorded = shards.recorded_weights()
    assert recorded, "tests/helpers/shard_weights.json is missing or empty"
    assert list(recorded) == sorted(recorded)
    for name, seconds in recorded.items():
        assert shards.is_test_file(Path(name)) and seconds >= 0, name


# --- the option ---


@pytest.mark.parametrize("text, wanted", [("1/1", (1, 1)), ("2/4", (2, 4)), ("4/4", (4, 4))])
def test_the_option_reads_i_of_n(text, wanted):
    assert shards.parse(text) == wanted


@pytest.mark.parametrize("text", ["0/4", "5/4", "2", "a/b", "1/2/3", ""])
def test_the_option_refuses_anything_else(text):
    with pytest.raises(ValueError):
        shards.parse(text)


def test_without_the_option_nothing_is_skipped():
    for file in shards.all_test_files(ROOT):
        assert shards.ignore(ROOT / file, _config(None)) is None


def test_with_the_option_a_file_outside_the_share_is_skipped_before_it_is_imported():
    mine = shards.share(ROOT, 2, CI_SHARDS)
    for file in shards.all_test_files(ROOT):
        skipped = shards.ignore(ROOT / file, _config(f"2/{CI_SHARDS}"))
        assert skipped is (None if file in mine else True), file


def test_the_option_leaves_conftest_and_helpers_alone():
    for name in ("tests/conftest.py", "tests/helpers/shards.py", "tests/unit/repo"):
        assert shards.ignore(ROOT / name, _config("1/2")) is None


def _collected(*extra: str) -> list[str]:
    """The test files pytest itself collects from this folder, in a process of its own."""
    env = {k: v for k, v in os.environ.items() if not k.startswith(("TEST_", "PYTEST_"))}
    command = [
        sys.executable,
        "-m",
        "pytest",
        "tests/unit/repo",
        "--collect-only",
        "-q",
        "-o",
        "addopts=",
        "-p",
        "no:cacheprovider",
        *extra,
    ]
    done = subprocess.run(command, capture_output=True, text=True, env=env, check=False)
    assert done.returncode == 0, done.stdout + done.stderr
    return sorted({line.split("::", 1)[0] for line in done.stdout.splitlines() if "::" in line})


def test_pytest_collects_each_file_in_one_shard_and_none_twice():
    whole = _collected()
    first, second = _collected("--shard", "1/2"), _collected("--shard", "2/2")
    assert first and second
    assert not set(first) & set(second)
    assert sorted(first + second) == whole


# --- a shard's own run ---


def _run_config(shard: str | None, worker: bool = False):
    registered = []
    plugins = SimpleNamespace(register=lambda *a: registered.append(a))
    config = SimpleNamespace(
        rootpath=ROOT, pluginmanager=plugins, getoption=lambda name, default=None: shard
    )
    if worker:
        config.workerinput = {"workerid": "gw0"}
    return config, registered


def test_totals_are_written_for_a_shard_when_the_switch_names_a_file(monkeypatch, tmp_path):
    monkeypatch.setenv(shards.TOTALS_SWITCH, str(tmp_path / "shard_totals.json"))
    config, registered = _run_config("2/4")
    shards.register(config)
    assert len(registered) == 1


@pytest.mark.parametrize(
    "shard, worker, switch",
    [
        (None, False, True),
        ("2/4", True, True),
        ("2/4", False, False),
    ],
    ids=["not a shard", "an xdist worker", "switch off"],
)
def test_totals_are_written_by_nothing_else(monkeypatch, tmp_path, shard, worker, switch):
    """A test can start a pytest run of its own inside a shard. It inherits the switch from
    the environment but is not a shard, and must write nothing."""
    monkeypatch.delenv(shards.TOTALS_SWITCH, raising=False)
    if switch:
        monkeypatch.setenv(shards.TOTALS_SWITCH, str(tmp_path / "shard_totals.json"))
    config, registered = _run_config(shard, worker)
    shards.register(config)
    assert registered == []


def _items(*names: str) -> list:
    return [SimpleNamespace(nodeid=name) for name in names]


def test_a_shard_starts_its_slowest_files_first(monkeypatch):
    files = ["tests/a.py", "tests/b.py", "tests/c.py"]
    monkeypatch.setattr(shards, "all_test_files", lambda root: files)
    monkeypatch.setattr(shards, "recorded_weights", lambda: {"tests/a.py": 1.0, "tests/b.py": 90.0})
    items = _items(
        "tests/a.py::one",
        "tests/a.py::two",
        "tests/b.py::one",
        "tests/c.py::one",
        "tests/b.py::two",
    )
    shards.order(items, _config("1/2"))
    assert [item.nodeid for item in items] == [
        "tests/b.py::one",
        "tests/b.py::two",
        "tests/c.py::one",
        "tests/a.py::one",
        "tests/a.py::two",
    ]


def test_a_run_that_is_not_a_shard_keeps_its_order(monkeypatch):
    monkeypatch.setattr(shards, "recorded_weights", lambda: {"tests/b.py": 90.0})
    items = _items("tests/a.py::one", "tests/b.py::one")
    shards.order(items, _config(None))
    assert [item.nodeid for item in items] == ["tests/a.py::one", "tests/b.py::one"]


def test_the_weights_are_wall_seconds_not_cpu():
    test = {
        "id": "tests/a.py::one",
        "setup_wall": 1.0,
        "test_wall": 2.0,
        "teardown_wall": None,
        "setup_cpu": 0.1,
        "test_cpu": 0.2,
        "teardown_cpu": None,
    }
    ledger = {"tests": [test, test | {"id": "tests/a.py::two"}]}
    assert shards.weights_from([ledger]) == {"tests/a.py": 6.0}


def test_a_shard_keeps_each_files_tests_on_one_worker():
    """A file can build something once per process for its tests to share. Spread over
    workers, each worker builds it again. Under loadgroup a test with no xdist_group keeps
    to its file's worker (tests/helpers/worker_groups.py, test_render_worker_group.py)."""
    run = re.search(r"- name: Tests\n\s+run: (.+)", _job("tests"))
    assert run and "--dist loadgroup" in run.group(1) and "worksteal" not in run.group(1)


# --- the line the last job prints ---


def _totals(shard: str, passed: int = 10, skipped: int = 1, **other) -> dict:
    return {
        "shard": shard,
        "exit": 0,
        "passed": passed,
        "skipped": skipped,
        "failed": 0,
        "error": 0,
    } | other


def test_the_total_line_adds_every_shard():
    documents = [_totals("2/3", 5, 0), _totals("1/3", 10, 2), _totals("3/3", 7, 1)]
    assert shards.total_line(documents) == "22 passed, 3 skipped"


@pytest.mark.parametrize(
    "documents",
    [
        [],
        [_totals("1/3"), _totals("2/3")],
        [_totals("1/2"), _totals("1/2")],
        [_totals("1/2"), _totals("2/3")],
        [_totals("1/2"), _totals("2/2", failed=1)],
        [_totals("1/2"), _totals("2/2", error=1)],
        [_totals("1/2"), _totals("2/2", exit=1)],
    ],
    ids=["none", "one missing", "one twice", "two splits", "a failure", "an error", "a bad exit"],
)
def test_the_total_line_refuses_a_run_that_is_not_whole_and_green(documents):
    with pytest.raises(ValueError):
        shards.total_line(documents)


def test_the_command_exits_1_when_a_shard_is_missing(tmp_path, capsys):
    only = tmp_path / "shard_totals.json"
    only.write_text(json.dumps(_totals("1/2")), encoding="utf-8")
    assert shards.main(["totals", str(only), str(tmp_path / "never_written.json")]) == 1
    assert "::error::" in capsys.readouterr().out


def test_the_shards_ledgers_merge_into_one_of_the_same_format():
    def ledger(wall, cpu, test):
        return {
            "format": 1,
            "run": {"wall": wall, "cpu": cpu},
            "collection": {
                "wall": 2.0,
                "cpu": 3.0,
                "processes": {"gw0": {"wall": 2.0, "cpu": 3.0}},
            },
            "tests": [{"id": test}],
        }

    merged = shards.merge_ledgers(
        [ledger(50.0, 100.0, "tests/b.py::t"), ledger(70.0, 120.0, "tests/a.py::t")]
    )
    assert merged["format"] == 1
    assert merged["run"] == {"wall": 70.0, "cpu": 220.0}
    assert merged["collection"]["cpu"] == 6.0
    assert sorted(merged["collection"]["processes"]) == ["shard1-gw0", "shard2-gw0"]
    assert [t["id"] for t in merged["tests"]] == ["tests/a.py::t", "tests/b.py::t"]


def test_the_helper_runs_without_pytest_installed():
    """The last job runs it on the runner's own interpreter, with nothing installed."""
    tree = ast.parse(Path("tests/helpers/shards.py").read_text(encoding="utf-8"))
    imported = {
        alias.name.split(".")[0]
        for node in tree.body
        if isinstance(node, ast.Import)
        for alias in node.names
    }
    imported |= {
        (node.module or "").split(".")[0] for node in tree.body if isinstance(node, ast.ImportFrom)
    }
    assert imported <= set(sys.stdlib_module_names) | {"__future__"}, imported


# --- the workflow ---


def test_the_tests_job_runs_every_shard_and_lets_each_finish():
    job = _job("tests")
    listed = re.search(r"^\s+shard: \[([\d, ]+)\]$", job, re.MULTILINE)
    assert listed, "the tests job has no shard matrix"
    assert [int(n) for n in listed.group(1).split(",")] == list(range(1, CI_SHARDS + 1))
    assert re.search(r"^\s+fail-fast: false$", job, re.MULTILINE)
    run = re.search(r"- name: Tests\n\s+run: (.+)", job)
    assert run and "--shard ${{ matrix.shard }}/${{ strategy.job-total }}" in run.group(1)
    assert f"{shards.TOTALS_SWITCH}:" in job


def test_one_job_is_named_checks_and_it_needs_lint_and_every_shard():
    """Branch protection requires the name. always() makes it run, and fail, when a job
    before it failed, was cancelled or was skipped: a skipped required check would pass."""
    job = _job("checks")
    assert re.search(r"^    name: checks$", job, re.MULTILINE)
    assert re.search(r"^    needs: \[lint, tests\]$", job, re.MULTILINE)
    assert re.search(r"^    if: always\(\)$", job, re.MULTILINE)
    for needed in ("lint", "tests"):
        assert f'test "${{{{ needs.{needed}.result }}}}" = "success"' in job
    assert "python3 tests/helpers/shards.py totals" in job
    assert len(re.findall(r"^    name: checks$", WORKFLOW, re.MULTILINE)) == 1


def test_lint_keeps_the_boundary_and_ruff():
    job = _job("lint")
    assert "services\\.research" in job and "ruff check ." in job


def test_the_research_fits_are_not_sharded_and_not_required():
    job = _job("research-fits")
    assert "--shard" not in job and "continue-on-error: true" in job
    assert "research-fits" not in _job("checks")
