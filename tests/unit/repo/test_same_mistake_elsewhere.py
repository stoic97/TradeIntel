"""A bug fix says where else the same mistake was looked for (TICKET-1449).

Gate lines 1, 2 and 4 (approved on the ticket, 24 Dec 2026). The expected words are typed from
the ticket's gate, not read back from the files: line 1's checklist line word for word, and
line 2's reason. Line 3 (the pr-reviewer skill reports the line) lives in the team's saved
skill, not in this repo.

The ticket's "Do not": CI never blocks a merge on this line. It is a reviewer's finding, so
no workflow reads it.
"""

from __future__ import annotations

from pathlib import Path

TEMPLATE = Path(".github/pull_request_template.md").read_text(encoding="utf-8")
CONTRIBUTING = Path("CONTRIBUTING.md").read_text(encoding="utf-8")
WORKFLOWS = sorted(Path(".github/workflows").glob("*.y*ml"))

# Gate line 1, copied from the ticket.
BUG_FIX_LINE = (
    "Bug fix: I searched for the same mistake elsewhere. Found in N other places: … "
    "(each fixed here, or named by its ticket number)"
)


def _checklist() -> str:
    return TEMPLATE[TEMPLATE.index("### Checklist") :]


def _before_review() -> str:
    return CONTRIBUTING[
        CONTRIBUTING.index("## Before review") : CONTRIBUTING.index("## Review and merge")
    ]


def test_the_template_has_the_bug_fix_line_once_as_a_checkbox():
    """Line 4: fails when the template loses the line, or the line's words change."""
    lines = [line for line in _checklist().splitlines() if BUG_FIX_LINE in line]
    assert lines == [f"- [ ] {BUG_FIX_LINE}"], lines


def test_contributing_says_it_with_the_reason_under_before_review():
    """Line 2: one sentence under "Before review", with December's reason."""
    text = " ".join(_before_review().split())
    assert text.count("the same mistake") == 1, text
    assert "in December two kinds of mistake came back after being fixed" in text


def test_no_workflow_reads_the_line():
    """The ticket's "Do not": a reviewer's finding, never a required check."""
    assert WORKFLOWS, "no workflow files found"
    for path in WORKFLOWS:
        text = path.read_text(encoding="utf-8")
        assert "same mistake" not in text and "Bug fix:" not in text, path
