"""Words for a row Scope could not read, signed in one place (D9, Jira 18203).

The adapter's own sentence for a refused row names values from his file, a guessed date, and for
an unforeseen failure a class name. It is stored as it was written and goes to the log; a page
says one of the two lines below and never that sentence. A change of wording needs a new sign-off.
"""

from __future__ import annotations

import re

CONTRACT_NOT_TOLD_APART = "We couldn't tell which contract this row is, so we didn't guess."
"""Where the row's contract (or instrument) could not be told apart: an expiry that cannot be
placed, a name that is no contract, a month nobody wrote."""

ROW_NOT_READ = "We couldn't read this row."
"""Any other row the adapter refused."""

_NOT_TOLD_APART = re.compile(r"contract|instrument cannot be identified|expiry|unknown month",
                             re.IGNORECASE)


def plain(reason: str | None) -> str:
    """The signed line for a stored row reason, whichever adapter wrote it."""
    return CONTRACT_NOT_TOLD_APART if _NOT_TOLD_APART.search(reason or "") else ROW_NOT_READ
