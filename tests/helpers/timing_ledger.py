"""The timing ledger [TICKET-1120]: what each test cost, in wall and CPU seconds.

Off unless TEST_TIMING_LEDGER names the file to write. tests/conftest.py calls register();
with the switch off nothing is registered, so no hook in this module runs.

Under pytest-xdist each worker times its own phases and its own collection and puts both on
the report, which carries its extra attributes to the controller. The controller receives
every worker's reports and is the only process that writes.

The file holds test ids and seconds, nothing else; the repository's path and the home folder
are taken out of the ids. Reading it back, as the table in a CI job summary:

    uv run python -m tests.helpers.timing_ledger <file>
"""

from __future__ import annotations

import json
import os
import re
import sys
import time
from pathlib import Path

import pytest

SWITCH = "TEST_TIMING_LEDGER"
# pytest's name for the phase -> the ledger's.
PHASES = {"setup": "setup", "call": "test", "teardown": "teardown"}
TOP = 30


def register(config) -> None:
    """Start recording, if the switch names a file."""
    named = os.environ.get(SWITCH)
    if named:
        worker = getattr(config, "workerinput", {}).get("workerid")
        recorder = Recorder(Path(named).resolve(), config.rootpath, worker)
        config.pluginmanager.register(recorder, "timing-ledger")


def _scrub(text: str, root: Path) -> str:
    """A parametrised id can spell out a path: keep the repo's and the home folder's out."""
    for folder, stand_in in ((root, "."), (Path.home(), "<home>")):
        # As posix, as the OS writes it, and as an id escapes its backslashes.
        for spelt in (folder.as_posix(), str(folder), str(folder).replace("\\", "\\\\")):
            if len(spelt) > 1:
                # Neither stand-in holds a backslash, so it is safe as a replacement string.
                text = re.sub(re.escape(spelt), stand_in, text, flags=re.IGNORECASE)
    return text


class Recorder:
    def __init__(self, path: Path, root: Path, worker: str | None = None) -> None:
        self.path, self.root, self.worker = path, root, worker
        self.started = time.perf_counter()
        self.tests: dict[str, dict] = {}
        self.collections: dict[str, dict] = {}  # by the process that collected
        self._collection = {"wall": 0.0, "cpu": 0.0}  # this process's own
        self._cpu: dict[tuple[str, str], float] = {}

    # --- in the process that runs the tests ---

    @pytest.hookimpl(hookwrapper=True, tryfirst=True)
    def pytest_collection(self):
        wall, cpu = time.perf_counter(), time.process_time()
        yield
        self._collection = {"wall": time.perf_counter() - wall, "cpu": time.process_time() - cpu}

    def _timed(self, item, when: str):
        start = time.process_time()
        yield
        self._cpu[item.nodeid, when] = time.process_time() - start

    @pytest.hookimpl(hookwrapper=True, tryfirst=True)
    def pytest_runtest_setup(self, item):
        yield from self._timed(item, "setup")

    @pytest.hookimpl(hookwrapper=True, tryfirst=True)
    def pytest_runtest_call(self, item):
        yield from self._timed(item, "call")

    @pytest.hookimpl(hookwrapper=True, tryfirst=True)
    def pytest_runtest_teardown(self, item):
        yield from self._timed(item, "teardown")

    @pytest.hookimpl(hookwrapper=True)
    def pytest_runtest_makereport(self, item, call):
        report = (yield).get_result()
        report.timing_ledger = {
            "worker": self.worker or "main",
            "cpu": self._cpu.pop((item.nodeid, call.when), 0.0),
            "collection": self._collection,
        }

    # --- in the process that writes: the only one, or the xdist controller ---

    def pytest_runtest_logreport(self, report) -> None:
        phase = PHASES.get(report.when)
        if self.worker or phase is None:
            return
        # A report xdist makes up for a crashed worker carries no times of ours.
        sent = getattr(report, "timing_ledger", None)
        name = _scrub(report.nodeid, self.root)
        # None stays None for a phase that never ran, such as a skipped test's.
        test = self.tests.setdefault(
            name,
            {"id": name}
            | {f"{p}_{clock}": None for p in PHASES.values() for clock in ("wall", "cpu")},
        )
        cpu = sent["cpu"] if sent else 0.0
        for key, seconds in ((f"{phase}_wall", report.duration), (f"{phase}_cpu", cpu)):
            test[key] = (test[key] or 0.0) + float(seconds)
        if sent:
            self.collections[sent["worker"]] = sent["collection"]

    def document(self) -> dict:
        processes = self.collections or {"main": self._collection}
        # Workers collect side by side: the longest is the wait, the CPU adds up.
        collection = {
            "wall": max(c["wall"] for c in processes.values()),
            "cpu": sum(c["cpu"] for c in processes.values()),
            "processes": processes,
        }
        tests = list(self.tests.values())
        return {
            "format": 1,
            "run": {
                "wall": time.perf_counter() - self.started,
                "cpu": collection["cpu"] + sum(_sum(t, "cpu") for t in tests),
            },
            "collection": collection,
            "tests": tests,
        }

    def pytest_sessionfinish(self) -> None:
        if not self.worker:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(self.document(), indent=1), encoding="utf-8")

    def pytest_terminal_summary(self, terminalreporter) -> None:
        if not self.worker and self.path.is_file():
            terminalreporter.section("timing ledger")
            document = json.loads(self.path.read_text(encoding="utf-8"))
            terminalreporter.write_line(table(document))


def _sum(test: dict, clock: str) -> float:
    return sum(test[f"{phase}_{clock}"] or 0.0 for phase in PHASES.values())


def table(document: dict) -> str:
    tests, collection, run = document["tests"], document["collection"], document["run"]

    lines = [
        "seconds by phase",
        f"{'wall':>10}{'cpu':>10}  phase",
        f"{collection['wall']:10.2f}{collection['cpu']:10.2f}  collection",
    ]
    for phase in PHASES.values():
        wall, cpu = (sum(t[f"{phase}_{clock}"] or 0.0 for t in tests) for clock in ("wall", "cpu"))
        lines.append(f"{wall:10.2f}{cpu:10.2f}  {phase}")

    folders: dict[str, list[dict]] = {}
    for test in tests:
        file = test["id"].split("::", 1)[0]
        folders.setdefault(file.rsplit("/", 1)[0] if "/" in file else ".", []).append(test)
    lines += [
        "",
        "seconds by test folder (wall, all three phases unless named)",
        f"{'wall':>10}{'setup':>10}{'cpu':>10}{'tests':>7}  folder",
    ]
    for folder, held in sorted(folders.items(), key=lambda f: -sum(_sum(t, "wall") for t in f[1])):
        wall, cpu = (sum(_sum(t, clock) for t in held) for clock in ("wall", "cpu"))
        setup = sum(t["setup_wall"] or 0.0 for t in held)
        lines.append(f"{wall:10.2f}{setup:10.2f}{cpu:10.2f}{len(held):7d}  {folder}")

    for title, seconds in (
        (f"{TOP} slowest tests (wall, setup + test + teardown)", lambda t: _sum(t, "wall")),
        (f"{TOP} slowest setups (wall)", lambda t: t["setup_wall"] or 0.0),
    ):
        lines += ["", title]
        lines += [
            f"{seconds(t):10.2f}  {t['id']}" for t in sorted(tests, key=seconds, reverse=True)[:TOP]
        ]

    lines += [
        "",
        "CPU against wall time",
        f"{run['cpu']:10.2f}  CPU seconds: collection and every test phase, all processes",
        f"{run['wall']:10.2f}  wall seconds: the run, from pytest's configure to its end",
        f"{run['cpu'] / run['wall'] if run['wall'] else 0.0:10.2f}  CPU / wall",
    ]
    return "\n".join(lines)


def main(argv: list[str]) -> None:
    document = json.loads(Path(argv[0]).read_text(encoding="utf-8"))
    sys.stdout.write(f"```\n{table(document)}\n```\n")


if __name__ == "__main__":
    main(sys.argv[1:])
