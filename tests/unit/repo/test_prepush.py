"""The pre-push check refuses each of the five things and passes a clean branch (TICKET-1221).

``scripts/prepush.py`` is run in a throwaway git repository whose ``origin`` is a local bare
repository, so the fetch it does is real and no network is used. Each refusal is built on its
own and asserted to be the only complaint, so a check that began to refuse everything would
fail here.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "prepush.py"
TEAM = "dev@example.test"
STRANGER = "stranger@example.test"

LEGACY = b"one\r\ntwo\r\n"


class Sandbox:
    """A repo with ``origin/main`` behind it and a branch ``work`` checked out."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.repo = root / "repo"
        self.remote = root / "origin.git"
        self.authors = root / "authors.txt"
        self.authors.write_text(f"# test list\n{TEAM}\n", encoding="utf-8")
        env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_WORK_TREE")}
        env.update(
            GIT_CONFIG_NOSYSTEM="1",
            GIT_CONFIG_GLOBAL=os.devnull,
            PYTHONUTF8="1",
        )
        self.env = env
        self.repo.mkdir()
        subprocess.run(
            ["git", "init", "--bare", "-b", "main", str(self.remote)], check=True, env=env
        )
        self.git("init", "-b", "main")
        self.git("remote", "add", "origin", str(self.remote))
        self.write("services/production/mod.py", b"A = 1\n")
        self.write("README.md", b"hello\n")
        self.write("legacy.txt", LEGACY)
        self.commit("base")
        self.git("push", "origin", "main")
        self.git("switch", "-c", "work")

    def git(self, *args: str, cwd: Path | None = None, email: str = TEAM):
        env = dict(
            self.env,
            GIT_AUTHOR_NAME="t",
            GIT_AUTHOR_EMAIL=email,
            GIT_COMMITTER_NAME="t",
            GIT_COMMITTER_EMAIL=email,
        )
        return subprocess.run(
            ["git", "-c", "core.autocrlf=false", *args],
            cwd=cwd or self.repo,
            env=env,
            check=True,
            capture_output=True,
            text=True,
        )

    def write(self, rel: str, data: bytes) -> None:
        path = self.repo / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    def commit(self, message: str, email: str = TEAM) -> None:
        self.git("add", "-A", email=email)
        self.git("commit", "-m", message, email=email)

    def advance_origin(self) -> None:
        """Another developer lands a commit on origin/main that this branch does not have."""
        other = self.root / "other"
        self.git("clone", str(self.remote), str(other), cwd=self.root)
        (other / "new.md").write_text("later\n", encoding="utf-8")
        self.git("add", "new.md", cwd=other)
        self.git("commit", "-m", "later", cwd=other)
        self.git("push", "origin", "main", cwd=other)

    def run(self, *extra: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, str(SCRIPT), "--authors", str(self.authors), *extra],
            cwd=self.repo,
            env=self.env,
            capture_output=True,
            text=True,
        )

    def status(self) -> str:
        return self.git("status", "--porcelain", "--ignored").stdout


@pytest.fixture
def box(tmp_path: Path) -> Sandbox:
    return Sandbox(tmp_path)


def complaints(result: subprocess.CompletedProcess) -> list[str]:
    return [line for line in result.stdout.splitlines() if line.startswith("prepush: ")]


def test_a_clean_branch_passes(box):
    box.write("services/production/mod.py", b"A = 1\nB = 2026\n")
    box.write("docs.md", b"notes\n")
    box.commit("clean work")
    result = box.run()
    assert result.returncode == 0, result.stdout + result.stderr
    assert complaints(result) == ["prepush: OK"]


def test_an_author_outside_the_list_is_refused(box):
    box.write("docs.md", b"notes\n")
    box.commit("by someone else", email=STRANGER)
    result = box.run()
    assert result.returncode == 1, result.stdout + result.stderr
    found = complaints(result)
    assert len(found) == 1, found
    assert "author email" in found[0]
    assert STRANGER in found[0]


def test_a_github_noreply_address_on_the_list_passes(box):
    noreply = "1234+dev@users.noreply.github.com"
    box.authors.write_text(f"{TEAM}\n{noreply}\n", encoding="utf-8")
    box.write("docs.md", b"notes\n")
    box.commit("merged on github", email=noreply.upper())
    result = box.run()
    assert result.returncode == 0, result.stdout + result.stderr


def test_origin_main_not_in_head_is_refused_after_a_fresh_fetch(box):
    box.write("docs.md", b"notes\n")
    box.commit("work")
    box.advance_origin()
    result = box.run()
    assert result.returncode == 1, result.stdout + result.stderr
    found = complaints(result)
    assert len(found) == 1, found
    assert "origin/main is not an ancestor of HEAD" in found[0]
    assert "merge" in found[0]


def test_merging_origin_main_clears_the_ancestor_refusal(box):
    box.write("docs.md", b"notes\n")
    box.commit("work")
    box.advance_origin()
    box.git("fetch", "origin")
    box.git("merge", "--no-edit", "origin/main")
    result = box.run()
    assert result.returncode == 0, result.stdout + result.stderr


def test_a_file_ruff_would_reformat_is_refused(box):
    box.write("tool.py", b"x=1\n")
    box.commit("unformatted")
    result = box.run()
    assert result.returncode == 1, result.stdout + result.stderr
    found = complaints(result)
    assert len(found) == 1, found
    assert "ruff format --check ." in found[0]
    assert "ruff format ." in found[0]


def test_a_file_ruff_check_rejects_is_refused(box):
    box.write("tool.py", b"import os\n")
    box.commit("unused import")
    result = box.run()
    assert result.returncode == 1, result.stdout + result.stderr
    found = complaints(result)
    assert len(found) == 1, found
    assert "ruff check ." in found[0]


def test_an_added_file_with_crlf_is_refused(box):
    box.write("notes.txt", b"one\r\ntwo\r\n")
    box.commit("crlf file")
    result = box.run()
    assert result.returncode == 1, result.stdout + result.stderr
    found = complaints(result)
    assert len(found) == 1, found
    assert "CRLF" in found[0]
    assert "notes.txt" in found[0]


def test_a_file_that_is_crlf_on_main_is_left_alone(box):
    box.write("legacy.txt", b"one\r\ntwo\r\nthree\r\n")
    box.commit("edit the legacy file, keeping its endings")
    result = box.run()
    assert result.returncode == 0, result.stdout + result.stderr


def test_an_added_four_digit_number_under_services_is_refused(box):
    box.write("services/production/mod.py", b"A = 1\nB = 4242\n")
    box.commit("a constant")
    result = box.run()
    assert result.returncode == 1, result.stdout + result.stderr
    found = complaints(result)
    assert len(found) == 1, found
    assert "4+ digit number" in found[0]
    assert "services/production/mod.py:2" in found[0]


def test_an_added_ticket_key_under_services_is_refused(box):
    box.write("services/production/mod.py", b'A = 1\nB = "TICKET-7"\n')
    box.commit("a ticket key in code")
    result = box.run()
    assert result.returncode == 1, result.stdout + result.stderr
    found = complaints(result)
    assert len(found) == 1, found
    assert "TICKET- key" in found[0]
    assert "services/production/mod.py:2" in found[0]


def test_a_ticket_key_in_a_code_comment_is_refused_too(box):
    """The figures test lets a ticket key's digits pass in a comment; the key itself is not allowed."""
    box.write("services/production/mod.py", b"A = 1\nB = 2  # TICKET-7\n")
    box.commit("a ticket key in a comment")
    result = box.run()
    assert result.returncode == 1, result.stdout + result.stderr
    assert "TICKET- key" in "\n".join(complaints(result))


def test_numbers_the_figures_test_allows_pass(box):
    box.write("services/production/mod.py", b"A = 1\nB = 1024\n")
    box.commit("a documented constant")
    result = box.run()
    assert result.returncode == 0, result.stdout + result.stderr


def test_numbers_in_a_profile_source_text_pass(box):
    box.write(
        "services/production/ctr/profiles/X.yaml",
        b"entries:\n"
        b"  - units: '25'\n"
        b"    from: '2024-04-26'\n"
        b"    source: >-\n"
        b"      NSE/FAOP/47854, 31 Mar 2021 (TICKET-5 is not cited here, 61415 is)\n"
        b"      and a second line, circular 61415\n"
        b"    listed_source: 'NSE/FAOP/47854'\n",
    )
    box.commit("a profile entry")
    result = box.run()
    assert result.returncode == 0, result.stdout + result.stderr + box.status()


def test_a_number_beside_a_profile_source_text_is_refused(box):
    box.write(
        "services/production/ctr/profiles/X.yaml",
        b"entries:\n"
        b"  - units: '25'\n"
        b"    lot_limit: 31337\n"
        b"    source: >-\n"
        b"      NSE/FAOP/47854\n",
    )
    box.commit("a profile entry")
    result = box.run()
    assert result.returncode == 1, result.stdout + result.stderr
    found = complaints(result)
    assert len(found) == 1, found
    assert "X.yaml:3" in found[0]


def test_a_number_outside_services_is_not_this_checks_business(box):
    box.write("docs.md", b"the 2025 note, TICKET-9, 31337\n")
    box.commit("prose")
    result = box.run()
    assert result.returncode == 0, result.stdout + result.stderr


def test_a_number_already_on_main_is_not_blamed_on_the_branch(box):
    box.write("services/production/mod.py", b"A = 1\nB = 4242\n")
    box.commit("a constant that is already on main")
    box.git("push", "origin", "work:main")
    box.write("docs.md", b"notes\n")
    box.commit("later work")
    result = box.run()
    assert result.returncode == 0, result.stdout + result.stderr


def test_it_only_checks_and_changes_nothing(box):
    box.write("tool.py", b"x=1\nimport os\n")
    box.write("notes.txt", b"one\r\n")
    box.commit("several problems", email=STRANGER)
    before = box.status()
    result = box.run()
    assert result.returncode == 1
    assert len(complaints(result)) >= 4, result.stdout
    assert box.status() == before
    assert not (box.repo / ".ruff_cache").exists()
    assert (box.repo / "tool.py").read_bytes() == b"x=1\nimport os\n"


def test_every_failure_is_one_line_naming_the_fix(box):
    box.write("tool.py", b"x=1\n")
    box.commit("unformatted", email=STRANGER)
    result = box.run()
    found = complaints(result)
    assert len(found) == 2, found
    assert result.stdout.strip().splitlines() == found
