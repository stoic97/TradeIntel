"""Year and book filters on the report (TICKET-904).

A trader reading today's report should see the book he trades now, not the one he has
mostly left. So the report answers for a chosen period and book: **All, each year his file
holds, or Since your last upload**, and **every book, or one.**

**One filter, applied once, where the record is loaded** (``routes_mirror.load_record``).
Every page then reads the same filtered trades, and every figure is computed from them by
the same code as always: filtering chooses the trades, it never computes a figure a second
way. Each fact's minimum is applied to the filtered trades, so one year of one book that
is too thin shows its "not enough" state rather than a thinner number.

**Decided here, and written in the PR:**

* **A year is a calendar year, of the day the trade opened**, in India time (``trading_day``).
  A trade opened on 31 December and closed in January counts in December's year.
* **Since your last upload** is the days the latest upload added: its day versions marked
  new. It is offered only when there was an upload before it.
* **The report and its dial follow the filter; Home does not.** Home is the door to the
  whole record and says the whole record; the report says, in words, what it is filtered to.
* **An empty combination is shown, not hidden**, with a way back to everything: hiding it
  would read as a book gone missing.

**It survives a page move.** The choice is kept in a cookie, set by ``/mirror/filter`` and
read on every report page, so links stay as they are and nothing resets on the way from a
chapter to a fact. The cookie holds the choice and nothing else; nothing is stored on the
server. The sample (``/sample``) is never filtered.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from urllib.parse import urlencode

from services.production.api import formatting
from services.production.mirror import metrics as mx

COOKIE = "scope_filter"
ALL = "all"
SINCE = "since-upload"
SINCE_WORDS = "Since your last upload"


@dataclass(frozen=True)
class ReportFilter:
    period: str = ALL  # ALL, a year such as "2026", or SINCE
    book: str | None = None  # a book as the report names it, e.g. "Crude options"

    @property
    def active(self) -> bool:
        return self.period != ALL or self.book is not None

    def encode(self) -> str:
        return f"{self.period}|{self.book or ''}"


def decode(raw: str | None) -> ReportFilter:
    if not raw or "|" not in raw:
        return ReportFilter()
    period, _, book = raw.partition("|")
    return ReportFilter(period or ALL, book or None)


def years(trips: list[mx.Trip]) -> list[str]:
    return sorted({t.trading_day[:4] for t in trips})


def books(trips: list[mx.Trip]) -> list[str]:
    return sorted({mx.trade_book(t) for t in trips})


def valid(f: ReportFilter, trips: list[mx.Trip], new_days: set[str] | None) -> ReportFilter:
    """The filter, with anything his file doesn't hold dropped back to All."""
    period = f.period
    if period not in (ALL, SINCE, *years(trips)) or (period == SINCE and not new_days):
        period = ALL
    book = f.book if f.book in books(trips) else None
    return ReportFilter(period, book)


def apply(trips: list[mx.Trip], f: ReportFilter, new_days: set[str] | None) -> list[mx.Trip]:
    """The trades the report reads under this filter. Selection only; nothing is computed."""
    out = trips
    if f.period == SINCE:
        out = [t for t in out if t.trading_day in (new_days or set())]
    elif f.period != ALL:
        out = [t for t in out if t.trading_day.startswith(f.period)]
    if f.book is not None:
        out = [t for t in out if mx.trade_book(t) == f.book]
    return out


def words(f: ReportFilter) -> str | None:
    """What a filtered page says it is filtered to, so no figure reads as the whole record."""
    if not f.active:
        return None
    period = {ALL: None, SINCE: "your trades since your last upload"}.get(
        f.period, f"{f.period} only"
    )
    if f.book and period:
        return (
            f"Showing {period}, in {f.book}."  # the book as the report names it: NIFTY, not nifty
        )
    if f.book:
        return f"Showing {f.book} only."
    return f"Showing {period}."


def dropped(asked: ReportFilter, f: ReportFilter, earlier: bool = True) -> str | None:
    """What the page says when the filter it was given can't apply and fell back to All, so a
    whole record is never read as the choice he made. ``earlier``: an upload came before this
    one; with none there is no "last upload" to have added nothing."""
    if asked.period == SINCE and f.period != SINCE and not earlier:
        if f.book:
            return f"There is no upload before this one, so this shows every day in {f.book}."
        return "There is no upload before this one, so this shows everything."
    if asked.period == SINCE and f.period != SINCE:
        if f.book:  # the book stays chosen, so the page is that book's every day, not everything
            return f"Your last upload added no new days, so this shows every day in {f.book}."
        return "Your last upload added no new days, so this shows everything."
    if asked.period not in (ALL, SINCE) and f.period == ALL:
        return "That year isn't in this file, so this shows every year."
    if asked.book and f.book is None:
        return "That book isn't in this file, so this shows every book."
    return None


def list_address(path: str, query: Mapping[str, str], keep_book: bool) -> str:
    """A trades list's own address with its filters, to come back to from the bar: its page
    number dropped, as any change of filter starts the list again, and its book dropped unless
    ``keep_book``."""
    kept = [(k, v) for k, v in query.items() if k != "page" and (keep_book or k != "book")]
    return path + ("?" + urlencode(kept) if kept else "")


def bar(
    f: ReportFilter,
    trips: list[mx.Trip],
    new_days: set[str] | None,
    here: str,
    asked: ReportFilter | None = None,
    earlier: bool = True,
    listed: Mapping[str, str] | None = None,
    list_book: str | None = None,
) -> dict:
    """What the filter bar draws: each period and book with the address that chooses it.

    Each book choice carries ``trades``: how many trades the report reads for that book under
    the period chosen, counted from ``apply`` itself so the chip and the report can never read
    different trades. A thin book shows its count too, so he sees why its pages say "not
    enough" before he taps.

    On a trades list, ``listed`` is the list's own query and ``list_book`` the book its Book
    dropdown shows. With no book chosen here the bar names the list's book, so the page never
    shows two books; which trades are read is unchanged. Each link comes back to the list with
    its other filters: a book, All books or Show everything drops the list's book, since the
    bar's choice is then the book; a period keeps it."""
    shown = ReportFilter(f.period, f.book or list_book)

    def counted(book: str | None) -> int:
        return len(apply(trips, ReportFilter(f.period, book), new_days))

    def href(period: str, book: str | None, keep_list_book: bool = False) -> str:
        back = here if listed is None else list_address(here, listed, keep_list_book)
        return "/mirror/filter?" + urlencode({"period": period, "book": book or "", "next": back})

    periods = [(ALL, "All"), *((y, y) for y in years(trips))]
    if new_days is not None:
        periods.append((SINCE, SINCE_WORDS))
    return {
        "periods": [
            {"label": label, "href": href(p, f.book, keep_list_book=True), "current": p == f.period}
            for p, label in periods
        ],
        "books": [
            {
                "label": "All books",
                "href": href(f.period, None),
                "current": shown.book is None,
                "trades": counted(None),
            },
            *(
                {
                    "label": b,
                    "href": href(f.period, b),
                    "current": b == shown.book,
                    "trades": counted(b),
                }
                for b in books(trips)
            ),
        ],
        "words": words(shown),
        "dropped": dropped(asked, f, earlier) if asked is not None else None,
        "current": " · ".join(
            [next(label for p, label in periods if p == f.period), shown.book or "All books"]
        ),
        "clear_href": href(ALL, None)
        if shown.active
        else None,  # not "clear": Jinja would read the dict's own .clear method
    }


def by_year(trips: list[mx.Trip]) -> dict[str, list[dict]]:
    """Each book's result in each year of his file: the same sum the books' rows make (the net
    of its trades), year by year, to answer "is it still happening?". Whole history, whatever
    the filter, because it is the view across time. A year with no trades in a book says so.
    ``shown`` is the year as printed: its part of the book as printed
    (``formatting.printed_record``), so the line adds up to the book's row on All books and
    filtered to the book."""
    from decimal import Decimal

    printed = formatting.printed_record(trips)["years"]
    out: dict[str, list[dict]] = {}
    for book in books(trips):
        mine = [t for t in trips if mx.trade_book(t) == book]
        out[book] = [
            {
                "year": y,
                "trades": sum(1 for t in mine if t.trading_day.startswith(y)),
                "net": sum((t.net for t in mine if t.trading_day.startswith(y)), Decimal(0)),
                "shown": printed[book].get(y, Decimal(0)),
            }
            for y in years(trips)
        ]
    return out


def printed_total(trips: list[mx.Trip], f: ReportFilter):
    """What the report prints as its result under this filter, when that is not the filtered
    trades' own cut. It is decided once, in ``formatting.printed_record``: one book over every
    year is that book's figure; a year with a book is that book's by-year line; a year with no
    book is its books' years added up. Since your last upload is not a year and is rounded as
    the trades it holds: None."""
    if f.period == SINCE or (f.period == ALL and f.book is None):
        return None
    if f.period == ALL:
        return formatting.printed_record(trips)["books"][f.book]
    return formatting.printed_year(trips, f.period, f.book)[0]


def printed_rows(trips: list[mx.Trip], f: ReportFilter):
    """The rows of a year's page as ``printed_record`` decides them, or None for any other
    filter, whose rows are allocated on the total above."""
    if f.period in (ALL, SINCE):
        return None
    return formatting.printed_year(trips, f.period, f.book)[1]
