"""TICKET-1375 gate 2: the if-then names a rule once carried ("If I've taken 3 trades → stop for
the day") are gone from every page and the code behind it. A rule has one name, its own words
(``chips.name``); this reads the source, so a second name cannot come back unseen."""

from __future__ import annotations

import re
from pathlib import Path

ROOTS = (Path("services"),)
SECOND_NAME = re.compile(
    r"If I've taken|If I've had|If I'm down|If I'm sizing|If it's \{|→ stop for the day"
    r"|→ no new trade"
)


def sources() -> list[Path]:
    return sorted(
        p for root in ROOTS for p in root.rglob("*") if p.suffix in (".py", ".html", ".md", ".json")
    )


def test_there_is_something_to_read():
    assert any(p.name == "chips.py" for p in sources())


def test_no_rule_has_a_second_name():
    found = {
        str(p): hits
        for p in sources()
        if (hits := SECOND_NAME.findall(p.read_text(encoding="utf-8", errors="ignore")))
    }
    assert not found, found
