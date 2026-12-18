"""Numbers to carry: for each book under break-even, what the wins-and-losses page already says
it would take, in one place.

Nothing is calculated here. A book's "more per winner" is the lead line scope_facts builds from the
math row, and its "more winners in every 100" is the gap the page's own bar prints
(``wins_gap.view``); this joins the two by book and draws each against its break-even mark.

Decided here:

* **A book is on the card** only when the page has both lines for it: counted (30 or more
  same-day trades), and under break-even by the rates as the page shows them. A book at or past
  break-even, or under the minimum, has no line; with no such book the card is not drawn.
* **The order is the page's own** (the math table's), never by the size of a gap.
* **Every number opens the book's same-day trades**, the list the page's fact opens for that book.
* **No target.** The card says what the figures are and stops.
"""

from __future__ import annotations

from markupsafe import Markup

from services.production.api import charts, formatting, wins_gap
from services.production.api import scope_map as S
from services.production.api.figures import Figure

TITLE = "Numbers to carry"


def _rupees(value, opens: str) -> Markup:
    written = formatting._FIGURE_FILTERS["rupees"](
        Figure(value, "rupees", opens=opens), signed=False
    )
    return Markup('<span class="num">{}</span>').format(written)


def card(book_math: list, lead_lines: list[dict]) -> dict | None:
    """The books to carry, or None when no book is under break-even. ``lead_lines`` are the
    per-book "more per winner" rows scope_facts builds, in the page's order."""
    bars = {b["book"]: b for b in wins_gap.view(book_math)["bars"]}
    rows = {b.whole.label: b.whole for b in book_math}
    books = []
    for line in lead_lines:
        bar, row = bars.get(line["book"]), rows.get(line["book"])
        if bar is None or row is None or bar["gap"] <= 0:
            continue
        href = S.see_all_href("math", book=line["book"])
        marks = (
            (
                "Winners in every 100",
                bar["win"],
                bar["need"],
                f"{bar['win']} of 100",
                f"{bar['need']} of 100",
            ),
            (
                "Average winner",
                row.average_winner,
                row.winner_needed,
                formatting.rupees(row.average_winner, signed=False),
                formatting.rupees(row.winner_needed, signed=False),
            ),
        )
        books.append(
            {
                "book": line["book"],
                "href": href,
                "rupees": _rupees(line["more"], href) + Markup(" more per winner"),
                "winners": wins_gap.gap_words(bar["gap"], href),
                "svg": charts.carry_marks(line["book"], marks),
                "table": charts.text_table(
                    [
                        (
                            "Winners in every 100",
                            f"{bar['win']} of 100",
                            f"{bar['need']} of 100",
                        ),
                        (
                            "Average winner",
                            formatting.rupees(row.average_winner, signed=False),
                            formatting.rupees(row.winner_needed, signed=False),
                        ),
                    ],
                    ("Line", "You", "Break even"),
                    caption=f"{line['book']}: you against break-even",
                ),
            }
        )
    return {"title": TITLE, "books": books} if books else None
