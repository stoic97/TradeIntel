"""Scope home's second beat, "Where the money went": the result taken apart, on one scale.

**No new figure.** Each row is one another page already prints, read from where it reads it:

* **Before charges, Charges, Your result** are Home's Know your numbers trio
  (``home_numbers.numbers``: the result cut once, the charges cut once, and Before charges their
  sum), so Scope and Home say the same three figures to the rupee; the result is the one the
  dial's centre prints (a report on one book prints that book's part of the whole record). The
  share of a loss the charges are is Home's own (``home_numbers.strip``).
* **Held past the day, Closed the same day** are the clock screen's two sets
  (``mx.held_past_day``, ``mx.same_day_trips``), printed as parts of the result
  (``trade_list.held_parts``), so the two add up to it and each is its list's Total line.

Every row is drawn on one rupee scale from one zero line (``charts.split_bar``), so a bar reads
against every other. Where no charge is known (the sample, a file with no charges column) the
charges rows are left out and the result says it is before charges.

Each figure opens what counts it: the result and the parts their trades; Before charges and the
charges the charges page, which counts them trade by trade (a trade list totals results, not
charges).
"""

from __future__ import annotations

from decimal import Decimal

from services.production.api import charts, formatting, home_numbers
from services.production.api import scope_map as SM
from services.production.api import trade_list as TL
from services.production.ctr.adapters import units
from services.production.mirror import metrics as mx

CHARGES_PAGE = SM.fact_href("charges", lens=False)
HELD_PAGE = SM.hero_href("clock") + "#hero-overnight"


def beat(trips: list[mx.Trip], context: dict, wf, gross_only: bool) -> dict | None:
    """The beat's rows, its parts and its sting; None with no trades."""
    if not trips:
        return None
    nums = home_numbers.numbers(trips, SM.printed(context), wf, gross_only)
    # The result as the dial's centre and the headline print it (a report on one book prints
    # that book's part of the whole record), and Before charges as it plus the charges.
    net = Decimal(formatting.whole(context["share"].total))
    charges = nums["charges"]
    gross = net + charges
    charged = bool(wf.included) and bool(charges)
    rows: list[dict] = []
    if charged:
        rows.append(
            {"key": "before", "label": "Before charges", "net": gross, "href": CHARGES_PAGE}
        )
        rows.append({"key": "charges", "label": "Charges", "net": -charges, "href": CHARGES_PAGE})
    rows.append(
        {
            "key": "result",
            "label": "Your result" if charged or not gross_only else "Your result, before charges",
            "net": net,
            "href": SM.see_all_href(TL.EVERY_TRADE),
            "total": True,
        }
    )
    parts: list[dict] = []
    held, same = mx.held_past_day(trips).trips, mx.same_day_trips(trips)
    if held and same:
        printed = TL.held_parts(trips, net)
        for (_, value, label), ts in zip(TL.OVERNIGHTS, (held, same), strict=True):
            parts.append(
                {
                    "key": "held" if value == "overnight" else value,
                    "label": label,
                    "net": printed[value],
                    "href": SM.see_all_href(TL.EVERY_TRADE, overnight=value),
                    "trades": len(ts),
                    "noun": units.noun(len(ts)),
                }
            )
    every = (*rows, *parts)
    for row, bar in zip(every, charts.split_bar([r["net"] for r in every]), strict=True):
        row["bar"] = bar
    strip = home_numbers.strip(wf, gross, charges, net) if charged else None
    return {
        "rows": rows,
        "parts": parts,
        "charged": charged,
        "charges": charges,
        "gross": gross,
        "gross_size": abs(gross),  # what the sentence says the trades lost or made before charges
        "net": net,
        "share": strip["share"] if strip else None,
        "page": CHARGES_PAGE,
        "held_page": HELD_PAGE,
    }
