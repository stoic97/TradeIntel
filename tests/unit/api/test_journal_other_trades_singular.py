"""TICKET-1152: the day's "other trades" fold names one trade in the singular.

Found in review (17780): the summary read "The other 1 trades". No day in the contract fixture
leaves exactly one trade in the fold, so this renders the template's own summary line, read
out of journal.html, with one row and with two.
"""

from __future__ import annotations

import re
from pathlib import Path

from services.production.api.app import TEMPLATES

LINE = re.search(r'<summary class="body-small">[^\n]*?The other[^\n]*?</summary>',
                 Path("services/production/api/templates/journal.html").read_text(encoding="utf-8"))


def summary(n: int) -> str:
    assert LINE, "journal.html has the other-trades summary"
    html = TEMPLATES.env.from_string(LINE.group(0)).render(rest_rows=list(range(n)))
    return " ".join(re.sub(r"<[^>]+>", " ", html).split())


def test_one_other_trade_is_singular():
    assert summary(1) == "The other trade", summary(1)


def test_more_than_one_keeps_the_count():
    assert summary(4) == "The other 4 trades", summary(4)
