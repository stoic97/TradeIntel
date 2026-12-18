"""The broker chip every signed-in page carries since step 3 (TICKET-1279), and how a page test
reads a page without it.

The chip is the same on every page: a logo, his masked account, a date or time, and a ``details``
menu. A test about what one page says, or about where its own toggle is, reads the page without
the chip; the chip's own tests are in tests/unit/api/test_broker_account_chip.py.
"""

from __future__ import annotations

import re

CHIP = re.compile(r'<section class="account-chip".*?</section>', flags=re.S)


def without_account_chip(html: str) -> str:
    """The page with the broker chip taken out."""
    return CHIP.sub("", html)
