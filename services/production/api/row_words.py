"""Words for a row Scope could not read, signed in one place (D9, signed by rikk).

The adapter's own sentence for a refused row names values from his file, a guessed date, and for
an unforeseen failure a class name. It is stored as it was written, in the import_row table only.
A page says one of the two lines below, and the log says only which one (A or B): never that
sentence. A change of wording needs a new sign-off.
"""

from __future__ import annotations

import re

CONTRACT_NOT_TOLD_APART = "We couldn't tell which contract this row is, so we didn't guess."
"""Line A: where the row's contract (or instrument) could not be told apart: an expiry that
cannot be placed, a name that is no contract, a month nobody wrote."""

ROW_NOT_READ = "We couldn't read this row."
"""Line B: any other row the adapter refused."""

_QUOTED = re.compile(r"""'[^']*'|"[^"]*\"""")
"""A value from his file, as the adapters write it: in quotes."""

_NOT_TOLD_APART = re.compile(r"contract|instrument cannot be identified|expiry|unknown month",
                             re.IGNORECASE)


def which(reason: str | None) -> str:
    """"A" where the contract could not be told apart, otherwise "B". Read from the adapter's
    fixed text only: what it quotes from his file is taken out first, so no value can decide."""
    return "A" if _NOT_TOLD_APART.search(_QUOTED.sub(" ", reason or "")) else "B"


def plain(reason: str | None) -> str:
    """The signed line for a stored row reason, whichever adapter wrote it."""
    return CONTRACT_NOT_TOLD_APART if which(reason) == "A" else ROW_NOT_READ
