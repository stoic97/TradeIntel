"""Ready, and the merge batch, read CI's `checks`, not a suite run on a laptop.

TICKET-1129, gate lines 2 to 4 (line 1 answered by the founder on 12 Dec): from 19 Dec 2026,
once main's `checks` has been green seven days in a row after the CI-shards merge, CI's
`checks` on the exact tree counts as the suite run. Until then the local run stays, and the
pages say so with "until 19 Dec".

These tests pin the workflow and the words; they never run the suite.
"""

from __future__ import annotations

import re
from pathlib import Path

WORKFLOW = Path(".github/workflows/ci.yml").read_text(encoding="utf-8")
CONTRIBUTING = Path("CONTRIBUTING.md").read_text(encoding="utf-8")
TEMPLATE = Path(".github/pull_request_template.md").read_text(encoding="utf-8")

LIVE_FROM = "19 Dec 2026"


def _on_block() -> str:
    match = re.search(r"^on:\n(.*?)(?=^\S)", WORKFLOW, re.MULTILINE | re.DOTALL)
    assert match, "ci.yml has no on: block"
    return match.group(1)


def _before_review() -> str:
    return CONTRIBUTING[
        CONTRIBUTING.index("## Before review") : CONTRIBUTING.index("## Review and merge")
    ]


def test_a_push_to_a_batch_branch_runs_the_workflow():
    """Line 2: pr-merger pushes the throwaway merge to batch/... and waits for `checks` on that
    commit. `checks` and `research-fits` are jobs of this one workflow, so the trigger is the
    whole change."""
    push = re.search(r"^  push:\n    branches: \[([^\]]*)\]", _on_block(), re.MULTILINE)
    assert push, "ci.yml has no push: branches: [...] line"
    branches = [b.strip().strip("'\"") for b in push.group(1).split(",")]
    assert branches == ["main", "batch/**"], branches
    assert re.search(r"^  pull_request:\s*$", _on_block(), re.MULTILINE), "PRs still run CI"


def test_both_checks_the_batch_reads_run_on_every_trigger():
    """Neither job may be filtered off a batch push: the batch waits for both."""
    for job in ("checks", "research-fits"):
        body = re.search(
            rf"^  {re.escape(job)}:\n(.*?)(?=^  \S|\Z)", WORKFLOW, re.MULTILINE | re.DOTALL
        )
        assert body, f"no {job} job"
        head = body.group(1).split("steps:")[0]
        assert "github.ref" not in head and "github.event_name" not in head, (job, head)


def test_ready_is_checks_green_on_the_head_after_main_is_merged_in():
    """Line 3: the total line and the sha go in the PR body; no local full run is asked for."""
    text = " ".join(_before_review().split())
    assert "**Ready** is CI's `checks` green on the PR's head after `main` is merged in" in text
    assert "the `Totals` line of that run and the head sha" in text
    assert "A full run on your own machine is not asked for" in text
    assert f"From {LIVE_FROM}" in text and "until 19 Dec" in text
    assert "seven days in a row" in text


def test_the_local_make_test_survives_only_as_until_19_dec():
    """Line 4: nothing asks for a local full run after 19 Dec except where it says until when."""
    for line in _before_review().split("\n- "):
        if "make test" in line:
            assert "until 19 Dec" in line, line


def test_the_batch_rule_is_on_the_page():
    """Line 2 and line 1(b), short form: the batch's tree, its total line, the research paths."""
    text = " ".join(CONTRIBUTING.split())
    assert "pushed to a `batch/…` branch" in text
    assert "the same tree `main` will get" in text
    assert "`research-fits`" in text and "`uv.lock`" in text
    assert "deleted afterwards" in text


def test_the_pr_template_asks_for_ci_on_the_head():
    assert "GREEN (CI `checks` on the head after main merged in: Totals line, sha)" in TEMPLATE
    assert "- [ ] `main` merged in; CI `checks` green on that head" in TEMPLATE
    for line in TEMPLATE.splitlines():
        if "make test" in line:
            assert "until 19 Dec" in line, line
