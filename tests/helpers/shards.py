"""Shards: the suite split by test file across CI jobs that run at once.

`--shard i/n` keeps the i-th of n shares of the test files and skips the others at
collection, so a job never imports a test file outside its share. The split is a plain
function of the test files in the commit and the committed weights beside this file
(wall seconds per file, from the timing ledger); a file with no weight gets the middle
one. A shard runs its slowest files first. tests/conftest.py holds four one-line hooks
that call into this module.

Nothing here imports pytest, so the last CI job can run it on a bare interpreter:

    python tests/helpers/shards.py totals <shard_totals.json>...   one line, or exit 1
    python tests/helpers/shards.py ledger <out> <timing_ledger>... the shards' ledgers as one
    python tests/helpers/shards.py weights <timing_ledger>...      rewrite the weights file
"""

from __future__ import annotations

import json
import os
import statistics
import sys
from pathlib import Path

TESTS = "tests"
PATTERNS = ("test_*.py", "*_test.py")  # pytest's own default for a test file
WEIGHTS_FILE = Path(__file__).with_name("shard_weights.json")
TOTALS_SWITCH = "TEST_SHARD_TOTALS"
OUTCOMES = ("passed", "skipped", "failed", "error")

_shares: dict[tuple[str, str], frozenset[str]] = {}


# --- the split: files and weights in, shards out ---


def parse(text: str) -> tuple[int, int]:
    """'2/4' -> (2, 4): the second of four."""
    try:
        index, count = (int(part) for part in text.split("/"))
    except ValueError:
        raise ValueError(f"--shard wants i/n, such as 2/4, not '{text}'") from None
    if not 1 <= index <= count:
        raise ValueError(f"--shard {text}: i runs from 1 to n")
    return index, count


def is_test_file(path: Path) -> bool:
    return any(path.match(pattern) for pattern in PATTERNS)


def all_test_files(root: Path) -> list[str]:
    """Every test file under tests/, as posix paths from the repo root, in order."""
    found = {
        p.relative_to(root).as_posix()
        for pattern in PATTERNS
        for p in (root / TESTS).rglob(pattern)
    }
    return sorted(found)


def recorded_weights() -> dict[str, float]:
    if not WEIGHTS_FILE.is_file():
        return {}
    return json.loads(WEIGHTS_FILE.read_text(encoding="utf-8"))


def weigh(files: list[str], recorded: dict[str, float]) -> dict[str, int]:
    """Tenths of a second per file, whole numbers so every machine adds them the same.
    A file the weights do not name (a new one) gets the middle weight of those they do."""
    known = [recorded[f] for f in files if f in recorded]
    middle = statistics.median(known) if known else 1.0
    return {f: max(1, round(recorded.get(f, middle) * 10)) for f in files}


def split(weights: dict[str, int], count: int) -> list[list[str]]:
    """Heaviest file first, each to the lightest shard so far; ties go by name, then by
    shard number, so the answer depends on nothing but the weights."""
    shards: list[list[str]] = [[] for _ in range(count)]
    loads = [0] * count
    for file in sorted(weights, key=lambda f: (-weights[f], f)):
        lightest = min(range(count), key=lambda k: (loads[k], k))
        shards[lightest].append(file)
        loads[lightest] += weights[file]
    return [sorted(shard) for shard in shards]


def share(root: Path, index: int, count: int) -> frozenset[str]:
    """The test files of shard index of count, for the tree under root."""
    files = all_test_files(root)
    return frozenset(split(weigh(files, recorded_weights()), count)[index - 1])


# --- the hooks tests/conftest.py calls ---


def add_option(parser) -> None:
    parser.addoption(
        "--shard",
        default=None,
        metavar="i/n",
        help="run only the i-th of n shares of the test files",
    )


def ignore(collection_path: Path, config) -> bool | None:
    """True for a test file in another shard: pytest then never imports it."""
    wanted = config.getoption("shard", None)
    if not wanted or not is_test_file(collection_path):
        return None
    root = Path(config.rootpath)
    try:
        name = collection_path.relative_to(root).as_posix()
    except ValueError:
        return None
    if not name.startswith(f"{TESTS}/"):
        return None
    key = (str(root), wanted)
    if key not in _shares:
        _shares[key] = share(root, *parse(wanted))
    return None if name in _shares[key] else True


def order(items: list, config) -> None:
    """A shard starts its slowest files first, so the one long test is running from the
    start and is not what the shard waits on at the end. Every worker sorts the same way;
    a run with no --shard keeps pytest's order."""
    if not config.getoption("shard", None):
        return
    weights = weigh(all_test_files(Path(config.rootpath)), recorded_weights())
    items.sort(key=lambda item: -weights.get(item.nodeid.split("::", 1)[0], 0))


def register(config) -> None:
    """Write this run's totals, if it is a shard and the switch names a file. Both, so a
    pytest run that a test starts inside a shard inherits the switch and still writes
    nothing. The xdist controller writes; a worker does not."""
    named, wanted = os.environ.get(TOTALS_SWITCH), config.getoption("shard", None)
    if named and wanted and not hasattr(config, "workerinput"):
        config.pluginmanager.register(Totals(Path(named).resolve(), wanted), "shard-totals")


class Totals:
    def __init__(self, path: Path, shard: str) -> None:
        self.path, self.shard = path, shard

    def pytest_terminal_summary(self, terminalreporter, exitstatus) -> None:
        counts = {name: len(terminalreporter.stats.get(name, [])) for name in OUTCOMES}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        document = {"shard": self.shard, "exit": int(exitstatus)} | counts
        self.path.write_text(json.dumps(document, indent=1), encoding="utf-8")


# --- the last CI job: every shard reported, nothing red, one line ---


def total_line(documents: list[dict]) -> str:
    """'N passed, M skipped' over every shard, or ValueError naming what is wrong."""
    if not documents:
        raise ValueError("no shard reported its totals")
    seen = sorted(parse(d["shard"]) for d in documents)
    count = seen[0][1]
    if seen != [(i, count) for i in range(1, count + 1)]:
        named = ", ".join(f"{i}/{n}" for i, n in seen)
        raise ValueError(f"want each of {count} shards once, got: {named}")
    red = [d["shard"] for d in documents if d["exit"] or d["failed"] or d["error"]]
    if red:
        raise ValueError(f"not green: shard {', '.join(sorted(red))}")
    passed, skipped = (sum(d[name] for d in documents) for name in ("passed", "skipped"))
    return f"{passed} passed, {skipped} skipped"


def merge_ledgers(documents: list[dict]) -> dict:
    """The shards' timing ledgers as one document of the same format. Shards run side by
    side: the longest wall is the wait, the CPU adds up."""
    processes = {
        f"shard{n}-{worker}": seconds
        for n, d in enumerate(documents, 1)
        for worker, seconds in d["collection"]["processes"].items()
    }
    return {
        "format": 1,
        "run": {
            "wall": max(d["run"]["wall"] for d in documents),
            "cpu": sum(d["run"]["cpu"] for d in documents),
        },
        "collection": {
            "wall": max(d["collection"]["wall"] for d in documents),
            "cpu": sum(d["collection"]["cpu"] for d in documents),
            "processes": processes,
        },
        "tests": sorted((t for d in documents for t in d["tests"]), key=lambda t: t["id"]),
    }


def weights_from(documents: list[dict]) -> dict[str, float]:
    """Wall seconds per test file, all three phases, to one decimal. Wall, not CPU: the
    shards are evened on the time a runner waits, and the two differ."""
    seconds: dict[str, float] = {}
    for document in documents:
        for test in document["tests"]:
            file = test["id"].split("::", 1)[0]
            spent = sum(test[f"{phase}_wall"] or 0.0 for phase in ("setup", "test", "teardown"))
            seconds[file] = seconds.get(file, 0.0) + spent
    return {file: round(spent, 1) for file, spent in sorted(seconds.items())}


def _read(names: list[str]) -> list[dict]:
    found = sorted(name for name in names if Path(name).is_file())
    return [json.loads(Path(name).read_text(encoding="utf-8")) for name in found]


def main(argv: list[str]) -> int:
    command, names = argv[0], argv[1:]
    if command == "totals":
        try:
            print(total_line(_read(names)))
        except ValueError as problem:
            print(f"::error::{problem}")
            return 1
    elif command == "ledger":
        documents = _read(names[1:])
        if documents:
            out = Path(names[0])
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(json.dumps(merge_ledgers(documents), indent=1), encoding="utf-8")
    elif command == "weights":
        WEIGHTS_FILE.write_text(
            json.dumps(weights_from(_read(names)), indent=0) + "\n", encoding="utf-8"
        )
    else:
        print(f"unknown command '{command}'")
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
