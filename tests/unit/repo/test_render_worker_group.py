"""TICKET-1195: the tests that read the shared render of the site run on one xdist worker.

``rendered_site`` (tests/unit/api/conftest.py) is a session fixture: each worker that runs a
test reading it renders the whole site again, about 150 s. Marked with one ``xdist_group``
and run with ``--dist loadgroup``, they all go to one worker, so the site is rendered once a
run, and once a shard in CI. A test with no group keeps to its file's worker, as CI's
``--dist loadfile`` kept it before (tests/unit/repo/test_shards.py).

What is held here: who is in the group, the mode the suite command sets, and, in a pytest of
its own on three workers, where the tests actually ran. These tests never run the suite.
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

ROOT = Path.cwd()
API = Path("tests/unit/api")
PYPROJECT = tomllib.loads(Path("pyproject.toml").read_text(encoding="utf-8"))
WORKFLOW = Path(".github/workflows/ci.yml").read_text(encoding="utf-8")
CONFTEST = Path("tests/conftest.py").read_text(encoding="utf-8")

GROUP = "rendered_site"
"""The group's name: the fixture's own name, so the id of a test in it says what it shares."""

SCANS = {
    "test_retired_words.py": "test_no_retired_word_is_on_any_page",
    "test_figures.py": "test_no_bare_number_reaches_a_page_in_any_scene",
    "test_rates_of_100.py": None,  # its scan reads the render through the fixture `pages`
    "test_display_and_links.py": "test_every_link_on_every_sample_page_opens",
    "test_your_numbers.py": "test_every_link_on_it_opens",
    "test_home_link.py": "test_every_signed_in_page_links_to_home",
}
"""The six whole-site scans the ticket names, as 1097 moved them onto the shared render."""

PLAIN = ("-o", "addopts=", "-p", "no:cacheprovider", "-p", "no:hypothesispytest", "-p", "no:zarr")


def _env() -> dict[str, str]:
    """This process's environment without the suite's switches, nor an outer xdist's."""
    return {k: v for k, v in os.environ.items() if not k.startswith(("TEST_", "PYTEST_"))}


# ---------- who is in the group ----------

RECORD = r"""
import json, sys
import pytest


class Record:
    rows = []

    def pytest_collection_finish(self, session):
        for item in session.items:
            groups = [
                str(m.args[0] if m.args else m.kwargs.get("name", "default"))
                for m in item.iter_markers("xdist_group")
            ]
            reads = "rendered_site" in getattr(item, "fixturenames", ())
            self.rows.append({"id": item.nodeid, "reads": reads, "groups": groups})


record = Record()
code = pytest.main(sys.argv[1:], plugins=[record])
print("ROWS " + json.dumps(record.rows))
sys.exit(code)
"""


@pytest.fixture(scope="module")
def collected() -> list[dict]:
    """Every test collected from the api files that name the render, with its groups and
    whether it reads the render, from a pytest of its own (collection only, nothing runs)."""
    files = sorted(
        p.as_posix() for p in API.glob("test_*.py") if GROUP in p.read_text(encoding="utf-8")
    )
    command = [sys.executable, "-c", RECORD, *files, "--collect-only", "-q", *PLAIN]
    done = subprocess.run(command, capture_output=True, text=True, env=_env(), check=False)
    rows = [line for line in done.stdout.splitlines() if line.startswith("ROWS ")]
    assert done.returncode == 0 and len(rows) == 1, done.stdout[-3000:] + done.stderr[-3000:]
    return json.loads(rows[0][len("ROWS ") :])


def test_every_test_that_reads_the_render_is_in_its_group(collected):
    readers = [row for row in collected if row["reads"]]
    assert readers, "no collected test reads the render"
    outside = [row["id"] for row in readers if row["groups"] != [GROUP]]
    assert not outside, f"{len(outside)} readers of the render outside its group: {outside[:5]}"


def test_no_test_that_does_not_read_it_is_in_the_group(collected):
    """The group is what one worker runs from start to end; nothing else rides along."""
    riders = [row["id"] for row in collected if not row["reads"] and GROUP in row["groups"]]
    assert not riders, riders[:5]


def test_the_six_scans_are_in_the_group(collected):
    grouped = {row["id"] for row in collected if GROUP in row["groups"]}
    for file, name in SCANS.items():
        prefix = f"{(API / file).as_posix()}::{name or ''}"
        assert any(nodeid.startswith(prefix) for nodeid in grouped), f"{file}::{name}"


# ---------- the mode the suite command sets ----------


def test_the_project_command_runs_the_groups_on_one_worker():
    addopts = PYPROJECT["tool"]["pytest"]["ini_options"]["addopts"]
    assert re.search(r"(^|\s)--dist(=|\s+)loadgroup(\s|$)", addopts), addopts


def test_the_ci_tests_step_runs_the_groups_on_one_worker():
    run = re.search(r"- name: Tests\n\s+run: (.+)", WORKFLOW)
    assert run and re.search(r"(^|\s)--dist loadgroup(\s|$)", run.group(1)), run
    assert "loadfile" not in run.group(1)


def _helper():
    spec = importlib.util.find_spec("tests.helpers.worker_groups")
    assert spec is not None, "no tests/helpers/worker_groups.py: nothing keeps a file together"
    from tests.helpers import worker_groups

    return worker_groups


@pytest.mark.parametrize(
    ("nodeid", "scope"),
    [
        ("tests/a.py::test_one", "tests/a.py"),
        ("tests/a.py::Class::test_one", "tests/a.py"),
        ("tests/a.py::test_one[x-1]", "tests/a.py"),
        ("tests/a.py::test_one[me@site]", "tests/a.py"),  # an @ inside a parameter is no group
        ("tests/a.py::test_one@rendered_site", "rendered_site"),
        ("tests/b.py::test_two[me@site]@rendered_site", "rendered_site"),
    ],
)
def test_a_test_goes_with_its_group_else_with_its_file(nodeid, scope):
    """xdist writes a test's group after the last @ of its id, under --dist loadgroup only."""
    assert _helper().scope_of(nodeid) == scope


def test_the_suite_conftest_hands_xdist_the_scheduler():
    configure = re.search(r"^def pytest_configure\(config\):\n((?:    .*\n|\n)+)", CONFTEST, re.M)
    assert configure and "worker_groups.register(config)" in configure.group(1)


def test_any_other_mode_keeps_xdists_own_scheduler():
    class Config:
        def __init__(self, dist):
            self.dist = dist

        def getvalue(self, name):
            assert name == "dist"
            return self.dist

    for dist in ("no", "load", "loadfile", "loadscope", "worksteal", "each"):
        assert _helper().scheduler(Config(dist), None) is None, dist


# ---------- where the tests actually ran ----------

SUITE = {
    "test_a.py": ["", "", "", ""],
    "test_b.py": ["", "", "", ""],
    "test_c.py": ["g", "g", "", ""],
    "test_d.py": ["g", "g"],
}
"""A made-up suite: per file, each test's group ('' for none)."""

TEST = """
@pytest.mark.xdist_group("{group}")
def test_{n}():
    _where("{file}", {n}, "{group}")
"""
PLAIN_TEST = """
def test_{n}():
    _where("{file}", {n}, "")
"""
HEAD = """import os
from pathlib import Path

import pytest


def _where(file, n, group):
    out = Path(os.environ["WHERE_OUT"]) / f"{file}-{n}"
    out.write_text(f"{group} {os.environ['PYTEST_XDIST_WORKER']}", encoding="utf-8")
"""
CONFTEST_OF_THE_SUITE = """from tests.helpers import worker_groups


def pytest_configure(config):
    worker_groups.register(config)
"""


def test_on_three_workers_a_group_runs_on_one_and_a_file_on_one(tmp_path):
    pytest.importorskip("xdist")
    suite, out = tmp_path / "suite", tmp_path / "out"
    suite.mkdir()
    out.mkdir()
    (suite / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
    (suite / "conftest.py").write_text(CONFTEST_OF_THE_SUITE, encoding="utf-8")
    for file, groups in SUITE.items():
        body = [HEAD]
        for n, group in enumerate(groups):
            shape = TEST if group else PLAIN_TEST
            body.append(shape.format(n=n, file=file, group=group))
        (suite / file).write_text("\n".join(body), encoding="utf-8")
    env = _env() | {"WHERE_OUT": str(out), "PYTHONPATH": str(ROOT)}
    command = [sys.executable, "-m", "pytest", "-n", "3", "--dist", "loadgroup", *PLAIN, "-q"]
    done = subprocess.run(command, cwd=suite, capture_output=True, text=True, env=env, check=False)
    assert done.returncode == 0, done.stdout[-3000:] + done.stderr[-3000:]

    ran = {p.name: p.read_text(encoding="utf-8").split(" ") for p in out.iterdir()}
    assert len(ran) == sum(len(groups) for groups in SUITE.values()), sorted(ran)
    workers_of_group = {worker for group, worker in ran.values() if group == "g"}
    assert len(workers_of_group) == 1, workers_of_group
    for file in SUITE:
        workers = {w for name, (g, w) in ran.items() if name.startswith(file) and not g}
        assert len(workers) <= 1, (file, workers)
    assert len({worker for _, worker in ran.values()}) > 1, "everything ran on one worker"
