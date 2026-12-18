# Who runs it: the developer, by hand, on the branch, before every `git push`.
# When: before every push, and again after each merge of main.
# Writes: nothing. It fetches `origin` (refs only) and reads git and ruff; it fixes nothing.
"""The quick check before `git push` (TICKET-1221).

    uv run python scripts/prepush.py [--base origin/main] [--authors FILE]

Works the same from Windows PowerShell and from WSL. Honours GIT_DIR / GIT_WORK_TREE. No tests
are run: only git and ruff, so it takes seconds.

It prints one line per failure, each saying what to fix, and exits 1; or prints
"prepush: OK" and exits 0. The five checks:

1. every commit on the branch that is not on origin/main has an author email on the team list
   (``scripts/prepush_authors.txt``, emails only);
2. origin/main (after a fresh fetch) is an ancestor of HEAD;
3. ``ruff format --check .`` and ``ruff check .`` pass;
4. a file the branch adds has no CRLF line endings (a file that is CRLF on main is left alone);
5. the branch's diff under services/ adds no 4+ digit number and no TICKET- key, except inside a
   profile YAML ``source:`` / ``listed_source:`` text.

The number rule is the one in tests/unit/repo/test_no_trader_figures.py, read from that file.
"""

from __future__ import annotations

import argparse
import ast
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFAULT_AUTHORS = HERE / "prepush_authors.txt"
FIGURES_TEST = HERE.parent / "tests" / "unit" / "repo" / "test_no_trader_figures.py"

SERVICES = "services"
NUMBER_SUFFIXES = {".py", ".html", ".yaml", ".yml"}
YAML_SUFFIXES = {".yaml", ".yml"}
SOURCE_KEY = re.compile(r"^(\s*(?:-\s+)?)(?:listed_)?source:")
ISO_DATE = re.compile(r"\b\d{4}-\d{2}(?:-\d{2})?\b")
TICKET_KEY = re.compile(r"\bTICKET-\d+")
HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@")
SHOWN = 20
"""Lines shown per check before "and N more"."""


def git(*args: str, check: bool = True) -> subprocess.CompletedProcess:
    out = subprocess.run(["git", *args], capture_output=True, check=False)
    if check and out.returncode:
        text = out.stderr.decode("utf-8", "replace").strip()
        raise SystemExit(f"prepush: git {' '.join(args)} failed: {text}")
    return out


def text(out: subprocess.CompletedProcess) -> str:
    return out.stdout.decode("utf-8", "replace")


def load_figures_rule() -> dict:
    """ALLOWED, NUMBER, THRESHOLD, SKIP_PARTS and without_ticket_keys, from the figures test.

    Only those assignments and that function are executed (no pytest import), so a number
    added to ALLOWED there is allowed here with no second list."""
    tree = ast.parse(FIGURES_TEST.read_text(encoding="utf-8"))
    wanted = {"ALLOWED", "NUMBER", "THRESHOLD", "SKIP_PARTS", "TICKET_KEY", "without_ticket_keys"}
    keep: list[ast.stmt] = []
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name in wanted:
            keep.append(node)
        elif isinstance(node, ast.AnnAssign) and getattr(node.target, "id", "") in wanted:
            keep.append(node)
        elif isinstance(node, ast.Assign) and any(
            getattr(t, "id", "") in wanted for t in node.targets
        ):
            keep.append(node)
    space: dict = {"re": re}
    module = ast.Module(body=keep, type_ignores=[])
    exec(compile(ast.fix_missing_locations(module), str(FIGURES_TEST), "exec"), space)
    return space


def load_authors(path: Path) -> set[str]:
    emails = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            emails.add(line.lower())
    return emails


def capped(lines: list[str]) -> list[str]:
    if len(lines) <= SHOWN:
        return lines
    return lines[:SHOWN] + [f"... and {len(lines) - SHOWN} more of the same"]


def check_authors(base: str, team: set[str], authors_file: Path) -> list[str]:
    out = text(git("log", f"{base}..HEAD", "--format=%h %ae"))
    bad = []
    for line in out.splitlines():
        sha, _, email = line.partition(" ")
        if email.strip().lower() not in team:
            bad.append(
                f"commit {sha} has author email {email.strip()}, which is not on the team list: "
                f"re-author it with your own address, or add the address to "
                f"{authors_file.name}"
            )
    return bad


def check_ancestor(base: str) -> list[str]:
    if git("merge-base", "--is-ancestor", base, "HEAD", check=False).returncode == 0:
        return []
    return [
        f"{base} is not an ancestor of HEAD: run `git merge {base}` (never rebase), "
        "then re-run the tests the merge touched"
    ]


def ruff(*args: str, root: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-m", "ruff", *args, "--no-cache", "."],
        cwd=root,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )


def check_ruff(root: Path) -> list[str]:
    bad = []
    fmt = ruff("format", "--check", root=root)
    if fmt.returncode:
        what = fmt.stderr.strip().splitlines()[-1:] or fmt.stdout.strip().splitlines()[-1:]
        extra = f" ({what[0]})" if what else ""
        bad.append(f"ruff format --check . fails{extra}: run `uv run ruff format .` and commit")
    chk = ruff("check", root=root)
    if chk.returncode:
        tail = (chk.stdout.strip().splitlines() or chk.stderr.strip().splitlines())[-1:]
        extra = f" ({tail[0]})" if tail else ""
        bad.append(f"ruff check . fails{extra}: run `uv run ruff check .` and fix what it names")
    return bad


def check_crlf(base: str) -> list[str]:
    added = text(git("diff", "--name-only", "--diff-filter=A", f"{base}...HEAD")).splitlines()
    bad = []
    for path in added:
        blob = git("show", f"HEAD:{path}", check=False)
        if blob.returncode == 0 and b"\r\n" in blob.stdout:
            bad.append(
                f"added file {path} has CRLF line endings: save it with LF (new files are LF)"
            )
    return bad


def added_lines(base: str) -> dict[str, dict[int, str]]:
    """Path -> {line number in HEAD: text} for each line the branch adds under services/."""
    diff = text(git("diff", "-U0", "--no-color", "--no-ext-diff", f"{base}...HEAD", "--", SERVICES))
    found: dict[str, dict[int, str]] = {}
    path, number = None, 0
    for line in diff.splitlines():
        if line.startswith("+++ "):
            name = line[4:]
            path = name[2:] if name.startswith("b/") else None
            number = 0
        elif line.startswith("@@") and (m := HUNK.match(line)):
            number = int(m.group(1))
        elif path and line.startswith("+") and not line.startswith("+++"):
            found.setdefault(path, {})[number] = line[1:].rstrip("\r")
            number += 1
    return found


def source_lines(content: str) -> set[int]:
    """Line numbers (1-based) inside a `source:` / `listed_source:` text of a YAML file.

    The key line, and each line after it that is blank or indented deeper than the key."""
    inside: set[int] = set()
    indent = None
    for number, line in enumerate(content.splitlines(), start=1):
        key = SOURCE_KEY.match(line)
        if key:
            indent = len(key.group(1))
            inside.add(number)
        elif indent is not None and (not line.strip() or len(line) - len(line.lstrip()) > indent):
            inside.add(number)
        else:
            indent = None
    return inside


def check_services(base: str) -> list[str]:
    rule = load_figures_rule()
    bad = []
    for path, lines in sorted(added_lines(base).items()):
        suffix = Path(path).suffix
        if suffix not in NUMBER_SUFFIXES or rule["SKIP_PARTS"] & set(Path(path).parts):
            continue
        skip: set[int] = set()
        if suffix in YAML_SUFFIXES:
            blob = git("show", f"HEAD:{path}", check=False)
            skip = source_lines(blob.stdout.decode("utf-8", "replace"))
        for number, line in sorted(lines.items()):
            if number in skip or "noqa: figure" in line:
                continue
            if TICKET_KEY.search(line):
                bad.append(
                    f"{path}:{number} adds a TICKET- key: ticket keys live in tests and commit "
                    "messages, never in production code or comments; remove it"
                )
            seen = ISO_DATE.sub("DATE", line) if suffix in YAML_SUFFIXES else line
            for raw in rule["NUMBER"].findall(rule["without_ticket_keys"](seen)):
                value = int(raw.replace("_", "").replace(",", ""))
                if value >= rule["THRESHOLD"] and value not in rule["ALLOWED"]:
                    bad.append(
                        f"{path}:{number} adds a 4+ digit number ({raw}): name what it is in "
                        "ALLOWED in tests/unit/repo/test_no_trader_figures.py, or remove it"
                    )
    return bad


def main() -> int:
    parser = argparse.ArgumentParser(description="Check a branch before `git push`.")
    parser.add_argument("--base", default="origin/main")
    parser.add_argument("--authors", type=Path, default=DEFAULT_AUTHORS)
    args = parser.parse_args()

    root = Path(text(git("rev-parse", "--show-toplevel")).strip())
    remote = args.base.split("/", 1)[0]
    failures: list[str] = []

    fetch = git("fetch", remote, check=False)
    if fetch.returncode:
        reason = fetch.stderr.decode("utf-8", "replace").strip().splitlines()[-1:]
        failures.append(
            f"git fetch {remote} failed ({reason[0] if reason else 'no reason given'}): "
            "check the network and the remote, then re-run"
        )
    elif git("rev-parse", "--verify", "--quiet", args.base, check=False).returncode:
        failures.append(f"{args.base} does not exist: fetch it, then re-run")

    if not failures:
        failures += capped(check_authors(args.base, load_authors(args.authors), args.authors))
        failures += check_ancestor(args.base)
        failures += check_ruff(root)
        failures += capped(check_crlf(args.base))
        failures += capped(check_services(args.base))

    if failures:
        for line in failures:
            print(f"prepush: {line}")
        return 1
    print("prepush: OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
