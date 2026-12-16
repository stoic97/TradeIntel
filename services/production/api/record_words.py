# TICKET-1103. D9: signed in Pawan's comment on the ticket, 30 Nov 2026, 14:30 IST.
"""Words for a record Scope cannot read, signed in one place.

A page that cannot read the owner's file says these and never the exception's text, which
names the quantity, date and lot size. That text goes to the log. The signed-in page may
name the instrument, which is the trader's own; the public card names nothing.

Nothing here speaks of an earlier reading: no route shows one after an unreadable upload,
because that upload becomes the record. A change of wording needs a new sign-off.
"""

from __future__ import annotations

CARD_UNAVAILABLE = "This challenge's record isn't available right now."
"""The public challenge card when the owner's record cannot be read: that, and nothing else."""

# Signed D9 text, kept on one line: tests read this file for the sentence verbatim.
QUANTITY_NOT_LOTS = "Your file has {instrument} in a quantity that is not a whole number of lots, so Scope can't read this upload yet."  # noqa: E501
"""The signed-in not-ready page for a quantity no lot size divides, first paragraph."""

# Signed wording: Scope's own lot data at fault, not his file.
LOT_SIZE_MISSING = (
    "Scope is missing the lot size for {instrument} on the date of one of your trades, "
    "so it can't read this upload yet."
)
"""The signed-in not-ready page where Scope's own lot data is at fault, first paragraph. It names
no date, quantity or lot size, and says nothing of his file."""

QUANTITY_OUR_GAP = "This is our gap, not a problem with your file. Nothing has been discarded."
"""The second paragraph where Scope's own lot data is at fault: there the gap is ours."""

QUANTITY_KEPT = "Nothing has been discarded."
"""The second paragraph for a quantity no lot size divides. His file holds that quantity, so
the gap line is not said after the sentence naming it: only its last sentence is."""
