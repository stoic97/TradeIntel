"""TICKET-1450: after every production deploy a new user's path is walked on a phone, and each
"Shipped knowingly" item has an owner and a date.

Work passed on staging with accounts that already existed, and nobody walked the live site as
a new user; a shipped-knowingly item sat in two deploy entries with no owner or date. These pin
the runbook lines the gate asks for, so a later edit cannot quietly drop one. The words checked
are the gate's own (gate lines 1-3, approved 24 Dec 2026, comment 19301), typed from the ticket,
not read back from the runbooks.
"""

import re
from pathlib import Path

RUNBOOKS = Path("docs/runbooks")
DEPLOY = (RUNBOOKS / "deploy.md").read_text(encoding="utf-8")
SMOKE = (RUNBOOKS / "uat-smoke.md").read_text(encoding="utf-8")
LOG = (RUNBOOKS / "deploys.md").read_text(encoding="utf-8")

FIRST_TIMER_LINE = "**First-timer pass:** who, device, Pass or Fail, time"  # gate line 2


def _flat(text: str) -> str:
    return " ".join(text.split())


def _section(text: str, start: str, end: str) -> str:
    assert start in text, f"no section {start!r}"
    begin = text.index(start)
    return text[begin : text.index(end, begin + len(start))]


def _first_timer_section() -> str:
    head = "## First-timer pass on production"
    assert head in SMOKE, "uat-smoke.md has no first-timer pass on production"
    rest = SMOKE[SMOKE.index(head) + len(head) :]
    nxt = re.search(r"^## ", rest, flags=re.MULTILINE)
    return rest[: nxt.start()] if nxt else rest


def test_the_first_timer_pass_is_six_numbered_lines_or_fewer():
    steps = re.findall(r"^\d+\. ", _first_timer_section(), flags=re.MULTILINE)
    assert 1 <= len(steps) <= 6, steps


def test_the_first_timer_pass_walks_a_new_users_path_on_production_on_a_phone():
    words = _flat(_first_timer_section())
    for needed in (
        "https://scope.plusev.in",  # production, not staging
        "phone",
        "fresh login id",
        "the upload page's own steps",  # export a tradebook as the page says
        "Upload",
        "Home",
        "hero screen",
        "Delete everything",  # the test account never stays on production
        "the team's own",
        "never a trader's",
        "admin list",  # never an admin id
    ):
        assert needed in words, needed
    assert "staging.scope.plusev.in" not in words


def test_step_f_makes_the_first_timer_line_part_of_a_complete_entry():
    log_it = _flat(_section(DEPLOY, "### f. Log it", "### g. "))
    assert FIRST_TIMER_LINE in log_it
    assert "complete only" in log_it
    assert "did not build the train" in log_it
    assert "new Bug" in log_it and "same day" in log_it
    assert "First-timer pass on production" in log_it  # points at the pass in uat-smoke.md


def test_every_shipped_knowingly_item_names_an_owner_and_a_fix_by_date():
    log_it = _flat(_section(DEPLOY, "### f. Log it", "### g. "))
    header = _flat(LOG[: LOG.index("\n---\n")])
    for text in (log_it, header):
        assert "Shipped knowingly" in text
        assert "owner:" in text and "fix by:" in text
    assert "First-timer pass" in header


def test_the_next_tags_pre_flight_lists_the_open_items_for_the_founder():
    pre_flight = _flat(
        _section(DEPLOY, "### Before a train: production against the deploy log", "### a. ")
    )
    assert "Shipped knowingly" in pre_flight
    assert "still open" in pre_flight
    assert "founder" in pre_flight and "before his go" in pre_flight


def test_the_deploy_log_header_names_the_step_that_writes_it():
    header = LOG[: LOG.index("\n---\n")]
    assert "step f" in header  # "f. Log it"; g is the loop tracker
    assert "step g" not in header
