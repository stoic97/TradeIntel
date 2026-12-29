"""The oracle for an option the exchange closes at expiry.

Written from definitions_v1.md section 1, "Expiry day" (signed on TICKET-1371, comments 19424
and 19446): an option the exchange closes at expiry is a trade closed on its expiry date at its
value that day: for a call, max(0, the underlying's close - strike); for a put, max(0, strike -
the underlying's close). Where the file gives a settlement price, that price is used, and if it
differs from the worked value the record notes the difference. With neither, it is left out of
figures and the page says how many. Standard library only; nothing is shared with the product.

An option is ``kind`` (CE or PE), ``strike``, ``side`` (BUY or SELL), ``qty`` (units), ``value``
(the entry, in rupees as text), ``expiry`` (a date as text), ``close`` (the underlying's close
that day, as text, or None) and ``settlement`` (the file's price per unit, as text, or None). A
bought option's result is what it is worth less what it cost; a sold option's is what it was sold
for less what it is worth.
"""

from __future__ import annotations

from fractions import Fraction


def worked_value(kind, strike, close):
    """What one unit is worth at expiry from the underlying's close, never below nothing."""
    gap = Fraction(close) - Fraction(strike) if kind == "CE" else Fraction(strike) - Fraction(close)
    return max(Fraction(0), gap)


def _plain(x):
    return str(x.numerator) if x.denominator == 1 else f"{float(x):g}"


def settle(options):
    """``gross``, ``closed``, ``left_out``, ``closed_on`` and ``differences`` (the file's price
    against the worked value, for each option where they differ)."""
    gross = Fraction(0)
    closed_on, differences = [], []
    left_out = 0
    for o in options:
        worked = (
            worked_value(o["kind"], o["strike"], o["close"]) if o["close"] is not None else None
        )
        if o["settlement"] is not None:
            price = Fraction(o["settlement"])
            if worked is not None and price != worked:
                differences.append(
                    {
                        "expiry": o["expiry"],
                        "kind": o["kind"],
                        "strike": o["strike"],
                        "file": _plain(price),
                        "worked": _plain(worked),
                    }
                )
        elif worked is not None:
            price = worked
        else:
            left_out += 1
            continue
        paid_out = price * o["qty"]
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
        "differences": differences,
    }
