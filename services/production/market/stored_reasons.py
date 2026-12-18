"""The words the bar-figure job stores as a trade's reason when it has no figure.

Kept apart from the job so a page can tell its reasons apart without importing the job: pages
read stored figures only. The job writes these; the pages that read its rows say them.
"""

from __future__ import annotations

NO_DIRECTION = "no single direction: its legs pull both ways"
NO_SERIES = "no market data for this underlying"
WAITING_FOR_DAY = "waiting for this day's data"
NO_DAY = "the broker has no bars for this day"
NO_ENTRY_BAR = "no bar at the minute he clicked"

NO_PRICES = frozenset({NO_SERIES, NO_DAY, NO_ENTRY_BAR})
"""The reasons that mean there were no minute prices for the trade. Waiting for a day's data,
no single direction and the contract month are other reasons, said as themselves."""
