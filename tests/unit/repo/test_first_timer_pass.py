"""TICKET-1450: after every production deploy a new user's path is walked on a phone, and each
"Shipped knowingly" item has an owner and a date.

Work passed on staging with accounts that already existed, and nobody walked the live site as
a new user; a shipped-knowingly item sat in two deploy entries with no owner or date. These pin
the runbook lines the gate asks for, so a later edit cannot quietly drop one. The words checked
are the gate's own (gate lines 1-3, approved 24 Dec 2026, comment 19301), typed from the ticket,
not read back from the runbooks.
"""

import datetime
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


def test_step_f_and_the_header_state_the_owner_and_fix_by_format():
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


# ---------- rikk's review of 28 Dec (review 6526413581): the open items, parsed ----------
#
# Gate 3 says *every* Shipped knowingly item names an owner and a fix-by date. Old entries stay as
# written, so the items still open are gathered in one list under the deploys.md header, and each
# one is parsed here. The owners and dates below are rikk's answers of 30 Dec 2026 (Discord, 8:54),
# typed from those answers before the list was written, not read back from it.

OPEN_HEAD = "## Still open, shipped knowingly"
CLOSED_LEAD = "**Closed:**"
ITEM = re.compile(
    r"^(?P<what>\S.*?) — owner: (?P<owner>[^\s,][^,]*), fix by: (?P<date>\d{4}-\d{2}-\d{2})$"
)
# The newest entry in deploys.md when the open list was written (the 23 Dec configuration entry).
# Every entry after it carries owner and date on its own Shipped knowingly line.
LIST_WRITTEN_AFTER = "2026-12-23"


def _header() -> str:
    return LOG[: LOG.index("\n---\n")]


def _open_items(text: str) -> list[str]:
    assert OPEN_HEAD in text, "deploys.md has no 'Still open, shipped knowingly' list"
    rest = text[text.index(OPEN_HEAD) + len(OPEN_HEAD) :]
    end = rest.find(CLOSED_LEAD)
    body = rest if end < 0 else rest[:end]
    items = re.split(r"^- ", body, flags=re.MULTILINE)[1:]
    return [_flat(item) for item in items]


def _item_problem(item: str) -> str | None:
    """Why an open item is not complete, or None when it names an owner and a real date."""
    found = ITEM.match(item)
    if not found:
        return "no '— owner: name, fix by: YYYY-MM-DD'"
    try:
        datetime.date.fromisoformat(found["date"])
    except ValueError:
        return f"fix by {found['date']} is not a date"
    return None


def _shipped_knowingly_problems(line: str) -> list[str]:
    """The items of one entry's Shipped knowingly line that lack an owner or a date."""
    if line.strip().rstrip(".") == "none":
        return []
    items = [i for i in re.split(r"(?<=\d{4}-\d{2}-\d{2})\s*[;.]\s*", line.strip()) if i]
    return [f"{i!r}: {p}" for i in items if (p := _item_problem(i.rstrip(".")))]


def _entries_after(day: str) -> list[tuple[str, str]]:
    body = LOG[LOG.index("\n---\n") :]
    parts = re.split(r"^### ", body, flags=re.MULTILINE)[1:]
    out = []
    for part in parts:
        when = re.match(r"(\d{4}-\d{2}-\d{2})", part)
        if when and when[1] > day:
            out.append((when[1], part))
    return out


def test_the_checker_refuses_an_unowned_or_undated_item_and_takes_a_complete_one():
    # Made-up items, so the parser is proved on text that is not the log.
    assert _item_problem("a made-up item — owner: Asha, fix by: 2027-02-03") is None
    assert _item_problem("a made-up item with nobody named") is not None
    assert _item_problem("a made-up item — owner: , fix by: 2027-02-03") is not None
    assert _item_problem("a made-up item — owner: Asha") is not None
    assert _item_problem("a made-up item — owner: Asha, fix by: soon") is not None
    assert _item_problem("a made-up item — owner: Asha, fix by: 2027-13-40") is not None
    made_up = f"# Log\n\n{OPEN_HEAD}\n\n- one — owner: Asha, fix by: 2027-02-03\n- two, unowned\n\n{CLOSED_LEAD} three.\n"
    assert _open_items(made_up) == ["one — owner: Asha, fix by: 2027-02-03", "two, unowned"]
    assert _shipped_knowingly_problems("none") == []
    assert (
        _shipped_knowingly_problems(
            "one — owner: Asha, fix by: 2027-02-03; two — owner: Ravi, fix by: 2027-02-04."
        )
        == []
    )
    assert (
        len(_shipped_knowingly_problems("one — owner: Asha, fix by: 2027-02-03; two, unowned."))
        == 1
    )


def test_the_open_list_sits_under_the_deploy_log_header():
    header = _header()
    assert OPEN_HEAD in header
    intro = _flat(header[: header.index(OPEN_HEAD)])
    assert "Still open, shipped knowingly" in intro, "the header's rule points at the open list"
    assert "Entries older than this are left as they were written." not in intro, (
        "the old line said nothing about where their open items went"
    )


def test_every_open_item_names_an_owner_and_a_valid_fix_by_date():
    items = _open_items(_header())
    assert items, "the open list is empty"
    problems = [f"{i!r}: {p}" for i in items if (p := _item_problem(i))]
    assert not problems, problems


def test_the_open_list_holds_rikks_open_items_with_rikks_owners():
    # rikk, 30 Dec 2026: a marker each open item carries, and its owner (names, never login ids).
    expected = {
        "SCOPE_MARKET_DIR": "Vishal",  # (1) 19 Dec, minute bars missing, 1409
        "899": "Vishal",  # (2) needs minute bars, waits on 1409
        "1161 and 1162": "rikk",  # (2)
        "1210": "rikk",  # (3) the iPhone half
        "912": "Vishal",  # (4) gate 5; (6) 912's UAT Fail folds into it
        "require_reviewed": "rikk",  # (5) the broker connector
    }
    items = _open_items(_header())
    assert len(items) == len(expected), items
    for marker, owner in expected.items():
        hits = [i for i in items if marker in ITEM.match(i)["what"]]
        assert len(hits) == 1, (marker, hits)
        assert ITEM.match(hits[0])["owner"] == owner, (marker, hits[0])


def test_the_closed_items_are_marked_closed_not_listed_open():
    header = _header()
    items = " ".join(_open_items(header))
    closed = _flat(header[header.index(CLOSED_LEAD) :])
    # rikk's correction, 30 Dec 9:36: 1108 is closed, by Pawan's ruling of 28 Nov to keep the
    # 30-day admin session, and 1501 closes as not building.
    closed_tickets = ("1137", "1166", "1103", "1108", "1501")
    train_4 = ("1185", "1191", "1157", "1172", "1173", "1179", "1212")
    for ticket in closed_tickets + train_4:
        assert ticket in closed, ticket
        assert ticket not in items, ticket


def test_every_entry_after_the_open_list_names_owner_and_date_on_each_item():
    problems = []
    for day, entry in _entries_after(LIST_WRITTEN_AFTER):
        if "- **Deployed:**" not in entry:
            continue  # a configuration-only entry ships nothing
        line = re.search(r"^- \*\*Shipped knowingly:\*\* (.+)$", entry, flags=re.MULTILINE)
        if not line:
            problems.append(f"{day}: no Shipped knowingly line")
            continue
        problems += [f"{day}: {p}" for p in _shipped_knowingly_problems(line[1])]
    assert not problems, problems
