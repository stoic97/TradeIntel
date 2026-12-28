"""The oracle for an option the exchange closes at expiry.

Written from definitions_v1.md section 1, "Expiry day" (signed on TICKET-1371, comment 19424):
an option the exchange closes at expiry is a trade closed on its expiry date, at the settlement
price the file gives. With no settlement price in the file, it is left out of figures and the page
says how many. Standard library only; nothing is shared with the product.

An option is ``side`` (BUY or SELL), ``qty`` (units), ``value`` (the entry, in rupees as text),
``expiry`` (a date as text) and ``settlement`` (a price per unit as text, or None when the file
gives none). A bought option's result is what it settles for less what it cost; a sold option's
is what it was sold for less what it settles for.
"""

from __future__ import annotations

from fractions import Fraction


def settle(options):
    """``{"gross": "x.xx", "closed": n, "left_out": n, "closed_on": [dates]}``."""
    gross = Fraction(0)
    closed_on = []
    left_out = 0
    for o in options:
        if o["settlement"] is None:
            left_out += 1
            continue
        paid_out = Fraction(o["settlement"]) * o["qty"]
        entry = Fraction(o["value"])
        gross += paid_out - entry if o["side"] == "BUY" else entry - paid_out
        closed_on.append(o["expiry"])
    cents = gross * 100
    whole = int(abs(cents) + Fraction(1, 2))  # half away from zero (definitions 1, rounding)
    paisa = whole if gross >= 0 else -whole
    sign = "-" if paisa < 0 else ""
    return {
        "gross": f"{sign}{abs(paisa) // 100}.{abs(paisa) % 100:02d}",
        "closed": len(closed_on),
        "left_out": left_out,
        "closed_on": sorted(closed_on),
    }
