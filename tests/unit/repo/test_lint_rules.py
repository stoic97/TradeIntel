"""TICKET-943, PR C: the agreed ruff rule set is on, CI runs it and the format check, and the
exemptions stay the few the ruling allows.

Each expectation is the ticket's or the ruling's words, not read back from pyproject.toml:
- the ticket's "What to do" 1: select = ["E","F","I","B","UP","DTZ","BLE","RUF100"], and
  `ruff format --check` in CI;
- the ruling (20 Nov, D1 = c): E501 stays on; tests/** and scripts/** ignore it per file; anywhere
  else a line is split by hand, and `# noqa: E501` with a reason only where a line can't be split,
  no more than about three of them; line-length = 100, declared once;
- scripts/** also ignore E402 (rikk, 16 Dec): run as scripts, they import after a sys.path
  insert, so no file-level noqa is needed;
- UP042 is ignored with its reason: (str, Enum) -> StrEnum changes what str() returns.
These tests read config and workflow text; the lint job itself proves the tree is clean.
"""

from __future__ import annotations

import re
import subprocess
import tomllib
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
PYPROJECT = (ROOT / "pyproject.toml").read_text(encoding="utf-8")

AGREED = ["E", "F", "I", "B", "UP", "DTZ", "BLE", "RUF100"]
PER_FILE = {"tests/**": ["E501"], "scripts/**": ["E501", "E402"]}
MOST_E501_NOQA = 3  # the ruling's "about three"; past that, the ruling reopens


def lint() -> dict:
    return tomllib.loads(PYPROJECT)["tool"]["ruff"].get("lint", {})


def tracked_python() -> list[Path]:
    out = subprocess.run(
        ["git", "ls-files", "*.py"], cwd=ROOT, capture_output=True, text=True, check=True
    ).stdout.split()
    assert len(out) > 300, "git ls-files matched almost nothing"
    return [ROOT / p for p in out]


def test_the_agreed_rule_set_is_selected():
    assert lint().get("select") == AGREED


def test_up042_is_the_only_rule_ignored_and_says_why():
    assert lint().get("ignore") == ["UP042"]
    block = PYPROJECT.split("ignore = [", 1)[1].split("]", 1)[0]
    assert "StrEnum" in block and "str()" in block, "the UP042 ignore carries no reason"


def test_e501_is_ignored_only_for_tests_and_scripts_each_with_a_reason():
    assert lint().get("per-file-ignores") == PER_FILE
    for glob in PER_FILE:
        line_before = PYPROJECT.split(f'"{glob}" =', 1)[0].rstrip().splitlines()[-1]
        assert line_before.lstrip().startswith("#") and len(line_before) > 30, glob


def test_line_length_is_declared_once_at_100():
    assert len(re.findall(r"^line-length\s*=", PYPROJECT, re.MULTILINE)) == 1
    assert tomllib.loads(PYPROJECT)["tool"]["ruff"]["line-length"] == 100


def test_ci_lint_job_runs_the_rule_set_and_the_format_check():
    jobs = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8"))["jobs"]
    runs = [s.get("run", "") for s in jobs["lint"]["steps"]]
    assert "uv run ruff check ." in runs
    assert "uv run ruff format --check ." in runs


# ---------- what must never appear ----------


def test_e501_noqa_stays_within_the_ruling_and_each_says_why():
    found = []
    for path in tracked_python():
        rel = path.relative_to(ROOT).as_posix()
        if rel.startswith(("tests/", "scripts/")):
            continue
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            m = re.search(r"#\s*noqa:\s*E501\b(.*)$", line)
            if m:
                found.append(f"{rel}:{n}")
                own_reason = len(m.group(1).strip(" -")) > 10
                prev = path.read_text(encoding="utf-8").splitlines()[n - 2].strip()
                assert own_reason or prev.startswith("#"), f"{rel}:{n}: noqa: E501 with no reason"
    assert len(found) <= MOST_E501_NOQA, found


def test_no_noqa_silences_every_rule_at_once():
    """A bare noqa, or a file-level one with no code, would switch the whole rule set off."""
    for path in tracked_python():
        rel = path.relative_to(ROOT).as_posix()
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            assert not re.search(r"#\s*noqa\s*$", line), f"{rel}:{n}: a noqa with no code"
            if re.match(r"\s*#\s*ruff:\s*noqa", line):
                assert re.match(r"\s*#\s*ruff:\s*noqa:\s*[A-Z]+\d+", line), f"{rel}:{n}: no code"
