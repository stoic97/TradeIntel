"""TICKET-943, PR A: the research stack is bounded, declared and opt-in; the test client has httpx2.

Each expectation comes from the ticket or a ruling on it, not from reading pyproject.toml back:
- the ticket's "What to do" 3: declare scipy in the research group; bound the research deps "at the
  majors in uv.lock"; default-groups = ["dev"]; the README documents `uv sync --group research`;
  CI installs the research group for the research tests;
- comment 17698 and Rikk's answer 18062: httpx2 goes in the dev group (httpx stays);
- gate 3: `uv lock --check` passes and no resolved version changes (checked by the PR, not here).
The upper bound is worked out from the version uv.lock holds (its major plus one), so the
expectation comes from the lock, not from the line under test.
"""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

import yaml
from packaging.requirements import Requirement
from packaging.version import Version

ROOT = Path(__file__).resolve().parents[3]

BOUNDED_RESEARCH = ("numpyro", "pymc", "nutpie", "arviz", "scipy")  # the ticket's four, plus scipy
SCIPY_IMPORTERS = (  # the ticket's evidence list; scripts/real_shape_check.py is the one outside research
    "services/research/engine/evidence.py",
    "services/research/evaluation/sbc.py",
    "services/research/evaluation/null_rate.py",
    "scripts/real_shape_check.py",
)
RESEARCH_JOBS = ("tests", "research-fits")  # the jobs that run tests needing scipy and pymc


def pyproject() -> dict:
    return tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))


def locked() -> dict[str, Version]:
    lock = tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf-8"))
    return {p["name"]: Version(p["version"]) for p in lock["package"] if "version" in p}


def group(name: str) -> dict[str, Requirement]:
    return {
        Requirement(r).name.lower(): Requirement(r) for r in pyproject()["dependency-groups"][name]
    }


def test_scipy_is_declared_in_the_research_group():
    for path in SCIPY_IMPORTERS:
        assert re.search(
            r"^\s*(from|import) scipy", (ROOT / path).read_text(encoding="utf-8"), re.MULTILINE
        ), f"{path} no longer imports scipy: revisit the evidence list"
    assert "scipy" in group("research")


def test_each_research_dep_is_bounded_below_the_next_major_of_its_locked_version():
    research, versions = group("research"), locked()
    for name in BOUNDED_RESEARCH:
        spec, held = research[name].specifier, versions[name]
        assert held in spec, f"{name}: the locked {held} falls outside {spec}"
        uppers = [s for s in spec if s.operator == "<"]
        assert len(uppers) == 1, f"{name}: no single upper bound in {spec} (ADR-004)"
        assert Version(uppers[0].version) == Version(f"{held.major + 1}"), (
            f"{name}: upper bound {uppers[0].version} is not the next major after {held}"
        )


def test_the_default_install_is_the_dev_group_only():
    assert pyproject()["tool"]["uv"]["default-groups"] == ["dev"]


def test_httpx2_joins_httpx_in_the_dev_group_bounded_above():
    dev = group("dev")
    assert "httpx" in dev, "httpx stays; its removal is a separate follow-up"
    assert "httpx2" in dev
    assert any(s.operator == "<" for s in dev["httpx2"].specifier), "httpx2 has no upper bound"
    assert "httpx2" in locked()


def test_the_readme_says_how_to_install_the_research_group():
    assert "uv sync --group research" in (ROOT / "README.md").read_text(encoding="utf-8")


def test_ci_installs_the_research_group_where_the_research_tests_run():
    jobs = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8"))["jobs"]
    for job in RESEARCH_JOBS:
        installs = [s["run"] for s in jobs[job]["steps"] if "uv sync" in s.get("run", "")]
        assert installs, f"{job}: no uv sync step"
        assert all("--group research" in run for run in installs), f"{job}: {installs}"


# ---------- what must never appear ----------


def test_the_server_list_gains_no_research_or_test_package():
    server = {Requirement(r).name.lower() for r in pyproject()["project"]["dependencies"]}
    assert server & {*BOUNDED_RESEARCH, "httpx", "httpx2"} == set()


def test_no_server_code_imports_scipy():
    for side in ("production", "shared"):
        for path in (ROOT / "services" / side).rglob("*.py"):
            text = path.read_text(encoding="utf-8")
            assert not re.search(r"^\s*(from|import) scipy", text, re.MULTILINE), path
