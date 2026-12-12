"""TICKET-1101: before a train, production's /health is checked against the deploy log.

Production once moved by a deploy nobody logged, and it was found by chance weeks later. The
runbook's first pre-flight block now reads ``code_version`` from production's ``/health`` and
the **Deployed** value of the newest entry in ``docs/runbooks/deploys.md`` on origin/main,
resolves both to commits, and stops when they differ. It also prints the days since production
last moved and the PR merges on origin/main since, and says "train overdue" past 8 days.

It runs on the deployer's own machine, in a TradeIntel checkout: it reads /health and nothing
else, and never touches the droplet. The block is taken from the runbook and run in bash,
straight and inside a nested bash, with ``curl`` and ``git`` stubbed. Tags and shas are made up.
"""

from __future__ import annotations

import datetime
import os
import shutil
import subprocess
from pathlib import Path

import pytest

DEPLOY = Path("docs/runbooks/deploy.md").read_text(encoding="utf-8")
START = "### Before a train: production against the deploy log"
END = "### a. Refresh staging"

LOG_ENTRY = """# Production deploys

---

### {when} 08:40 IST — `v2099.01.01` → `{deployed}`

- **Deployed:** `{deployed}` · **Previous:** `v2099.01.01`
- **Run by:** founder

### 2099-01-01 10:00 IST — older

- **Deployed:** `v2099.01.01` · **Previous:** `abc0000`
"""

REFS = {
    "v2099.01.02": "aaa1111",
    "aaa1111": "aaa1111",
    "v2099.01.03": "bbb2222",
    "bbb2222": "bbb2222",
}

GIT = (
    'case "$1" in\n'
    ' rev-parse) if [ "$2" = "--show-toplevel" ]; then echo "$BOX"; exit 0; fi\n'
    '   n="${4%^\\{commit\\}}"; test -f "$BOX/refs/$n" || exit 1; cat "$BOX/refs/$n"; exit 0;;\n'
    ' fetch) test ! -e "$BOX/fetch-fails"; exit;;\n'
    ' show) cat "$BOX/deploys.md"; exit;;\n'
    " rev-list) echo 12; exit;;\n"
    "esac\nexit 0\n"
)
CURL = 'test ! -e "$BOX/curl-fails" || exit 22\ncat "$BOX/health"\n'


def the_block() -> str:
    assert START in DEPLOY, "the runbook has no pre-flight check against the deploy log"
    section = DEPLOY[DEPLOY.index(START) : DEPLOY.index(END)]
    lines = [line[4:] for line in section.splitlines() if line.startswith("    ")]
    assert lines, "the section has no block"
    return "\n".join(lines)


def _bash() -> str | None:
    bash = shutil.which("bash")
    return bash if bash and Path(bash).exists() else None


BASH = _bash()
needs_bash = pytest.mark.skipif(BASH is None, reason="no bash here")
HOW = pytest.mark.parametrize("how", ["straight", "nested"])


def run(
    tmp_path: Path, how: str, live: str, deployed: str, days_ago: int = 2, *flags: str
) -> list[str]:
    box = tmp_path
    (box / "bin").mkdir()
    (box / "refs").mkdir()
    for name, body in (("git", GIT), ("curl", CURL)):
        path = box / "bin" / name
        path.write_text(f'#!/usr/bin/env bash\necho "{name} $*" >> "$BOX/calls"\n{body}')
        path.chmod(0o755)
    for name, sha in REFS.items():
        (box / "refs" / name).write_text(sha)
    today = (
        datetime.datetime.now(datetime.UTC).astimezone().date()
    )  # the local date, as the block's own
    when = (today - datetime.timedelta(days=days_ago)).isoformat()
    (box / "deploys.md").write_text(LOG_ENTRY.format(when=when, deployed=deployed))
    (box / "health").write_text(f'{{"status":"ok","code_version":"{live}"}}')
    for flag in flags:
        (box / flag).write_text("")
    paste = (
        'export BOX="$PWD" OUTER=$SHLVL; export PATH="$BOX/bin:$PATH"\n'
        + ("bash --noprofile --norc\n" if how == "nested" else "")
        + the_block()
        + '\necho "NEXT depth=$((SHLVL - OUTER))"\n'
    )
    done = subprocess.run(
        [BASH, "--noprofile", "--norc"],
        input=paste.encode(),
        cwd=box,
        capture_output=True,
        timeout=60,
        check=False,
        env=dict(os.environ),
    )
    out = done.stdout.decode().splitlines()
    depth = 1 if how == "nested" else 0
    assert out and out[-1] == f"NEXT depth={depth}", f"the shell did not stay open: {out}"
    return out[:-1]


@needs_bash
@HOW
def test_equal_passes_and_prints_both_lines(tmp_path, how):
    out = run(tmp_path, how, live="v2099.01.02", deployed="v2099.01.02")
    assert not [line for line in out if line.startswith("STOP")], out
    assert "production: v2099.01.02, the deploy log's newest entry" in out[0]
    assert any(
        "production last moved 2 days ago; 12 PR merges on origin/main since" in line
        for line in out
    )
    assert out[-1] == "DONE production against the log"


@needs_bash
@HOW
def test_a_tag_and_its_commit_count_as_equal(tmp_path, how):
    out = run(tmp_path, how, live="v2099.01.02", deployed="aaa1111")
    assert out[-1] == "DONE production against the log", out


@needs_bash
@HOW
def test_different_stops_naming_both_and_nothing_after_runs(tmp_path, how):
    out = run(tmp_path, how, live="v2099.01.03", deployed="v2099.01.02")
    assert out[-1] == (
        "STOP: production runs v2099.01.03; the deploy log's newest entry is "
        "v2099.01.02 - a deploy was not logged"
    ), out
    assert not any("last moved" in line or line.startswith("DONE") for line in out)


@needs_bash
@HOW
def test_past_eight_days_it_says_the_train_is_overdue(tmp_path, how):
    out = run(tmp_path, how, "v2099.01.02", "v2099.01.02", 9)
    assert any(line.startswith("train overdue") for line in out), out
    (tmp_path / "x").mkdir()
    assert "train overdue" not in "\n".join(
        run(tmp_path / "x", how, "v2099.01.02", "v2099.01.02", 8)
    )


@needs_bash
@HOW
def test_an_unreadable_health_stops(tmp_path, how):
    out = run(tmp_path, how, "v2099.01.02", "v2099.01.02", 2, "curl-fails")
    assert out[-1] == "STOP: could not read production's /health", out


@needs_bash
def test_it_fetches_only_health_and_never_the_droplet(tmp_path):
    run(tmp_path, "straight", live="v2099.01.02", deployed="v2099.01.02")
    curls = [c for c in (tmp_path / "calls").read_text().splitlines() if c.startswith("curl")]
    assert len(curls) == 1 and curls[0].endswith("https://scope.plusev.in/health"), curls
    block = the_block()
    assert "/srv/scope" not in block and "ssh" not in block.lower()


def test_it_is_the_first_block_of_the_release_train():
    train = DEPLOY[DEPLOY.index("## The release train") :]
    assert train.index(START) < train.index(END)
    first_block = next(i for i, line in enumerate(train.splitlines()) if line.startswith("    "))
    assert train.splitlines()[first_block].strip().startswith("( stop()"), (
        "the train's first block is not the check"
    )
