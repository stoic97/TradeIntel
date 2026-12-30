"""TICKET-1411: a deploy is not checked until its timers are, and its log says which one-off blocks ran.

Train 3 installed ``scope-market.timer`` through step d's ``cmp`` loop and its check passed,
while the timer sat disabled and had never run, for 13 days. Gate lines 1 and 3:

1. Step e's check block prints, for every timer the checked-out tag ships (read from its
   ``deploy/`` folder, not a list kept in the block): enabled or not, active or not, and the last
   run's exit code, or "never run". A timer that is not enabled prints a line starting ``ANSWER:``
   unless it is on the block's ``MEANT_OFF`` list, which prints "off (meant to be)". A non-zero
   last exit code prints an ``ANSWER:`` line too.
3. Step f's deploy-log entry lists each one-off ("once") block of the train as run or not run,
   with the reason, and the runbook says how to find them.

The block is extracted from the runbook and run in bash against a stubbed ``systemctl`` and
``git`` in a temp dir, as TICKET-1093's tests do. Every unit state here is made up; the expected
lines are typed from the gate's words, not read back from the block.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

DEPLOY = Path("docs/runbooks/deploy.md").read_text(encoding="utf-8")
DEPLOYS = Path("docs/runbooks/deploys.md").read_text(encoding="utf-8")


def _section(start: str, end: str) -> str:
    assert start in DEPLOY and end in DEPLOY, (start, end)
    return DEPLOY[DEPLOY.index(start) : DEPLOY.index(end)]


def _blocks(s: str) -> list[str]:
    out, cur = [], []
    for line in s.splitlines():
        if line.startswith("    "):
            cur.append(line.strip())
        elif cur:
            out.append("\n".join(cur))
            cur = []
    if cur:
        out.append("\n".join(cur))
    return out


STEP_E = _section("### e. Check production", "### f. Log it")
STEP_F = _section("### f. Log it", "### g. Sync the loop tracker")


def check_block() -> str:
    found = [b for b in _blocks(STEP_E) if "journalctl" in b]
    assert len(found) == 1, found
    return found[0]


def once_block() -> str:
    found = [b for b in _blocks(STEP_F) if "git show" in b and "once" in b]
    assert len(found) == 1, f"step f has {len(found)} blocks that list the train's once blocks"
    return found[0]


def _find_bash() -> str | None:
    found = [shutil.which("bash")]
    git = shutil.which("git")
    if git:
        found.append(str(Path(git).resolve().parents[1] / "bin" / "bash.exe"))
    for bash in found:
        if not bash or not Path(bash).exists():
            continue
        try:
            probe = subprocess.run(
                [bash, "--noprofile", "--norc"],
                input=b"( exit 3 )\necho ran $?\n",
                capture_output=True,
                timeout=60,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            continue
        if probe.stdout.strip() == b"ran 3":
            return bash
    return None


BASH = _find_bash()
needs_bash = pytest.mark.skipif(BASH is None, reason="no bash here that can run a block")

# A unit file under $BOX/units holds, one per line: is-enabled, is-active (timers), or
# ExecMainStartTimestamp, ExecMainStatus (services). No file: the unit is not installed.
SYSTEMCTL = r"""#!/usr/bin/env bash
echo "systemctl $*" >> "$BOX/calls"
unit=${@: -1}; f="$BOX/units/$unit"
case "$1" in
  is-enabled)
    [ -f "$f" ] || { echo "Failed to get unit file state for $unit: No such file or directory" >&2; exit 1; }
    s=$(sed -n 1p "$f"); echo "$s"; case "$s" in enabled*) exit 0 ;; *) exit 1 ;; esac ;;
  is-active)
    s=$(sed -n 2p "$f" 2>/dev/null); s=${s:-inactive}; echo "$s"; [ "$s" = active ]; exit ;;
  show)
    prop=; prev=
    for a; do case "$a" in --property=*) prop=${a#--property=} ;; esac; [ "$prev" = -p ] && prop=$a; prev=$a; done
    case "$prop" in
      ExecMainStartTimestamp) sed -n 1p "$f" 2>/dev/null; [ -f "$f" ] || echo ;;
      ExecMainStatus) s=$(sed -n 2p "$f" 2>/dev/null); echo "${s:-0}" ;;
    esac ;;
esac
exit 0
"""

GIT = r"""#!/usr/bin/env bash
echo "git $*" >> "$BOX/calls"
case "$1" in
  ls-tree) cat "$BOX/tree"; exit ;;
esac
exit 0
"""

OTHERS = {
    "journalctl": 'test -e "$BOX/no-startup" || echo Application startup complete\n',
    "sqlite3": "echo 0a1b2c3d4e5f\n",
    "curl": "true\n",
}

# The tag's deploy/ folder as git ls-tree prints it: two timers, their services, other files.
TREE = [
    "deploy/backup.sh",
    "deploy/scope-broker-sync.service",
    "deploy/scope-broker-sync.timer",
    "deploy/scope-market.service",
    "deploy/scope-market.timer",
    "deploy/scope.service",
]

RAN = "Mon 2099-01-05 10:00:01 UTC"
# what a working box holds: the market timer on and fine, broker sync off as meant
HEALTHY = {
    "scope-market.timer": "enabled\nactive",
    "scope-market.service": f"{RAN}\n0",
    "scope-broker-sync.timer": "disabled\ninactive",
}


class Box:
    def __init__(self, root: Path, units: dict[str, str], tree: list[str] = TREE):
        self.root = root
        for d in ("bin", "units", "srv/scope/migrations/versions"):
            (root / d).mkdir(parents=True)
        bodies = {"systemctl": SYSTEMCTL, "git": GIT}
        bodies |= {
            k: f'#!/usr/bin/env bash\necho "{k} $*" >> "$BOX/calls"\n{v}' for k, v in OTHERS.items()
        }
        for name, body in bodies.items():
            (root / "bin" / name).write_bytes(body.encode())
            (root / "bin" / name).chmod(0o755)
        for name, text in units.items():
            (root / "units" / name).write_bytes((text + "\n").encode())
        # git ls-tree lists a folder's entries sorted by name
        (root / "tree").write_bytes(("\n".join(sorted(tree)) + "\n").encode())
        (root / "srv/scope/migrations/versions/0001_made_up.py").write_bytes(b"")

    def run(self, *flags: str) -> list[str]:
        for flag in flags:
            (self.root / flag).write_bytes(b"")
        text = check_block().replace("/srv/scope", "$BOX/srv/scope")
        paste = 'export BOX="$PWD"; export PATH="$BOX/bin:$PATH"\n' + text + '\necho "NEXT"\n'
        done = subprocess.run(
            [BASH, "--noprofile", "--norc"],
            input=paste.encode(),
            cwd=self.root,
            capture_output=True,
            timeout=120,
            check=False,
            env=dict(os.environ),
        )
        out = done.stdout.decode().splitlines()
        assert out and out[-1] == "NEXT", out
        return out[:-1]

    @property
    def calls(self) -> list[str]:
        log = self.root / "calls"
        return log.read_text(encoding="utf-8").splitlines() if log.exists() else []


def timer_lines(out: list[str]) -> list[str]:
    return [line for line in out if line.startswith("scope-") or line.startswith("ANSWER:")]


def answers(out: list[str]) -> list[str]:
    return [line for line in out if line.startswith("ANSWER:")]


# ---------- gate 1: the runbook's block ----------


def test_the_meant_to_be_off_list_is_named_once_at_the_top_of_the_check_block():
    lines = check_block().splitlines()
    named = [i for i, line in enumerate(lines) if line.startswith("MEANT_OFF=")]
    assert len(named) == 1, "the check block names MEANT_OFF exactly once"
    assert lines[named[0]] == 'MEANT_OFF="scope-broker-sync.timer"'
    assert named[0] <= 3, "MEANT_OFF sits at the top of the block, after the cd and stop() lines"


def test_the_block_lists_no_timer_by_hand_it_reads_them_from_the_tag():
    b = check_block()
    assert "git ls-tree" in b and "deploy/" in b
    assert "scope-market.timer" not in b, "the timers come from deploy/ at the tag, not a list"


def test_the_check_is_still_one_subshell_that_starts_on_the_server():
    b = check_block()
    assert b.startswith("( cd /srv/scope || {") and b.endswith(")")
    assert b.rstrip(")").rstrip().endswith('echo "DONE check"')


# ---------- gate 1: what the block prints ----------


@needs_bash
def test_a_healthy_box_prints_each_timer_with_its_states_and_ends_in_done(tmp_path):
    out = Box(tmp_path, HEALTHY).run()
    assert timer_lines(out) == [
        "scope-broker-sync.timer: disabled, inactive, never run - off (meant to be)",
        "scope-market.timer: enabled, active, last exit 0",
    ]
    assert out[-1] == "DONE check" and not any(line.startswith("STOP") for line in out)


@needs_bash
def test_train_3s_market_timer_installed_but_disabled_and_never_run_is_a_line_to_answer(tmp_path):
    units = HEALTHY | {"scope-market.timer": "disabled\ninactive"}
    del units["scope-market.service"]
    out = Box(tmp_path, units).run()
    assert "scope-market.timer: disabled, inactive, never run" in out
    (line,) = answers(out)
    assert line.startswith("ANSWER: scope-market.timer ") and "not enabled" in line
    assert out[-1].startswith("STOP: 1 ANSWER line") and "DONE check" not in out


@needs_bash
def test_every_timer_is_printed_before_the_block_stops_for_an_answer(tmp_path):
    units = {
        "scope-market.timer": "disabled\ninactive",
        "scope-broker-sync.timer": "masked\ninactive",
    }
    tree = [*TREE, "deploy/scope-made-up.timer"]
    units["scope-made-up.timer"] = "disabled\ninactive"
    out = Box(tmp_path, units, tree).run()
    printed = [line.split(":")[0] for line in out if line.startswith("scope-")]
    assert printed == ["scope-broker-sync.timer", "scope-made-up.timer", "scope-market.timer"]
    # broker sync is off as meant (masked is off too); the other two each ask for an answer
    assert [a.split()[1] for a in answers(out)] == ["scope-made-up.timer", "scope-market.timer"]
    assert (
        out[-1].startswith("STOP: 2 ANSWER line")
        and len([x for x in out if x.startswith("STOP")]) == 1
    )


@needs_bash
def test_a_non_zero_last_exit_code_is_a_line_to_answer(tmp_path):
    units = HEALTHY | {"scope-market.service": f"{RAN}\n1"}
    out = Box(tmp_path, units).run()
    assert "scope-market.timer: enabled, active, last exit 1" in out
    (line,) = answers(out)
    assert line.startswith("ANSWER: scope-market.service ") and "1" in line
    assert out[-1].startswith("STOP: 1 ANSWER line")


@needs_bash
def test_a_timer_the_tag_ships_but_the_box_never_installed_is_a_line_to_answer(tmp_path):
    units = {k: v for k, v in HEALTHY.items() if not k.startswith("scope-market")}
    out = Box(tmp_path, units).run()
    assert "scope-market.timer: not-found, inactive, never run" in out
    (line,) = answers(out)
    assert line.startswith("ANSWER: scope-market.timer ") and "not installed" in line


@needs_bash
def test_an_enabled_timer_that_is_not_active_is_a_line_to_answer(tmp_path):
    # train 3's step 5 enables the timer without starting it; step 6 starts it
    out = Box(tmp_path, HEALTHY | {"scope-market.timer": "enabled\ninactive"}).run()
    (line,) = answers(out)
    assert line.startswith("ANSWER: scope-market.timer ") and "not active" in line


@needs_bash
def test_a_meant_off_timer_that_is_on_is_checked_like_any_other(tmp_path):
    units = HEALTHY | {
        "scope-broker-sync.timer": "enabled\nactive",
        "scope-broker-sync.service": f"{RAN}\n0",
    }
    out = Box(tmp_path, units).run()
    assert "scope-broker-sync.timer: enabled, active, last exit 0" in out
    assert not any("meant to be" in line for line in out) and out[-1] == "DONE check"


@needs_bash
def test_the_app_checks_still_stop_first_and_no_timer_is_read_after_a_failure(tmp_path):
    box = Box(tmp_path, HEALTHY)
    out = box.run("no-startup")
    assert [line for line in out if line.startswith("STOP")] == out[-1:]
    assert "no startup line" in out[-1]
    assert not any(c.startswith("systemctl") or c.startswith("git ls-tree") for c in box.calls)


# ---------- gate 3: the deploy log lists the train's once blocks ----------


def test_step_f_asks_for_every_once_block_as_run_or_not_run_with_the_reason():
    text = " ".join(STEP_F.split())
    assert "**Once blocks:**" in text and "**Timers:**" in text
    assert "run or not run" in text and "reason" in text
    assert "ANSWER" in text, "step f also takes step e's ANSWER lines with their answers"


def test_the_deploy_logs_entry_shape_has_the_once_blocks_and_the_timers():
    head = " ".join(DEPLOYS[: DEPLOYS.index("---")].split())
    assert "**Once blocks**" in head and "run or not run" in head
    assert "**Timers**" in head


GIT_ID = ["-c", "user.name=made up", "-c", "user.email=made-up@example.invalid"]

PREV_DOC = """# Runbook

## Market data

**The founder's steps, once:**

1. Add the keys.

**What runs:** a timer.

### Train 3, once: market data before the restart

**1. Staging first.**

    echo one

**2. The settings.**

    echo two

## 6. Before the first partner uploads

Nothing once here.
"""


def _repo(root: Path, tag_doc: str) -> Path:
    """A bare origin with v2099.01.01 (PREV_DOC) and v2099.01.02 (tag_doc), and a clone of it."""
    origin, work = root / "origin.git", root / "work"
    git = shutil.which("git")
    assert git

    def run(*args: str, cwd: Path = work) -> None:
        subprocess.run([git, *GIT_ID, *args], cwd=cwd, check=True, capture_output=True)

    subprocess.run([git, "init", "--bare", "-q", str(origin)], check=True, capture_output=True)
    subprocess.run([git, "clone", "-q", str(origin), str(work)], check=True, capture_output=True)
    doc = work / "docs/runbooks/deploy.md"
    doc.parent.mkdir(parents=True)
    for tag, text in (("v2099.01.01", PREV_DOC), ("v2099.01.02", tag_doc)):
        doc.write_bytes(text.encode())
        run("add", "docs/runbooks/deploy.md")
        run("commit", "-q", "-m", tag)
        run("tag", tag)
    run("push", "-q", "--tags", "origin", "HEAD:refs/heads/main")
    return work


def run_once_block(work: Path) -> list[str]:
    text = re.sub(r"(?m)^PREV=\S*; TAG=\S*", "PREV=v2099.01.01; TAG=v2099.01.02", once_block())
    done = subprocess.run(
        [BASH, "--noprofile", "--norc"],
        input=(text + '\necho "NEXT"\n').encode(),
        cwd=work,
        capture_output=True,
        timeout=120,
        check=False,
        env=dict(os.environ),
    )
    out = done.stdout.decode().splitlines()
    assert out and out[-1] == "NEXT", (out, done.stderr.decode())
    return out[:-1]


@needs_bash
def test_a_once_block_new_in_the_tag_is_listed(tmp_path):
    new = PREV_DOC.replace(
        "## 6. Before the first partner uploads",
        "## Broker sync\n\n**Production, once, after the deploy that carries it:**\n\n"
        "    echo three\n\n**Staging: never install these units there.**\n\n"
        "## 6. Before the first partner uploads",
    )
    out = run_once_block(_repo(tmp_path, new))
    assert [x for x in out if x.startswith("once:")] == [
        "once: **Production, once, after the deploy that carries it:**"
    ]
    assert out[-1] == "DONE once blocks"


@needs_bash
def test_a_change_inside_a_once_section_lists_it_and_a_change_outside_lists_nothing(tmp_path):
    new = PREV_DOC.replace("    echo two", "    echo two, changed").replace(
        "a timer.", "a timer, reworded."
    )
    out = run_once_block(_repo(tmp_path, new))
    # "What runs" is its own bold paragraph, so the founder's steps are untouched; step 2 of
    # train 3 sits under the train-3 heading, so that heading is listed
    assert [x for x in out if x.startswith("once:")] == [
        "once: ### Train 3, once: market data before the restart"
    ]


@needs_bash
def test_a_train_with_no_once_block_says_so_and_ends_in_done(tmp_path):
    new = PREV_DOC.replace("Nothing once here.", "Nothing once here, reworded.")
    out = run_once_block(_repo(tmp_path, new))
    assert not [x for x in out if x.startswith("once:")]
    assert any(x.startswith("0 once block") for x in out) and out[-1] == "DONE once blocks"
