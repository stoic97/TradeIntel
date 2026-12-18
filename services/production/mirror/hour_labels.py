"""Three labels on a book's clock, one per hour at most: the founder's ruling of 18 Dec.

The words are D9-signed on the ticket, and the never-use guard allows them by name at the clock's
hour rows only (``tests/helpers/no_claims.py``). Each label names one hour the page already
prints, and the page sets it inside that hour's link, so it opens the trades behind it. No sentence
comes with a label, and none names a cause or gives advice.

Only hours with the clock's own minimum of same-day trades are labelled
(``metrics.CLOCK_MINIMUM_TRADES``):

- "Biggest leak": the counted hour with the largest net loss.
- "Drain": every other counted hour whose net is below zero.
- "Your best window": the counted hour with the largest net gain.

Two hours of the same size: the one with more trades, then the earlier hour. An hour at exactly
zero is neither.
"""

from __future__ import annotations

from services.production.mirror import metrics as mx

BIGGEST_LEAK = "Biggest leak"
DRAIN = "Drain"
BEST_WINDOW = "Your best window"
MINIMUM = mx.CLOCK_MINIMUM_TRADES


def hour_labels(hours: list[mx.ClockHour], minimum: int = MINIMUM) -> dict[int, str]:
    """Each labelled hour of one book's clock, by the hour, with its label."""
    counted = [h for h in hours if h.trips >= minimum]
    losses = [h for h in counted if h.net < 0]
    gains = [h for h in counted if h.net > 0]
    labels: dict[int, str] = {}
    if losses:
        leak = min(losses, key=lambda h: (h.net, -h.trips, h.hour))
        labels[leak.hour] = BIGGEST_LEAK
        for h in losses:
            if h.hour != leak.hour:
                labels[h.hour] = DRAIN
    if gains:
        best = max(gains, key=lambda h: (h.net, h.trips, -h.hour))
        labels[best.hour] = BEST_WINDOW
    return labels
