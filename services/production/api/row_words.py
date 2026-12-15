"""Words for a row Scope could not read, signed in one place (D9, signed by rikk).

The adapter's own sentence for a refused row names values from his file, a guessed date, and for
an unforeseen failure a class name. It is stored as it was written, in the import_row table only.
A page says one of the two lines below, and the log says only which one (A or B): never that
sentence. A change of wording needs a new sign-off.
"""

from __future__ import annotations

from services.production.ctr.intake.row_reason import which

__all__ = ["CONTRACT_NOT_TOLD_APART", "ROW_NOT_READ", "plain", "which"]

CONTRACT_NOT_TOLD_APART = "We couldn't tell which contract this row is, so we didn't guess."
"""Line A: where the row's contract (or instrument) could not be told apart: an expiry that
cannot be placed, a name that is no contract, a month nobody wrote."""

ROW_NOT_READ = "We couldn't read this row."
"""Line B: any other row the adapter refused."""


def plain(reason: str | None) -> str:
    """The signed line for a stored row reason, whichever adapter wrote it."""
    return CONTRACT_NOT_TOLD_APART if which(reason) == "A" else ROW_NOT_READ
