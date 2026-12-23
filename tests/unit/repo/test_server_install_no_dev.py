"""TICKET-1407: the server installs neither the research group nor the dev group.

Gate 1: every server install line, in deploy/refresh-staging.sh and in every block of
docs/runbooks/deploy.md, runs `uv sync --frozen --no-dev --no-group research`; this file fails if
any server `uv sync` line lacks `--no-dev`. `uv sync` installs the dev group by default
(`[tool.uv] default-groups = ["dev"]`), so without `--no-dev` pytest, pytest-cov, coverage,
pytest-xdist and ruff reach staging and production. A bare `uv run` syncs the same default
groups first, so a server `uv run` line must say `--no-sync`.
Gate 2: nothing the server runs (services/production, services/shared, migrations, the Python
under deploy/, the shell blocks of deploy.md) imports or runs a package that is only in the dev
group.

The line counts and the import names are typed from the ticket and a grep of origin/main
(five install lines in deploy.md, one in refresh-staging.sh), not read back from the files.
"""

from __future__ import annotations

import ast
import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
RUNBOOK = ROOT / "docs/runbooks/deploy.md"
DEPLOY = ROOT / "deploy"

# The flags the gate names, in the gate's order.
SERVER_INSTALL = "uv sync --frozen --no-dev --no-group research"
# grep of origin/main on 23 Dec 2026: section 3, Path A, Path B, rollback A, rollback B.
RUNBOOK_INSTALL_LINES = 5
REFRESH_INSTALL_LINES = 1

# Each dev-group distribution and the top-level names it is imported or run by.
DEV_IMPORT_NAMES = {
    "pytest": ("pytest", "_pytest"),
    "pytest-cov": ("pytest_cov",),
    "pytest-xdist": ("xdist",),
    "ruff": ("ruff",),
    "mypy": ("mypy",),
    "hypothesis": ("hypothesis",),
    "httpx": ("httpx",),
    "httpx2": ("httpx2",),
}
COVERAGE = ("coverage",)  # pytest-cov's own dependency, so also only on a dev install
DEV_ONLY_ROOTS = {n for names in DEV_IMPORT_NAMES.values() for n in names} | set(COVERAGE)
DEV_COMMANDS = re.compile(r"\b(pytest|ruff|coverage|mypy|py\.test)\b")


def runbook_command_lines() -> list[str]:
    """The lines a person pastes: deploy.md's blocks are indented four spaces (no fences)."""
    return [
        line for line in RUNBOOK.read_text(encoding="utf-8").splitlines() if line.startswith("    ")
    ]


def script_command_lines(path: Path) -> list[str]:
    return [
        line
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]


def server_lines() -> dict[str, list[str]]:
    """Every command line the server runs, by file."""
    out = {"docs/runbooks/deploy.md": runbook_command_lines()}
    for path in sorted(DEPLOY.glob("*.sh")):
        out[str(path.relative_to(ROOT))] = script_command_lines(path)
    return out


def uv_lines(lines: list[str], verb: str) -> list[str]:
    return [line for line in lines if re.search(rf"\buv {verb}\b", line)]


def install_faults(line: str) -> list[str]:
    return [flag for flag in ("--frozen", "--no-dev", "--no-group research") if flag not in line]


# ---------- gate 1: every server install leaves dev out ----------


def test_every_server_uv_sync_line_leaves_the_dev_group_out():
    found = {f: uv_lines(lines, "sync") for f, lines in server_lines().items()}
    faults = {
        f"{f}: {line.strip()}": install_faults(line)
        for f, lines in found.items()
        for line in lines
        if install_faults(line)
    }
    assert faults == {}


def test_the_install_lines_are_the_gate_line_and_none_was_missed():
    lines = server_lines()
    runbook = uv_lines(lines["docs/runbooks/deploy.md"], "sync")
    refresh = uv_lines(lines["deploy/refresh-staging.sh"], "sync")
    assert len(runbook) == RUNBOOK_INSTALL_LINES, runbook
    assert len(refresh) == REFRESH_INSTALL_LINES, refresh
    for line in runbook + refresh:
        assert SERVER_INSTALL in line, line.strip()


def test_no_server_uv_run_line_syncs_the_default_groups_back():
    faults = [
        f"{f}: {line.strip()}"
        for f, lines in server_lines().items()
        for line in uv_lines(lines, "run")
        if "--no-sync" not in line
    ]
    assert faults == []


def test_the_scan_catches_an_install_line_without_no_dev():
    """The checks above are only as good as the line finder."""
    for probe in (
        "    UV_PYTHON_INSTALL_DIR=/opt/uv/python uv sync --frozen --no-group research",
        '      uv sync --frozen --no-group research || stop "uv sync failed"',
        "(cd /srv && uv sync)",
    ):
        assert uv_lines([probe], "sync") == [probe]
        assert "--no-dev" in install_faults(probe), probe
    assert uv_lines(["    uv run python -c 'print(1)'"], "run")


def test_the_runbook_says_the_first_no_dev_install_removes_the_dev_packages():
    text = " ".join(RUNBOOK.read_text(encoding="utf-8").split())
    assert "first install with `--no-dev` removes the dev packages" in text


# ---------- gate 2: nothing the server runs needs a dev package ----------


def imported_roots(path: Path) -> set[str]:
    """Top-level modules a file imports, by statement or by a string handed to an importer."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    roots: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            roots |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            roots.add(node.module.split(".")[0])
        elif isinstance(node, ast.Call) and node.args and isinstance(node.args[0], ast.Constant):
            func = node.func
            called = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")
            if called in ("import_module", "__import__") and isinstance(node.args[0].value, str):
                roots.add(node.args[0].value.split(".")[0])
    return roots


def server_python() -> list[Path]:
    files = [
        p for side in ("production", "shared") for p in (ROOT / "services" / side).rglob("*.py")
    ]
    files += sorted((ROOT / "migrations").rglob("*.py")) + sorted(DEPLOY.glob("*.py"))
    return files


def test_the_import_map_names_every_dev_group_package():
    """A package added to dev must be added here, or the scan below cannot see it."""
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    dev = {
        re.split(r"[<>=!~\[ ;]", r, maxsplit=1)[0].lower()
        for r in pyproject["dependency-groups"]["dev"]
    }
    assert dev == set(DEV_IMPORT_NAMES)


def test_no_dev_package_is_also_pulled_in_by_a_server_package():
    """Else --no-dev would not remove it, and the server would quietly keep it."""
    lock = tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf-8"))
    by_name = {p["name"]: p for p in lock["package"]}
    reach, todo = set(), [d["name"] for d in by_name["tradeintel"].get("dependencies", [])]
    while todo:
        name = todo.pop()
        if name not in reach:
            reach.add(name)
            todo += [d["name"] for d in by_name.get(name, {}).get("dependencies", [])]
    assert reach & (set(DEV_IMPORT_NAMES) | set(COVERAGE)) == set()


def test_no_server_code_imports_a_dev_only_package():
    files = server_python()
    assert len(files) > 30, "the glob matched almost nothing"
    found = {str(p.relative_to(ROOT)): sorted(imported_roots(p) & DEV_ONLY_ROOTS) for p in files}
    assert {k: v for k, v in found.items() if v} == {}


def test_no_server_block_runs_a_dev_tool():
    runs = [
        f"{f}: {line.strip()}"
        for f, lines in server_lines().items()
        for line in lines
        if DEV_COMMANDS.search(line)
    ]
    assert runs == []


def test_the_import_scan_sees_each_way_of_importing(tmp_path):
    for source in (
        "import pytest\n",
        "from _pytest.monkeypatch import MonkeyPatch\n",
        "import importlib\nimportlib.import_module('httpx')\n",
        "__import__('coverage')\n",
    ):
        probe = tmp_path / "probe.py"
        probe.write_text(source, encoding="utf-8")
        assert imported_roots(probe) & DEV_ONLY_ROOTS, source
