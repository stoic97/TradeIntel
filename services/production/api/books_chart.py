"""Scope home's "Your books" as one chart: what each book made or lost, its trades, and its win
rate beside its break-even.

Nothing is worked out here. Every figure is one a page already prints, read from where that page
reads it, so the chart and the page can never say two things about the same book and period:

* **The result** is ``formatting.printed_books``: the books as printed beside the whole record,
  the figure home's list prints. An instrument inside "Other options" is its part of that row
  (``formatting.printed_record``, or ``printed_parts`` of the row for a period that is not a
  year), so the instruments add up to the row.
* **The trades** are the verdict's own count for a book, and a count of the shown trades for an
  instrument.
* **The win rate and the break-even** are the wins-and-losses page's (``wins_gap.view``, which
  decides which books have a rate): a book is drawn with a rate when that page draws one.
* **A book with no rate is hatched** and says how many same-day trades it has against the
  ``mx.BOOK_ROW_MINIMUM`` a rate needs. "Other options" pools instruments, so it has no rate, and
  opens into the instruments, each hatched the same way.

The period is the one the report filter already chose; the trades the shown record holds are that
period's, so the chart redraws with it and no control is added here.
"""

from __future__ import annotations

from decimal import Decimal

from markupsafe import Markup

from services.production.api import charts, formatting, wins_gap
from services.production.api import scope_map as SM
from services.production.ctr.adapters import units
from services.production.mirror import metrics as mx

MINIMUM = mx.BOOK_ROW_MINIMUM
EVERY_TRADE = "risk"
"""The fact whose list is every trade on the record (the page every figure opens)."""
ALL = "all"


def _trades_href(name: str) -> str:
    """The list of every trade in a book. "Other options" pools several books and has no one name
    to filter by, so it opens by the verdict's own grouping."""
    if name == mx.OTHER_OPTIONS:
        return SM.see_all_href(EVERY_TRADE, book_group=name)
    return SM.see_all_href(EVERY_TRADE, book=name)


def _pooled_words(n: int) -> str:
    """What the pooled row opens, said on its row: "8 instruments, pooled"."""
    return f"{formatting.count(n)} {'instrument' if n == 1 else 'instruments'}, pooled"


def _why_hatched(same_day: int) -> str:
    """What a row with no win rate says: its same-day trades against the minimum a rate needs."""
    if same_day >= MINIMUM:
        return f"Hatched: fewer than {formatting.count(MINIMUM)} of its {units.noun()} won or lost."
    return (
        f"Hatched: {formatting.count(same_day)} of {formatting.count(MINIMUM)} same-day "
        f"{units.noun()} a win rate needs."
    )


def _instrument_figures(names, trips, printed, period, pooled_total) -> dict[str, Decimal]:
    """Each pooled instrument's result as printed: its part of the "Other options" row."""
    if period == ALL and all(n in printed["books"] for n in names):
        return {n: printed["books"][n] for n in names}
    if period in {t.trading_day[:4] for t in trips} and all(
        period in printed["years"].get(n, {}) for n in names
    ):
        return {n: printed["years"][n][period] for n in names}
    nets = [sum((t.net for t in trips if mx.trade_book(t) == n), Decimal(0)) for n in names]
    return dict(zip(names, formatting.printed_parts(nets, total=pooled_total), strict=True))


def _pooled_names(verdict, trips) -> list[str]:
    """The instruments "Other options" pools: every book on the record the verdict doesn't name."""
    named = {b.label for b in verdict.books}
    return sorted({mx.trade_book(t) for t in trips} - named)


def figures(ctx: dict) -> dict[str, Decimal]:
    """Each row's result and each pooled instrument's, as Scope home's chart prints them (built
    from the record context exactly as ``scope_facts.home_context`` builds the chart): the
    figure a book's list of trades totals to."""
    verdict = mx.verdict(ctx["trips"], ctx.get("chosen_book"))
    nets = formatting.printed_books(verdict, ctx["share"].total, ctx.get("record_books"))["books"]
    out = {b.label: n for b, n in zip(verdict.books, nets, strict=True)}
    if mx.OTHER_OPTIONS in out:
        trips = ctx["trips"]
        printed = ctx.get("printed_history") or formatting.printed_record(trips)
        period = ctx.get("chosen_period", ALL)
        names = _pooled_names(verdict, trips)
        out.update(_instrument_figures(names, trips, printed, period, int(out[mx.OTHER_OPTIONS])))
    return out


def build(
    verdict,
    total,
    parts,
    book_math,
    trips,
    printed=None,
    period: str = ALL,
    pooled_link: bool = False,
) -> dict | None:
    """The chart's two drawings and the words around them, or None when there is no book.
    ``pooled_link``: Scope home's chart, where the pooled row names what it opens, "8 instruments,
    pooled ›", the one way into them."""
    if not verdict.books:
        return None
    nets = formatting.printed_books(verdict, total, parts)["books"]
    printed = printed if printed is not None else formatting.printed_record(trips)
    rated = {bar["book"] for bar in wins_gap.view(book_math)["bars"]}
    math = {b.whole.label: b.whole for b in book_math}
    pooled = next(
        (n for b, n in zip(verdict.books, nets, strict=True) if b.label == mx.OTHER_OPTIONS), None
    )
    names = _pooled_names(verdict, trips) if pooled is not None else []

    held: dict[str, set[str]] = {}
    for t in trips:
        if not t.is_option:
            held.setdefault(mx.trade_book(t), set()).add(t.symbol)

    def only(label: str) -> str | None:
        """The book's one instrument, for a book of shares or futures that holds just one."""
        names = held.get(label, set())
        return next(iter(names)) if len(names) == 1 else None

    rows = []
    for book, net in zip(verdict.books, nets, strict=True):
        row = math.get(book.label)
        if book.label == mx.OTHER_OPTIONS:
            rows.append(
                charts.BookBar(
                    book.label,
                    net,
                    book.trades,
                    _trades_href(book.label),
                    None,
                    None,
                    "Hatched: pooled instruments have no win rate; open it for each.",
                    "pooled",
                    worst_day=book.worst_day,
                    worst_net=book.worst_net,
                    pooled=_pooled_words(len(names)) if pooled_link else None,
                )
            )
        elif book.label in rated and row is not None:
            rows.append(
                charts.BookBar(
                    book.label,
                    net,
                    book.trades,
                    _trades_href(book.label),
                    row.win_percent,
                    row.break_even_percent,
                    None,
                    charts.COLOURED,
                    only(book.label),
                    row.trades,  # the same-day trades the rate is over (MathRow.trades)
                    book.trades - row.trades,  # the rest were held past the day
                    worst_day=book.worst_day,
                    worst_net=book.worst_net,
                )
            )
        else:
            rows.append(
                charts.BookBar(
                    book.label,
                    net,
                    book.trades,
                    _trades_href(book.label),
                    None,
                    None,
                    _why_hatched(row.trades if row else 0),
                    "thin",
                    only(book.label),
                    held=book.trades - row.trades if row else None,
                    worst_day=book.worst_day,
                    worst_net=book.worst_net,
                )
            )

    inside = []
    if names:
        figures = _instrument_figures(names, trips, printed, period, int(pooled or 0))
        for name in names:
            row = math.get(name)
            inside.append(
                charts.BookBar(
                    name,
                    figures[name],
                    sum(1 for t in trips if mx.trade_book(t) == name),
                    _trades_href(name),
                    None,
                    None,
                    _why_hatched(row.trades if row else 0),
                    "instrument",
                )
            )
    scale = charts.books_scale([r.net for r in (*rows, *inside)])
    return {
        "chart": charts.books_chart(rows, scale, label="Each book on one scale", axis=True),
        "instruments": charts.books_chart(inside, scale, label="The instruments in Other options")
        if inside
        else Markup(""),
        "instrument_count": len(inside),
        "pooled_link": pooled_link and bool(inside),
        "opens": any(r.href for r in rows),
        "instruments_open": any(r.href for r in inside),
    }
