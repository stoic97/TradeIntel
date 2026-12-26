"""Caddy's access log never keeps a token from a query string, on production or staging.

The reset link carries its token after ``#``, which Caddy never sees; a link with ``?token=``
(typed by hand, or a confirm link) would still reach Caddy's log. Both site blocks wrap their
log format in a filter that deletes the ``token`` query parameter, and the deploy runbook names
the line and the check that proves it on the box.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
CADDYFILE = (ROOT / "deploy" / "Caddyfile").read_text(encoding="utf-8")
RUNBOOK = (ROOT / "docs" / "runbooks" / "deploy.md").read_text(encoding="utf-8")

FILTER = re.compile(
    r"format filter \{\s*wrap console\s*fields \{\s*request>uri query \{\s*delete token\s*\}\s*\}\s*\}"
)


def _log_blocks() -> list[str]:
    return re.findall(r"\tlog \{.*?\n\t\}", CADDYFILE, flags=re.S)


def test_both_sites_log_through_the_token_filter():
    blocks = _log_blocks()
    assert len(blocks) == 2
    for block in blocks:
        assert FILTER.search(block), block
        assert "\t\tformat console\n" not in block


def test_the_runbook_names_the_line_and_the_check():
    assert "request>uri query {" in RUNBOOK and "delete token" in RUNBOOK
    assert "/password/reset?token=caddy-log-check" in RUNBOOK
    assert "grep -c caddy-log-check /var/log/caddy/scope.log" in RUNBOOK
    assert "grep -c caddy-log-check /var/log/caddy/scope-staging.log" in RUNBOOK
