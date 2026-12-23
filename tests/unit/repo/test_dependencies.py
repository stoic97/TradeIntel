"""TICKET-1066: the server installs only what production imports, and each package says why.

The founder's ruling on the ticket (25 Nov 2026): duckdb and pyarrow are removed from
[project].dependencies; pandas moves to the research group, because only
services/research/evaluation/synthetic/crude.py imports it; ADR-004 and ADR-005 each gain one
Amendments entry saying DuckDB and pyarrow come back, in the research group, when the charged
research runs are built. Gate 3: every package left in [project].dependencies carries its
one-line reason and an upper bound (ADR-004: never ">=" without one). Gate 4: fyers-apiv3 is a
declared dependency, so no instruction installs it on the side with `--with fyers-apiv3`.

Each expectation is the ruling's or the gate's words, not read back from pyproject.toml.
"""

from __future__ import annotations

import ast
import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
PYPROJECT = ROOT / "pyproject.toml"

REMOVED = ("duckdb", "pyarrow")  # the ruling: out of the server's list, not moved
MOVED_TO_RESEARCH = ("pandas",)  # the ruling: crude.py imports it
NOT_ON_SERVER = REMOVED + MOVED_TO_RESEARCH
WITH_FYERS = (
    "README.md",
    "scripts/extend_crude_series.py",
    "scripts/build_exchange_closures.py",
    "docs/runbooks/crude-series.md",
)


def name(requirement: str) -> str:
    return re.split(r"[<>=!~\[ ;]", requirement, maxsplit=1)[0].strip().lower()


def project() -> dict:
    return tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))


def dependency_lines() -> list[str]:
    """The raw lines of [project].dependencies that name a package."""
    text = PYPROJECT.read_text(encoding="utf-8")
    block = text.split("\ndependencies = [", 1)[1].split("\n]", 1)[0]
    return [line for line in block.splitlines() if line.strip().startswith('"')]


def test_the_server_list_holds_none_of_the_removed_or_moved_packages():
    declared = {name(r) for r in project()["project"]["dependencies"]}
    assert declared & set(NOT_ON_SERVER) == set()


def test_pandas_is_in_the_research_group_and_duckdb_pyarrow_in_no_group():
    groups = project()["dependency-groups"]
    research = {name(r) for r in groups["research"]}
    assert set(MOVED_TO_RESEARCH) <= research
    for group, reqs in groups.items():
        assert {name(r) for r in reqs} & set(REMOVED) == set(), group


def test_the_research_group_is_still_left_off_the_server():
    """The move only keeps pandas off the server while the server installs --no-group research."""
    assert "uv sync --frozen --no-dev --no-group research" in (
        ROOT / "deploy/refresh-staging.sh"
    ).read_text(encoding="utf-8")


def test_the_lock_matches_the_ruling():
    lock = tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf-8"))
    by_name = {p["name"]: p for p in lock["package"]}
    me = by_name["tradeintel"]
    assert {d["name"] for d in me.get("dependencies", [])} & set(NOT_ON_SERVER) == set()
    assert set(MOVED_TO_RESEARCH) <= {d["name"] for d in me["dev-dependencies"]["research"]}
    assert "duckdb" not in by_name, "nothing needs duckdb now, so the lock holds no copy of it"


def test_every_server_package_says_why_and_is_bounded_above():
    lines = dependency_lines()
    assert len(lines) == len(project()["project"]["dependencies"])
    for line in lines:
        requirement, _, reason = line.partition("#")
        assert len(reason.strip()) > 10, f"no one-line reason: {line.strip()}"
        assert "<" in requirement, f"no upper bound (ADR-004): {line.strip()}"


def test_fyers_apiv3_is_installed_by_the_lock_not_on_the_side():
    declared = {name(r) for r in project()["project"]["dependencies"]}
    assert "fyers-apiv3" in declared  # services/production/market/fyers.py imports it
    for path in WITH_FYERS:
        assert "--with fyers-apiv3" not in (ROOT / path).read_text(encoding="utf-8"), path


def test_the_two_adrs_record_the_ruling_by_amendment():
    for adr in ("ADR-004-stage0-tech-stack.md", "ADR-005-storage-and-reproducible-runs.md"):
        text = (ROOT / "docs/adr" / adr).read_text(encoding="utf-8")
        assert "## Amendments" in text, adr
        entry = text.split("## Amendments", 1)[1]
        for word in ("DuckDB", "pyarrow", "research group", "charged"):
            assert word in entry, f"{adr}: the amendment does not say {word!r}"


def test_the_tech_stack_says_what_is_installed_where():
    text = (ROOT / "docs/architecture/tech-stack.md").read_text(encoding="utf-8")
    assert "--no-group research" in text
    assert "not installed" in text  # DuckDB and pyarrow, until the charged runs are built


# ---------- what must never appear: a server import of a package the server lacks ----------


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


def test_no_server_code_imports_a_package_the_server_no_longer_installs():
    files = [
        p for side in ("production", "shared") for p in (ROOT / "services" / side).rglob("*.py")
    ]
    assert len(files) > 30, "the glob matched almost nothing"
    found = {
        str(p.relative_to(ROOT)): sorted(imported_roots(p) & set(NOT_ON_SERVER)) for p in files
    }
    assert {k: v for k, v in found.items() if v} == {}


def test_the_time_zone_data_production_reads_is_declared_not_borrowed():
    """Gate 2's fresh-checkout check: with pandas moved, tzdata no longer arrived on the server,
    and on Windows ZoneInfo("Asia/Kolkata") failed at import (ZoneInfoNotFoundError)."""
    uses_zoneinfo = [
        p
        for side in ("production", "shared")
        for p in (ROOT / "services" / side).rglob("*.py")
        if "zoneinfo" in imported_roots(p)
    ]
    assert uses_zoneinfo, "nothing reads ZoneInfo; then this pin can go"
    assert "tzdata" in {name(r) for r in project()["project"]["dependencies"]}
    lock = tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf-8"))
    me = next(p for p in lock["package"] if p["name"] == "tradeintel")
    assert "tzdata" in {d["name"] for d in me["dependencies"]}


def test_the_scan_sees_each_way_of_importing():
    """The negative test above is only as good as its scanner."""
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        for source in (
            "import pandas as pd\n",
            "from pyarrow import parquet\n",
            "import importlib\nimportlib.import_module('duckdb')\n",
            "__import__('pandas.io')\n",
        ):
            probe = Path(tmp) / "probe.py"
            probe.write_text(source, encoding="utf-8")
            assert imported_roots(probe) & set(NOT_ON_SERVER), source
