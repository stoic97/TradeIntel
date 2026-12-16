"""Moved out of tests/unit/api/test_journal_figures_no_wrap.py by TICKET-974, so that no test file imports another."""

from __future__ import annotations

import re
from pathlib import Path

CSS = Path("services/production/api/static/css/app.css")


def nowrap(classes: str, inside: str) -> bool:
    """Whether app.css holds a span of these classes, inside this element, on one line."""
    own = {f".{c}" for c in classes.split()}
    for selectors, body in re.findall(
        r"([^{}]+)\{([^}]*)\}",
        re.sub(r"/\*.*?\*/", "", CSS.read_text(encoding="utf-8"), flags=re.DOTALL),
    ):
        if not re.search(r"white-space:\s*nowrap", body):
            continue
        for selector in (x.strip() for x in selectors.split(",")):
            parts = selector.split()
            if parts[-1] in own and (
                len(parts) == 1 or parts[0] in {f".{c}" for c in inside.split()}
            ):
                return True
    return False
