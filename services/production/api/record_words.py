# TICKET-1103
"""Words for a record Scope cannot read, signed in one place.

A page that cannot read the owner's file says one of these and nothing else: never the
exception's text, which names his instrument, quantity, date and lot size. The exception
goes to the log. Each sentence is the product's own and waits for the D9 copy sign-off.
"""

from __future__ import annotations

CARD_UNAVAILABLE = "This challenge's record isn't available right now."  # pending D9 (TICKET-1103)
"""The public challenge card when the owner's record cannot be read: that, and nothing else."""

# One literal on one line, so a grep for the sentence finds it whole.
QUANTITY_NOT_LOTS = "Your file gives a quantity that is not a whole number of lots, so Scope can't read this upload yet. Nothing was lost; your earlier reading still shows."  # pending D9 (TICKET-1103)
"""The signed-in not-ready page for a quantity no lot size divides."""
