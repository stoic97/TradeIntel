"""How long you held: every trade in its holding-time row, and the two median holds.

The rows and the holds are decided in one place, ``mirror.metrics.held_by_time``. This module only
lays them out for the fact page and its card: each row's bar width as a share of the largest
result, which side of zero it stands on, and the link that opens its trades. Counts and facts
only: no row is called better or worse, and nothing says how long he should hold.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from services.production.api import scope_map as S
from services.production.mirror import metrics as mx

ON_THE_DIAL = {
    "under-5-min": "Under 5 min",
    "5-to-30-min": "5 to 30 min",
    "30-min-to-2-hours": "30 min–2 hrs",
    "2-hours-to-close": "To the close",
    "overnight": "Overnight",
    "week-or-more": "Week or more",
}
"""Each row's words as chapter 2's desktop dial draws them. With seven wedges a slice is too
narrow for a row's full words beside its line ("5 to 30 minutes" overruns the ring), so the
wedge says the same row in fewer; the fact page and the list under the dial keep the full words."""


def view(ctx: dict) -> dict:
    """The page's rows, in the buckets' order, and the two median holds beside them."""
    # A hold needs both its times: a trade from a day-level file is in no row (mx.timed_trips).
    by = mx.held_by_time(mx.timed_trips(ctx["trips"]))
    largest = max((abs(r.net) for r in by.rows), default=Decimal(0)) or Decimal(1)
    rows: list[dict[str, Any]] = [
        {
            "key": r.key,
            "label": r.label,
            "trades": r.trades,
            "net": r.net,
            "rate": r.rate_percent,
            "enough": r.enough,
            "href": S.see_all_href("held", held=r.key) if r.trades else None,
            "side": None if r.net == 0 else ("gain" if r.net > 0 else "loss"),
            # a share of the track, drawn in a style attribute: a size in a tag, not a figure
            "width": f"{abs(r.net) / largest * 100:.1f}",
        }
        for r in by.rows
    ]
    busiest = max(rows, key=lambda r: r["trades"])  # max keeps the first of a tie: the shorter hold
    return {
        "held_rows": rows,
        "busiest": busiest,
        "winners_seconds": by.winners_median_seconds,
        "losers_seconds": by.losers_median_seconds,
        "minimum": mx.CLOCK_MINIMUM_TRADES,
        "untimed": mx.untimed(ctx["trips"]),
        "untimed_words": mx.untimed_words(mx.untimed(ctx["trips"])),
    }
