"""Three labels on a book's clock, one per hour at most, in P&L attribution terms.

The founder ruled the labels in on 18 Dec and renamed them to desk terms on 19 Dec. The words
are D9-signed on the tickets, and the never-use guard allows them by name at the clock's
hour rows only (``tests/helpers/no_claims.py``). Each label names one hour the page already
prints, and the page sets it inside that hour's link, so it opens the trades behind it. No sentence
comes with a label, and none names a cause or gives advice.

Only hours with the clock's own minimum of same-day trades are labelled
(``metrics.CLOCK_MINIMUM_TRADES``):

- "Largest detractor": the counted hour with the largest net loss.
- "Detractor": every other counted hour whose net is below zero.
- "Top contributor": the counted hour with the largest net gain.

Two hours of the same size: the one with more trades, then the earlier hour. An hour at exactly
zero is neither.
"""

from __future__ import annotations

from services.production.mirror import metrics as mx

LARGEST_DETRACTOR = "Largest detractor"
DETRACTOR = "Detractor"
TOP_CONTRIBUTOR = "Top contributor"
MINIMUM = mx.CLOCK_MINIMUM_TRADES


def hour_labels(hours: list[mx.ClockHour], minimum: int = MINIMUM) -> dict[int, str]:
    """Each labelled hour of one book's clock, by the hour, with its label."""
    counted = [h for h in hours if h.trips >= minimum]
    losses = [h for h in counted if h.net < 0]
    gains = [h for h in counted if h.net > 0]
    labels: dict[int, str] = {}
    if losses:
        largest = min(losses, key=lambda h: (h.net, -h.trips, h.hour))
        labels[largest.hour] = LARGEST_DETRACTOR
        for h in losses:
            if h.hour != largest.hour:
                labels[h.hour] = DETRACTOR
    if gains:
        top = max(gains, key=lambda h: (h.net, h.trips, -h.hour))
        labels[top.hour] = TOP_CONTRIBUTOR
    return labels
