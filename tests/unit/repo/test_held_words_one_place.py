"""TICKET-1382 gate 3: the held-not-counted words live in one place.

``formatting.held_not_counted`` is the one source of "position(s) held past the day is/are not
counted here." A template prints them by calling it, never by typing them, whole or in pieces
(``position{{ " held past the day is" if n == 1 else ... }} not counted here.``). So no template
under services/production/api/templates may hold "held past the day is" or "are" followed,
within the same line, by "not counted here"; and the pages that call the helper keep calling
it, so this guard has something real to protect. Other words that end "not counted here"
(a share's lot, on the after-a-loss card) are their own and are not this guard's.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

API = Path("services/production/api")
TEMPLATES = API / "templates"
# The whole phrase, or its pieces joined by a Jinja choice on the same line.
TYPED = re.compile(r"held past the day (?:is|are)\b[^\n]*?not counted here", re.IGNORECASE)
CALLERS = (
    TEMPLATES / "_against.html",
    TEMPLATES / "scope" / "_past_number.html",
    TEMPLATES / "all_brokers.html",
    API / "process.py",
)


def test_no_template_types_the_held_not_counted_words():
    typed = sorted(
        f"{path.as_posix()}: {found.group(0)!r}"
        for path in TEMPLATES.rglob("*.html")
        for found in TYPED.finditer(path.read_text(encoding="utf-8"))
    )
    assert typed == [], "print these words with held_not_counted(n), formatting.py's"


def test_the_words_live_in_formatting():
    source = (API / "formatting.py").read_text(encoding="utf-8")
    assert '"position held past the day is not counted here."' in source
    assert '"positions held past the day are not counted here."' in source


@pytest.mark.parametrize("path", CALLERS, ids=lambda p: p.as_posix())
def test_the_pages_that_print_the_words_call_the_helper(path):
    assert "held_not_counted(" in path.read_text(encoding="utf-8")
