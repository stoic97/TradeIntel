"""How a figure is written on a page. One place, for every page.

Pages format and never compute (handoff section 8, T7): a figure is decided in
mirror/metrics.py and arrives here as a value; these filters only write it. Registered
on the app's templates once, in app.py.

Rupees are written the Indian way, ₹12,34,567, because that is how Indian brokers and
every trader's own P&L write money; a Western 1,234,567 reads as foreign and is easy
to misread by a factor of ten. A result carries its sign, +₹ or −₹ with the true minus
(U+2212), as the design kit draws it; an amount such as a budget or a price does not.

Every rupee figure is rounded once, from its exact value, to the whole rupee, half away from
zero (``to_the_rupee``): a figure exactly half way between two rupees goes to the one further
from zero, on either side of it. Counts and times are whole units cut toward zero. The tone
(loss, gain, plain) follows the figure as printed: a result printed as ₹0 is not coloured as a
loss.
"""

from __future__ import annotations

import re
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal
from zoneinfo import ZoneInfo

from services.production.api.figures import Figure, through_figure
from services.production.ctr.adapters import units
from services.production.mirror import metrics as mx

MINUS = "\u2212"
RUPEE = "\u20b9"


def to_the_rupee(value) -> int:
    """The one rounding of a printed rupee figure: once, from the exact value, to the whole
    rupee, half away from zero. +0.50 is +1, -0.50 is -1, +2.49 is +2, -2.50 is -3. A float is
    read as its written digits."""
    return int(_exact(value).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def whole(value) -> int:
    """Whole rupees as the rupee filters write them (``to_the_rupee``), for a figure built from
    written figures: a column that must add up to the total it sits beside."""
    return to_the_rupee(value)


def _exact(value) -> Decimal:
    return Decimal(str(value)) if isinstance(value, float) else Decimal(value)


def printed_parts(parts, start=0, total=None) -> list[Decimal]:
    """Parts as they are printed beside their total, so the printed parts add up to it.

    The one rule for every page that prints parts beside a total. The total is rounded once, as
    it is printed anywhere else: the running value after the parts, rounded as every rupee figure
    is (``to_the_rupee``), less the running value before them (``start``), rounded the same way.
    A page that prints its own total some other way passes it as ``total``. Each part is printed
    as its own rounding; when those do not add up to the total, the fewest parts move, a rupee
    each, toward the total: the parts whose rounding moved them furthest the other way (largest
    remainder; a tie goes to the earlier part). So a part is never more than a rupee from its own
    rounding, and one part between two printed
    values (a candle between its open and close, a drop between a high and a low) is printed as
    their difference.
    """
    exact = [_exact(p) for p in parts]
    if total is None:
        total = to_the_rupee(_exact(start) + sum(exact, Decimal(0))) - to_the_rupee(_exact(start))
    out = [Decimal(to_the_rupee(p)) for p in exact]
    short = int(total) - int(sum(out, Decimal(0)))
    if not out or not short:
        return out
    toward = 1 if short > 0 else -1
    order = sorted(range(len(out)), key=lambda i: (-(exact[i] - out[i]) * toward, i))
    for k in range(abs(short)):
        out[order[k % len(order)]] += toward
    return out


def printed_books(verdict, total=None, parts=None) -> dict:
    """A verdict's books as printed beside the whole record, and its two groups (option trades;
    stocks, ETFs and futures) as the sums of their books as printed.

    The books are the record's parts (``printed_parts``, in the verdict's order), so they add up
    to the whole record as printed; a group line is never allocated on its own, so it adds up to
    its books and the two lines still add up to the record. The verdict lists its option books
    first (``mx.verdict``), so the option group is the books up to its count of option trades.
    ``total`` is the record as the page prints it when that is not its own cut: a report filtered
    to one book prints that book's figure from ``printed_record``. ``parts`` is the rows as
    ``printed_record`` decides them when the page is a year's (``printed_year``): the rows are
    read, not allocated again.
    """
    if parts is not None:
        books = [Decimal(parts[b.label]) for b in verdict.books]
    else:
        books = printed_parts(
            [b.net for b in verdict.books], total=None if total is None else whole(total)
        )
    options, counted = Decimal(0), 0
    for book, shown in zip(verdict.books, books, strict=True):
        if counted >= verdict.options_trades:
            break
        options += shown
        counted += book.trades
    return {
        "books": books,
        "by_label": {b.label: n for b, n in zip(verdict.books, books, strict=True)},
        "options": options,
        "others": sum(books, Decimal(0)) - options,
    }


def printed_record(trips) -> dict:
    """Every book of a whole record as printed, and each book's years, decided once, here.

    The record is rounded once. Its books are its parts (``printed_books``, the rows "Your books"
    prints); a book folded into "Other options" is its part of that row; a book's years are its
    parts. Every page that prints a book or one of its years reads it from here: the All books
    row, the by-year line beside it, and a report filtered to that book over every year. So a
    book prints one figure on All books and filtered to itself, its years add up to it, and the
    books add up to their group lines and to the record.

    A year of the whole record is the sum of its books' years, so the years add up to the record
    as the books do. Returns ``{"books": {book: figure}, "years": {book: {year: figure}},
    "record_years": {year: figure}}``, each book named as ``mx.trade_book`` names it, plus "Other
    options" when the record has that row. A year is the calendar year of the day a trade counts
    on, as the report filter's year is.
    """
    shown = printed_books(mx.verdict(trips))["by_label"]
    figures = dict(shown)
    folded: dict[str, Decimal] = {}
    for t in trips:
        book = mx.trade_book(t)
        if book not in shown:
            folded[book] = folded.get(book, Decimal(0)) + t.net
    if folded:
        names = sorted(folded)
        parts = printed_parts([folded[b] for b in names], total=shown[mx.OTHER_OPTIONS])
        figures.update(zip(names, parts, strict=True))
    nets: dict[str, dict[str, Decimal]] = {}
    for t in trips:
        mine = nets.setdefault(mx.trade_book(t), {})
        mine[t.trading_day[:4]] = mine.get(t.trading_day[:4], Decimal(0)) + t.net
    years = {}
    for book, mine in nets.items():
        order = sorted(mine)
        parts = printed_parts([mine[y] for y in order], total=figures[book])
        years[book] = dict(zip(order, parts, strict=True))
    record_years: dict[str, Decimal] = {}
    for mine in years.values():
        for year, figure in mine.items():
            record_years[year] = record_years.get(year, Decimal(0)) + figure
    return {"books": figures, "years": years, "record_years": record_years}


def printed_year(trips, year: str, book: str | None = None) -> tuple[Decimal, dict[str, Decimal]]:
    """One year of the record, or of one book, as printed: read from ``printed_record``, not
    rounded again. Returns the year's figure and its rows as the year's verdict names them.

    A book's year is its part of the book (the by-year line); a year with no book is its books'
    years added up; a book folded into "Other options" in that year's verdict is its part of that
    row, so the rows add up to the year and the year's two groups add up to the rows.
    """
    years = printed_record(trips)["years"]
    mine = [
        t for t in trips if t.trading_day[:4] == year and (book is None or mx.trade_book(t) == book)
    ]
    labels = {b.label for b in mx.verdict(mine, book).books}
    rows: dict[str, Decimal] = {}
    for name in sorted({mx.trade_book(t) for t in mine}):
        label = name if name in labels else mx.OTHER_OPTIONS
        rows[label] = rows.get(label, Decimal(0)) + years[name][year]
    return sum(rows.values(), Decimal(0)), rows


def _whole(value) -> int:
    """Whole units of a count or a time, cut toward zero. Floats go through str so 0.1 stays
    0.1. A rupee figure is rounded by ``to_the_rupee`` instead."""
    if isinstance(value, float):
        value = Decimal(str(value))
    return int(value)


def indian_grouping(n: int) -> str:
    """12,34,567: the last three digits, then pairs. The sign is the caller's."""
    digits = str(abs(n))
    head, tail = digits[:-3], digits[-3:]
    groups: list[str] = []
    while head:
        groups.insert(0, head[-2:])
        head = head[:-2]
    return ",".join([*groups, tail])


def rupees(value, signed: bool = True, exact: bool = False) -> str:
    """−₹12,345 / +₹12,345 / ₹0; with signed=False an amount, ₹12,345, has no plus.

    exact=True keeps the paise metrics decided (an average, −₹911.76) rather than
    rounding to whole rupees: a figure with paise is a different figure without them.
    """
    n = int(_exact(value)) if exact else to_the_rupee(value)
    written = RUPEE + indian_grouping(n)
    if exact:
        fraction = str(abs(Decimal(str(value)))).partition(".")[2]
        written += f".{fraction}" if fraction else ""
        if n == 0 and Decimal(str(value)) < 0:
            return MINUS + written
    if n < 0:
        return MINUS + written
    if n > 0 and signed:
        return "+" + written
    return written


def nearest_rupee(value) -> Decimal:
    """An approximate figure to the nearest whole rupee: what "about ₹X" prints, rounded as
    every rupee figure is (``to_the_rupee``). About 33.99 is 34."""
    return Decimal(to_the_rupee(value))


def rupees_on_a_trade(value) -> str:
    """As rupees, but a real amount under a rupee keeps its paise.

    On one trade, a win of 96 paise cut to ₹0 reads as a winner that made nothing. Totals
    and averages keep the whole rupee.
    """
    paise = Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if to_the_rupee(value) != 0 or not paise:
        return rupees(value)
    return f"{MINUS if paise < 0 else '+'}{RUPEE}{abs(paise)}"


def tone(value) -> str:
    """The kit's class suffix for a signed rupee figure: num--loss, num--gain, num--plain."""
    n = to_the_rupee(value)
    return "loss" if n < 0 else "gain" if n > 0 else "plain"


def figure_whole(value, written=None):
    """A signed rupee figure in a sentence, as one unit its sign is never parted from: the
    non-breaking figure a Journal's net is written as, a .num span toned by the figure, which
    app.css keeps on one line. A browser may break a line between the minus and the rupee sign,
    and on a narrow phone it does. ``written`` is the figure as a page already writes it (a link
    to its trades); left out, the rupees filter writes it."""
    from markupsafe import Markup

    if written is None:
        written = _FIGURE_FILTERS["rupees"](Figure(value, "rupees"))
    return Markup('<span class="num num--{}">{}</span>').format(tone(value), written)


_SIGNED_RUPEES = re.compile(f"[{MINUS}+]{RUPEE}[\\d,]+(?:\\.\\d+)?")


def figures_whole(sentence):
    """A sentence whose words carry signed rupee figures, as rupees() wrote them, with each one
    written through figure_whole: the words are the sentence's own, escaped; markup it already
    has is kept, and a figure is looked for in its text, never inside a tag."""
    from markupsafe import Markup, escape

    def whole_one(m: re.Match) -> str:
        written = m.group(0)
        value = Decimal(written.replace(RUPEE, "").replace(",", "").replace(MINUS, "-"))
        return str(figure_whole(value, written))

    parts = re.split(r"(<[^>]*>)", str(escape(sentence)))
    return Markup(
        "".join(p if p.startswith("<") else _SIGNED_RUPEES.sub(whole_one, p) for p in parts)
    )


def count(value) -> str:
    """A count of trades, days or rows, grouped like money."""
    return indian_grouping(_whole(value))


def worst_count(n: int) -> str:
    """The worst days counted, as the report says it: "five" at five, the counted figure below.

    One place decides these words. The macro of the same name in _components.html says it with
    a Figure beside it; the Journal flag, the upload row and the reveal say it from here."""
    return "five" if n == 5 else count(n)


def worst_days_noun(n: int) -> str:
    """What the counted days are called. Under five they are every day he has, so they are
    trading days: "worst" would say there are better ones (D9)."""
    if n >= 5:
        return "worst days"
    return "trading day" if n == 1 else "trading days"


def worst_days(n: int) -> str:
    """ "five worst days", "2 trading days" or "only trading day", to follow "your"."""
    return f"{'only' if n == 1 else worst_count(n)} {worst_days_noun(n)}"


def held_not_counted(n: int) -> str:
    """What follows the number of positions held past the day, where a figure leaves them out."""
    if n == 1:
        return "position held past the day is not counted here."
    return "positions held past the day are not counted here."


def minutes(seconds) -> str:
    """Whole minutes from seconds, cut as the templates' (seconds / 60)|int cut them."""
    return count(_whole(Decimal(str(seconds)) / 60))


def minutes_seconds(seconds: int) -> str:
    """A gap between two trades: 1:30, 0:12. Minutes are not carried into hours."""
    whole_minutes, rest = divmod(int(seconds), 60)
    return f"{whole_minutes}:{rest:02d}"


SECONDS_A_DAY = 24 * 60 * 60
DAYS_A_MONTH = 30


def _units(n: int, unit: str) -> str:
    return f"{count(n)} {unit}{'' if n == 1 else 's'}"


def hold(seconds) -> str:
    """How long a position was open, the one way every page writes it (TICKET-818).

    Under a day it is whole minutes, as a day trader counts them: 375 min. From a day it is
    days, and from 30 days months and days: 29 days, 1 month, 13 months 10 days. A month is
    30 days, so the same seconds read the same whichever dates they fell on, and each unit
    is cut down as every figure here is: a hold of 1 day 23 hours is 1 day.
    """
    whole_days = _whole(Decimal(str(seconds)) / SECONDS_A_DAY)
    if whole_days < 1:
        return f"{minutes(seconds)} min"
    months, days = divmod(whole_days, DAYS_A_MONTH)
    parts = ([_units(months, "month")] if months else []) + ([_units(days, "day")] if days else [])
    return " ".join(parts)


def lots(value) -> str:
    """Average lots to one decimal, as the Journal says them: 1.7, not 1.667."""
    return str(Decimal(str(value)).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))


def usual_size(value) -> str:
    """A usual size in lots, as every page writes it: half up to one decimal, and a whole
    result whole. A usual of 1.25 is 1.3, of 1 is 1. Home, Your process and both Journal
    sentences write it here, so one usual can't print as two figures."""
    cut = Decimal(str(value)).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
    return str(cut.to_integral_value()) if cut == cut.to_integral_value() else str(cut)


def price(value) -> str:
    """A traded price with its paise, as the broker's file writes it: 2,345.50. Not rupees
    with a sign: a price is an amount, and the paise are the point of it."""
    cut = Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    whole, _, paise = f"{abs(cut):f}".partition(".")
    return f"{indian_grouping(int(whole))}.{paise}"


def _rate_exact(rate) -> Decimal:
    """The exact rate a rate was worked from (``mx.Rate``), or the rate itself."""
    exact = getattr(rate, "exact", None)
    return exact if exact is not None else _exact(rate)


def rate_whole(rate) -> int:
    """A rate as a whole number, rounded once from its exact value, half away from zero: 35.48
    is 35, though it is 35.5 to one decimal."""
    return int(_rate_exact(rate).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def out_of_a_hundred(rate) -> str:
    """A rate as a count: 45.8 is "46 of 100". Rounded once, from the exact rate, half away
    from zero (``rate_whole``)."""
    return f"{rate_whole(rate)} of 100"


def out_of_a_hundred_beside(rate, other) -> str:
    """A rate with the rate it is read against: a win rate and its break-even. Two that print
    the same whole number although they differ would read as equal, so that tie, decided by
    what is printed, shows one decimal on both ("45.0 of 100", "45.3 of 100"), each rounded
    once from its exact rate. Two the same to one decimal gain nothing from it and stay whole,
    as does everything else: written as out_of_a_hundred writes it."""
    other = getattr(other, "value", other)
    if (
        other is not None
        and out_of_a_hundred(rate) == out_of_a_hundred(other)
        and Decimal(str(rate)) != Decimal(str(other))
    ):
        tenth = _rate_exact(rate).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
        return f"{tenth} of 100"
    return out_of_a_hundred(rate)


def signed_percent(value) -> str:
    """A result against what was paid, to one decimal, signed as a result is: +3.9%, −4.5%."""
    cut = Decimal(str(value)).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
    if not cut:
        return "0.0%"
    return f"{MINUS if cut < 0 else '+'}{abs(cut)}%"


def time_of_day(when) -> str:
    """A clock time as a sentence says it: 9:17 am, 2:51 pm, 12:05 pm."""
    return f"{when.hour % 12 or 12}:{when.minute:02d} {'am' if when.hour < 12 else 'pm'}"


def minutes_in_words(seconds: int, *, about: bool = True) -> str:
    """A hold in a sentence, to the nearest minute: about 3 minutes. Never about 0 minutes."""
    if seconds < 30:
        return "under a minute"
    whole = (seconds + 30) // 60
    words = f"{count(whole)} {'minute' if whole == 1 else 'minutes'}"
    return f"about {words}" if about else words


MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def day(iso_date: str) -> str:
    """A trading day with its year, 2026-09-07 is 07 Sep 2026. The kit writes 07 Sep, but
    a history can span years and the day alone leaves him guessing which (TICKET-808)."""
    year, month, dom = iso_date.split("-")
    return f"{dom} {MONTHS[int(month) - 1]} {year}"


TRADER_ZONE = ZoneInfo("Asia/Kolkata")
"""Where every trader is. The database keeps instants in UTC (db.types.AwareDateTime)."""


def local_day(at: datetime) -> str:
    """The day an instant fell on in India, as day() writes it (TICKET-862).

    A row's own timestamp - when a file was read, a consent given, a number declared - is
    stored in UTC, and anything after 18:30 UTC is already the next day for the trader.
    Rendering it as stored dated it by the server's day, a day out from the trades on the
    same page. A naive value is refused, as the database refuses one (ctr_v1 4.3).
    """
    if at.tzinfo is None or at.utcoffset() is None:
        raise ValueError("a timestamp must carry its zone to be dated")
    return day(at.astimezone(TRADER_ZONE).date().isoformat())


def book_in_a_sentence(book: str) -> str:
    """A trade_book name inside a sentence: "were crude options", "were NIFTY options"."""
    return book[0].lower() + book[1:] if book[1:2].islower() else book


_FIGURE_FILTERS = {
    write.__name__: through_figure(write)
    for write in (
        rupees_on_a_trade,
        rupees,
        count,
        minutes,
        hold,
        lots,
        usual_size,
        price,
        signed_percent,
        out_of_a_hundred,
        out_of_a_hundred_beside,
    )
}
"""One of each, so every environment holds the same filter."""


def day_link(iso_date: str):
    """A trading day as day() writes it, opening that day: its trades and its journal
    (TICKET-905)."""
    from markupsafe import Markup

    return Markup('<a class="figure-link" href="/mirror/day/{}">{}</a>').format(
        iso_date, day(iso_date)
    )


def identifier(value):
    """An identifier a trader may quote back - a version hash, an adapter name - written as text,
    never as a figure. A short git hash is all digits about one time in 27 (6145022, noqa: figure),
    and as a
    bare value it would read, and be checked, as a number (TICKET-952)."""
    from services.production.api.figures import Written

    return Written(value)


def opens(value):
    """A figure as a link to its trades when it has any, else its plain text (figures.opened)."""
    from services.production.api.figures import as_text

    return as_text(value)


def register(env) -> None:
    """Make the filters available to every template the app renders. A figure goes through the
    same filter as a plain value, so writing one changes nothing on the page."""
    from services.production.api.figures import tap_target, unlinked

    env.filters.update(
        tone=tone,
        day=day,
        local_day=local_day,
        book_in_a_sentence=book_in_a_sentence,
        day_link=day_link,
        opens=opens,
        unlinked=unlinked,
        tap_target=tap_target,
        identifier=identifier,
        figure_whole=figure_whole,
        **_FIGURE_FILTERS,
    )
    from services.production.api import charges_words

    env.globals["Figure"] = Figure
    # A count's noun is its record's unit (ctr.adapters.units): "trades" or "contract-days".
    env.globals["unit_noun"] = units.noun
    env.globals["charges_words"] = charges_words
    env.globals["worst_count_text"] = worst_count
    env.globals["worst_days_noun"] = worst_days_noun
    env.globals["held_not_counted"] = held_not_counted
    env.globals["printed_parts"] = printed_parts
    env.globals["printed_books"] = printed_books
