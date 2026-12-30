"""The trades behind a fact, on a page of their own, with filters (TICKET-822).

A fact page with a long list links here (scope_map.see_all_href). Every trade behind the
fact is on this page until a filter narrows it: the handoff's "every trade, never a sample"
holds through the link, and a filter is the trader's own choice. Which trades are behind a
fact is still scope_map's to say, and the groups still come from there.

The same six filters are on every list, so a link from any fact can pick any of them: the
review asked for book, winners and losers, entry price and days to expiry on strike rate
(section 7), book and hour on the clock (section 8), and book and year on chapter 3 (section
16). A filter this history gives no choice on is left off. A value that is not on offer is
ignored, as a stale link should be, rather than refused.

The price bands and expiry buckets describe a list. They are not findings, and no band is
marked out. Premium is not used as R here or anywhere (section 12).
"""

from __future__ import annotations

import math
import re
from collections import Counter
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from functools import lru_cache
from typing import Any, cast
from urllib.parse import urlencode

from services.production.api import books_chart as BK
from services.production.api import formatting
from services.production.api import leg_groups as LG
from services.production.api import scope_map as S
from services.production.api.figures import Figure
from services.production.ctr.adapters import units
from services.production.ctr.profiles import registry as profiles
from services.production.mirror import loader
from services.production.mirror import metrics as mx

FACTS_WITH_TRADES = frozenset(S.FACTS) - {"unread", "not-told"}

PRICE_BANDS = (
    ("under-50", "Under ₹50", Decimal(0), Decimal(50)),
    ("50-100", "₹50–100", Decimal(50), Decimal(100)),
    ("100-150", "₹100–150", Decimal(100), Decimal(150)),
    ("150-250", "₹150–250", Decimal(150), Decimal(250)),
    ("250-plus", "₹250 and over", Decimal(250), None),
)
"""The price an option was opened at, bought or sold. Below the top of a band, from its bottom."""

EXPIRY_BUCKETS = (
    ("expiry-day", "Expiry day", 0, 0),
    ("1-3", "1–3 days", 1, 3),
    ("4-7", "4–7 days", 4, 7),
    ("8-plus", "8 days or more", 8, None),
)
"""Calendar days from the day a trade was opened to its contract's expiry."""

RESULTS = (
    ("winners", "Winners", "is_win"),
    ("losers", "Losers", "is_loss"),
    ("level", "Finished level", "is_scratch"),
)

Choice = tuple[object, str, str]  # how it sorts, its value in the URL, what the trader reads


def _book(t: mx.Trip, _expiries: dict) -> Choice:
    book = mx.trade_book(t)
    return book, book, book


def _result(t: mx.Trip, _expiries: dict) -> Choice | None:
    for place, (value, label, flag) in enumerate(RESULTS):
        if getattr(t, flag):
            return place, value, label
    return None


def _price(t: mx.Trip, _expiries: dict) -> Choice | None:
    """One option's opening price. A share's price is another scale; a spread has no one price."""
    if not t.is_option or len(t.lines) != 1 or t.lines[0].entry_price is None:
        return None
    opened_at = t.lines[0].entry_price
    for place, (value, label, low, high) in enumerate(PRICE_BANDS):
        if opened_at >= low and (high is None or opened_at < high):
            return place, value, label
    return None


def _days_to_expiry(t: mx.Trip, expiries: dict) -> int | None:
    """A position is read by its first leg, the one opened first."""
    if not t.is_option or not t.lines:
        return None
    expiry: date | None = expiries.get(loader.expiry_key(t.lines[0]))
    return None if expiry is None else (expiry - date.fromisoformat(t.trading_day)).days


def _expiry(t: mx.Trip, expiries: dict) -> Choice | None:
    days = _days_to_expiry(t, expiries)
    if days is None:
        return None
    for place, (value, label, low, high) in enumerate(EXPIRY_BUCKETS):
        if days >= low and (high is None or days <= high):
            return place, value, label
    return None


def _hour(t: mx.Trip, _expiries: dict) -> Choice | None:
    if not mx.has_times(t):
        return None  # a day-level file's trade has its day and no hour
    hour = t.entry_ts.hour
    return hour, str(hour), f"{hour:02d}:00"


WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")

LEFT_BUCKETS = (
    ("expiry-day", "Expiry day", None, 0),
    ("1", "1 day left", 1, 1),
    ("2-6", "2–6 days left", 2, 6),
    ("7-plus", "7+ days left", 7, None),
)
"""Calendar days from the day a trade was closed to its contract's expiry (TICKET-988). Not the
days-to-expiry filter above, which counts from the day it was opened."""


def days_left(t: mx.Trip, expiries: dict) -> int | None:
    """Days from the close to the contract's expiry, read by the first leg; None with no expiry."""
    if not t.lines:
        return None
    expiry: date | None = expiries.get(loader.expiry_key(t.lines[0]))
    return None if expiry is None else (expiry - t.exit_ts.date()).days


def left_bucket(t: mx.Trip, expiries: dict) -> Choice | None:
    days = days_left(t, expiries)
    if days is None:
        return None
    for place, (value, label, low, high) in enumerate(LEFT_BUCKETS):
        if (low is None or days >= low) and (high is None or days <= high):
            return place, value, label
    return None


def opened_on(t: mx.Trip, _expiries: dict) -> Choice:
    """The weekday he opened it, in the instrument's zone: the decision's day (TICKET-994)."""
    day = t.entry_ts.weekday()
    return day, WEEKDAYS[day].lower(), WEEKDAYS[day]


EXPIRY_DAYS = ((0, "expiry", "Expiry day"), (1, "other", "Other days"))
"""TICKET-994's chips: an option opened on its own contract's expiry, or any other day it was
opened on. What _days_to_expiry can't read (shares, futures, an unread expiry) is in neither."""


def expiry_day_or_not(t: mx.Trip, expiries: dict) -> Choice | None:
    days = _days_to_expiry(t, expiries)
    if days is None:
        return None
    return EXPIRY_DAYS[0] if days == 0 else EXPIRY_DAYS[1]


def expiry_of(t: mx.Trip, expiries: dict) -> date | None:
    """His contract's expiry, read by the first leg as every expiry filter here reads it; None for
    shares, or a contract whose expiry the record can't tell (TICKET-822)."""
    if not t.lines:
        return None
    return expiries.get(loader.expiry_key(t.lines[0]))


def expired_on(t: mx.Trip, expiries: dict) -> Choice | None:
    """The date his contract expired: Your calendar's expiry days open their trades with it."""
    expiry = expiry_of(t, expiries)
    if expiry is None:
        return None
    iso = expiry.isoformat()
    return iso, iso, formatting.day(iso)


def closed_day(t: mx.Trip, _expiries: dict) -> Choice:
    """The date he closed it, in the instrument's zone: the calendar's day (TICKET-993)."""
    iso = t.exit_ts.date().isoformat()
    return iso, iso, formatting.day(iso)


HELD_ORDER = {key: i for i, (key, _) in enumerate(mx.HELD_BUCKETS)}


def _held(t: mx.Trip, _expiries: dict) -> Choice | None:
    """The "How long you held" row a trade sits in, in the page's own order and words. A trade
    the file gave no times is in none: its hold isn't known."""
    if not mx.has_times(t):
        return None
    key = mx.held_bucket(t)
    return HELD_ORDER[key], key, dict(mx.HELD_BUCKETS)[key]


def closed_week(t: mx.Trip, _expiries: dict) -> Choice:
    """The Monday of the week he closed it, in the instrument's zone: home's "Your week"."""
    day = t.exit_ts.date()
    monday = day - timedelta(days=day.weekday())
    iso = monday.isoformat()
    return iso, iso, f"Week of {formatting.day(iso)}"


def _year(t: mx.Trip, _expiries: dict) -> Choice:
    year = t.trading_day[:4]
    return year, year, year


def _month(t: mx.Trip, _expiries: dict) -> Choice:
    """The month he opened it, by the day the trade was opened: his year in review's months."""
    month = t.trading_day[:7]
    return month, month, date.fromisoformat(f"{month}-01").strftime("%B %Y")


HALF_OF = "half of its book's days"
"""The lookup's key for each same-day trade's half of its own book's days (TICKET-910). The
other readers find each contract's expiry in the same lookup."""

HALVES = (("first", "First half"), ("second", "Second half"))


def _half(t: mx.Trip, lookup: dict) -> Choice | None:
    half = lookup.get(HALF_OF, {}).get(t.trip_id)
    for place, (value, label) in enumerate(HALVES):
        if half == value:
            return place, value, label
    return None


CHARGED_ON = "the charges each trade was charged"
"""The lookup's key for each trade's charge steps (TICKET-995): trip id to the steps it was
charged on, in waterfall order. A trade is charged on several, so this filter reads many."""


def _charge(t: mx.Trip, lookup: dict) -> list[Choice]:
    return [
        (place, key, name) for place, key, name in lookup.get(CHARGED_ON, {}).get(t.trip_id, ())
    ]


LINE_OF = "your process line"
"""The lookup's key for the line chosen from Your process and the trades behind it: the page's
row builders say which trades a figure counted (process.members), and this filter keeps those."""


def _line(t: mx.Trip, lookup: dict) -> Choice | None:
    from services.production.api import process

    chosen = lookup.get(LINE_OF)
    if chosen is None or t.trip_id not in chosen[1]:
        return None
    return 0, chosen[0], process.label(chosen[0])


LIMIT_OF = "your day limit"
"""The lookup's key for the trades behind a day-limit figure (TICKET-974): the figure's name and the
ids of the trades it adds up. They are read from ``day_limit_counts`` on the same trades the page
counted, so a figure opens exactly what it counted. The words are the /budget block's own."""

LIMIT_FIGURES = {"days": "Days past your day limit", "after": "The trades after the line"}


def _limit(t: mx.Trip, lookup: dict) -> Choice | None:
    chosen = lookup.get(LIMIT_OF)
    if chosen is None or t.trip_id not in chosen[1]:
        return None
    return 0, chosen[0], LIMIT_FIGURES[chosen[0]]


def limit_members(figure: str, trips: list[mx.Trip]) -> frozenset[str]:
    """The ids of the trades a day-limit figure adds up: every trade of the days past, or the
    trades that closed after each line."""
    counts = mx.day_limit_counts(trips)
    if figure == "days":
        days = set(counts.day_ids)
        return frozenset(t.trip_id for t in trips if t.trading_day in days)
    return frozenset(counts.after_ids)


RULES_OF = "your rules"
"""The lookup's key for the trades behind a Rule adherence figure: the figure's name and the ids of
the trades it counted. They are read from ``routes_rules.adherence_of`` over the whole record, the
same reading the page counts with, so the score and the governed count open exactly their trades."""

RULE_FIGURES = {"governed": "Trades your rules applied to"}


def _rule(t: mx.Trip, lookup: dict) -> Choice | None:
    chosen = lookup.get(RULES_OF)
    if chosen is None or t.trip_id not in chosen[1]:
        return None
    return 0, chosen[0], RULE_FIGURES[chosen[0]]


FALL_OF = "the trades in his max drawdown"
"""The lookup's key for the trades closed in his deepest fall from a peak (``metrics.
fall_from_peak``): the money page's shaded stretch and its row open exactly these."""


def _fall(t: mx.Trip, lookup: dict) -> Choice | None:
    if t.trip_id not in lookup.get(FALL_OF, frozenset()):
        return None
    return 0, "deepest", "In your max drawdown"


AFTER_OF = "the last trade's result before each trade"
"""The lookup's key for each trade's group: the result of the last trade that closed before it
opened, the same day. One filter for every fact that groups trades this way (Your size after a
loss, How fast you went back in, Same way again); a fact joins it by adding its key to ``only``."""

AFTERS = (
    ("loss", "After a loss"),
    ("win", "After a win"),
    ("win-or-level", "After a win or a flat trade"),
)
"""How fast you went back in reads B1's two groups (the founder's ruling of 24 Nov 2026): after a
loss, and after a win or a level trade. Size and Same way again read loss and win only."""


def _after(t: mx.Trip, lookup: dict) -> Choice | None:
    group = lookup.get(AFTER_OF, {}).get(t.trip_id)
    for place, (value, label) in enumerate(AFTERS):
        if group == value:
            return place, value, label
    return None


AFTER_SOURCE = {"size": "size_after"}
"""Whose loss-or-win groups a fact's list reads: its own page's. Size reads size_after; How fast
you went back in and Same way again read next_trades. The two break a same-minute exit tie
differently, so one shared map would open trades a page didn't count."""


def after_groups(key: str, ctx: dict) -> dict:
    if key == "hidden":
        return {i: r.state for r in ctx.get("previous_result", ()) for i in r.record_ids}
    if key == "back-in":
        return ctx["next_trades"].back_in_group_of if "next_trades" in ctx else {}
    source = AFTER_SOURCE.get(key, "next_trades")
    return ctx[source].group_of if source in ctx else {}


NEXT_DAY_OF = "the day each trade's day came after"

CHAIN_OF = "each single option's place in the chain"
"""The lookup's key for each single option's mark: its strike cell and expiry row."""


def _chain(t: mx.Trip, lookup: dict) -> Choice | None:
    """The strike cell a single option sits in, in the page's order and words."""
    from services.production.mirror import option_chain as oc

    mark = lookup.get(CHAIN_OF, {}).get(t.trip_id)
    if mark is None or mark.cell is None:
        return None
    keys = [f"{k}-{m}" for k, _, _ in oc.KINDS for m, _ in oc.MONEY]
    labels = [f"{kl}, {ml.lower()}" for _, kl, _ in oc.KINDS for _, ml in oc.MONEY]
    place = keys.index(mark.cell)
    return place, mark.cell, labels[place]


def _tte(t: mx.Trip, lookup: dict) -> Choice | None:
    """The expiry row a single option sits in: weekdays left when he opened it."""
    from services.production.mirror import option_chain as oc

    mark = lookup.get(CHAIN_OF, {}).get(t.trip_id)
    if mark is None or mark.left is None:
        return None
    keys = [k for k, _ in oc.LEFT]
    return keys.index(mark.left), mark.left, dict(oc.LEFT)[mark.left]


NEXT_DAYS = (("best", "After a best day"), ("worst", "After a worst day"), ("other", "Other days"))


def _next_day(t: mx.Trip, lookup: dict) -> Choice | None:
    group = lookup.get(NEXT_DAY_OF, {}).get(t.trip_id)
    for place, (value, label) in enumerate(NEXT_DAYS):
        if group == value:
            return place, value, label
    return None


PREVIOUS_OF = "previous result that day"
"""The lookup's key for each same-day trade's previous result that day (TICKET-919), read from
the record that decided the hiding page's figures, never worked out again here."""

CHOSEN = "opened while earlier ones were down"
"""The lookup's key for the trades the figure from only what was known then counted."""

THENS = (("yes", "Opened while earlier ones were down"), ("no", "The others"))


def _previous_lookup(ctx: dict) -> dict:
    rows = ctx.get("previous_result", ())
    return {
        PREVIOUS_OF: {i: r.state for r in rows for i in r.record_ids},
        CHOSEN: {i for r in rows for i in r.then_ids},
    }


def _then(t: mx.Trip, lookup: dict) -> Choice | None:
    if t.trip_id not in lookup.get(PREVIOUS_OF, {}):
        return None
    place = 0 if t.trip_id in lookup.get(CHOSEN, set()) else 1
    value, label = THENS[place]
    return place, value, label


PAGE_SIZE = 100
"""Trades on one page of a list. Every trade is on exactly one page, and the
count line says the whole list: paging splits the list, it never samples it."""

DEFAULT_SORT = ""
"""No sort chosen: the list keeps its groups, and each group's trades run newest first, as a
broker's trade book reads (the founder's amended ruling). A sort the trader chooses orders the
whole list, across its groups."""
SORT_KEYS: dict[str, Callable[[list[mx.Trip]], list[mx.Trip]]] = {
    "newest": lambda ts: sorted(ts, key=lambda t: -t.entry_ts.timestamp()),
    "oldest": lambda ts: sorted(ts, key=lambda t: t.entry_ts.timestamp()),
    "biggest-loss": lambda ts: sorted(ts, key=lambda t: t.net),
    "biggest-win": lambda ts: sorted(ts, key=lambda t: -t.net),
    "longest-held": lambda ts: sorted(ts, key=lambda t: -t.holding_seconds),
}
"""Each sort is stable over the list's own order (the order the trades were opened), so a tie
goes to the earlier trade."""
SORT_LABELS = {
    "newest": "Newest",
    "oldest": "Oldest",
    "biggest-loss": "Biggest loss",
    "biggest-win": "Biggest win",
    "longest-held": "Longest held",
}
SORT_WORDS = {k: f"{v.lower()} first" for k, v in SORT_LABELS.items()}


# ---------- The shape of your days, on Your numbers: three readers for its taps ----------

DAY_THIRD_OF = "the third of his days by trades"
"""The lookup's key for each trade's third of his days by how many trades he closed that day."""


def _trades_label(lo: int, hi: int | None) -> str:
    if hi is None:
        return f"{lo} or more {units.noun()}"
    if lo == hi:
        return f"{lo} {units.noun(lo)}"
    return f"{lo}–{hi} {units.noun()}"


def day_thirds(
    trips: list[mx.Trip],
) -> tuple[list[tuple[str, str, int, int | None]], dict[str, Choice]]:
    """His traded days in thirds by how many trades he closed that day, at his own cut points.

    The cut points are the counts on the days a third and two thirds of the way up, his days in
    order of trades. A day at a cut point stays with the days below it, so days with the same
    count are never split; a third left empty by a tie is left out. A day is the day he closed
    (the calendar's day). Returns each third (value, label, fewest, most) and each trade's.

    Same-day trades only, as every figure on Your numbers reads, when some were held past the
    day: a held position is in no third and its day counts none of it (definitions_v1.md
    sections 1 and 8).
    """
    trips = mx.same_day_trips(trips) or trips
    per_day = Counter(t.exit_ts.date().isoformat() for t in trips)
    if not per_day:
        return [], {}
    counts = sorted(per_day.values())
    n = len(counts)
    low, high = counts[math.ceil(n / 3) - 1], counts[math.ceil(2 * n / 3) - 1]
    bounds: list[tuple[int, int | None]] = [(counts[0], low)]
    if high > low:
        bounds.append((low + 1, high))
    if counts[-1] > high:
        bounds.append((high + 1, None))
    thirds = []
    for lo, hi in bounds:
        value = f"{lo}-plus" if hi is None else str(lo) if lo == hi else f"{lo}-{hi}"
        thirds.append((value, _trades_label(lo, hi), lo, hi))

    def third_of(count: int) -> int:
        return next(
            i
            for i, (_, _, lo, hi) in enumerate(thirds)
            if count >= lo and (hi is None or count <= hi)
        )

    choice: dict[str, Choice] = {}
    for t in trips:
        place = third_of(per_day[t.exit_ts.date().isoformat()])
        choice[t.trip_id] = (place, thirds[place][0], thirds[place][1])
    return thirds, choice


def _day_third(t: mx.Trip, lookup: dict) -> Choice | None:
    return lookup.get(DAY_THIRD_OF, {}).get(t.trip_id)


def is_share(t: mx.Trip) -> bool:
    """A share or an ETF, as trade_book puts it in its own book."""
    return not t.is_option and bool(t.lines) and t.lines[0].segment == "EQ"


@lru_cache(maxsize=1)
def _opens() -> tuple[dict[str, time], time | None]:
    """Each instrument's session start from its profile, and the cash-equity segment's. A symbol
    two profiles give different starts is left without one rather than guessed."""
    starts: dict[str, set[time]] = {}
    shares: set[time] = set()
    for (_exchange, symbol), profile in profiles.load_all(loader.PROFILE_DIR).items():
        if symbol == profiles.SEGMENT_WILDCARD:
            if profile.segment == "EQ":
                shares.add(profile.session_start)
            continue
        starts.setdefault(symbol, set()).add(profile.session_start)
    one = {symbol: next(iter(s)) for symbol, s in starts.items() if len(s) == 1}
    return one, (next(iter(shares)) if len(shares) == 1 else None)


def session_open(t: mx.Trip) -> time | None:
    """When his instrument's session opens (NSE 09:15, MCX 09:00), or None when no profile says."""
    starts, shares = _opens()
    return shares if is_share(t) else starts.get(t.symbol)


OPENING_MINUTES = 30
OPENINGS = ((0, "first-30", "First 30 minutes"), (1, "rest", "The rest"))


def opening(t: mx.Trip, _lookup: dict) -> Choice | None:
    """Opened within 30 minutes of its own session's start, or later. One open a day: an MCX
    evening is the same session going on, not a second open."""
    start = session_open(t)
    if start is None or not mx.has_times(t):
        return None  # no session, or no time to set against its open
    entry = t.entry_ts
    cut = datetime.combine(entry.date(), start, entry.tzinfo) + timedelta(minutes=OPENING_MINUTES)
    return OPENINGS[0] if entry < cut else OPENINGS[1]


SAME_DAYS = ((0, "yes", "Closed the day it opened"), (1, "no", "Held past its day"))


def same_day(t: mx.Trip, _lookup: dict) -> Choice:
    """Whether the trade closed on the day it opened: every trade, shares included. The Your
    numbers day tiles count only these (the 23 Nov held ruling), so their links choose it."""
    return SAME_DAYS[0] if t.closed_same_day else SAME_DAYS[1]


OVERNIGHTS = ((0, "overnight", "Held past the day"), (1, "same-day", "Closed the same day"))
"""Held past the day against closed the same day: the one held set (``mx.held_past_day``), every
book, shares included. The value "overnight" stays so a link already made still opens it."""


def session_opens(trips: list[mx.Trip]) -> list[dict]:
    """The session opens his trades are read against, each with the exchanges whose profile
    gives it, earliest first: what "the session's open" means on his own record. A share is read
    against the cash-equity profiles, so it names every exchange they cover."""
    by_time: dict[time, set[str]] = {}
    for (exchange, symbol), profile in profiles.load_all(loader.PROFILE_DIR).items():
        wanted = (
            symbol == profiles.SEGMENT_WILDCARD
            and profile.segment == "EQ"
            and any(is_share(t) for t in trips)
        ) or any(
            t.symbol == symbol and not is_share(t) and session_open(t) == profile.session_start
            for t in trips
        )
        if wanted:
            by_time.setdefault(profile.session_start, set()).add(exchange)
    return [
        {"time": f"{start:%H:%M}", "exchanges": sorted(names)}
        for start, names in sorted(by_time.items())
    ]


def overnight(t: mx.Trip, _lookup: dict) -> Choice:
    """Held past the day (closed on a later day than it opened) or closed the same day: every
    trade, shares included, so the held row is ``mx.held_past_day`` on the same trades."""
    return OVERNIGHTS[1] if t.closed_same_day else OVERNIGHTS[0]


def held_days(t: mx.Trip, _lookup: dict) -> Choice | None:
    """How many calendar days a position held past the day was held, as the longest hold on Your
    numbers counts them, shares included; a same-day trade has none."""
    if t.closed_same_day:
        return None
    days = (t.exit_ts.date() - t.entry_ts.date()).days
    return days, str(days), f"{days} day" if days == 1 else f"{days} days"


COUNTED = (
    (0, "opening", "Counted in your first 30 minutes"),
    (1, "overnight", "Counted in held past the day"),
)


def counted(t: mx.Trip, lookup: dict) -> list[Choice]:
    """The blocks that count this trade, when a block sets some trades apart: the first 30
    minutes reads only trades a profile gives an open for; held past the day reads every trade.
    "N trades behind this" opens exactly the trades the block counted."""
    return [
        c
        for c, read in zip(COUNTED, (opening, overnight), strict=True)
        if read(t, lookup) is not None
    ]


def big_loss(t: mx.Trip, _lookup: dict) -> Choice | None:
    """A loser past the wins-and-losses page's line (mx.is_big_loss): the biggest-losers block
    of the wins-and-losses screen opens exactly the trades its line counts."""
    if not mx.is_big_loss(t):
        return None
    return 0, "yes", f"Lost more than ₹{mx.BIG_LOSS_RUPEES:,.0f}"


def quick_close(t: mx.Trip, _lookup: dict) -> Choice | None:
    """A winner or a loser closed within five minutes (mx.is_quick_close): the quick-closes block
    opens exactly the trades its line reads."""
    if not mx.is_quick_close(t):
        return None
    return 0, "yes", "Won or lost, closed within 5 minutes"


BOOK_GROUP_OF = "the book each trade is in, as the verdict splits them"
"""The lookup's key for each trade's book as ``mx.book_groups`` names it, "Other options" too."""


def _book_group(t: mx.Trip, lookup: dict) -> Choice | None:
    name = lookup.get(BOOK_GROUP_OF, {}).get(t.trip_id)
    return (0, name, name) if name else None


@dataclass(frozen=True)
class Filter:
    name: str  # its name in the URL
    label: str
    read: Callable[[mx.Trip, dict], Choice | None | list[Choice]]
    only: frozenset[str] | None = None  # the facts whose list offers it; None: every list
    many: bool = False  # a trade can sit under several of its choices (a charge step)
    quiet: bool = False
    """Offered only when a link has already chosen it (TICKET-993's closed_day): a menu of every
    date he closed a trade on would bury the list, and a calendar cell is the way in."""

    def choices(self, t: mx.Trip, lookup: dict) -> list[Choice]:
        got = self.read(t, lookup)
        if self.many:
            return list(cast("list[Choice] | None", got) or ())  # a many filter reads a list
        return [] if got is None else [cast(Choice, got)]  # any other reads one choice


FILTERS = (
    Filter("book", "Book", _book),
    Filter("result", "Winners and losers", _result),
    Filter("price", "Entry price", _price),
    Filter("dte", "Days to expiry", _expiry),
    Filter("hour", "Hour opened", _hour),
    Filter("year", "Year", _year),
    # The Your numbers page opens every trade by the day it was closed and by the days its
    # contract had left then (TICKET-988); offered on that list only.
    Filter("opened", "Day opened", opened_on, only=frozenset({"risk"})),
    Filter("days", "Expiry day or not", expiry_day_or_not, only=frozenset({"risk"})),
    Filter("left", "Days left when closed", left_bucket, only=frozenset({"risk"})),
    Filter("closed_day", "Date closed", closed_day, only=frozenset({"risk"}), quiet=True),
    Filter("expired_on", "Contract expired on", expired_on, only=frozenset({"risk"}), quiet=True),
    # His year in review opens a month's trades (the best and worst month).
    Filter("month", "Month", _month, only=frozenset({"risk"}), quiet=True),
    Filter("week", "Week closed", closed_week, only=frozenset({"risk"}), quiet=True),
    Filter("same_day", "Closed the day it opened", same_day, only=frozenset({"risk"}), quiet=True),
    # The shape of your days: his days by how many trades, his first 30 minutes, held past the day.
    Filter("day_trades", "Trades that day", _day_third, only=frozenset({"risk"})),
    Filter("opening", "First 30 minutes", opening, only=frozenset({"risk"})),
    Filter("overnight", "Held past the day", overnight, only=frozenset({"risk"})),
    # A worst day's book cell, "Other options" too, and the longest hold open exactly their trades.
    Filter("book_group", "Book", _book_group, only=frozenset({"risk"}), quiet=True),
    Filter("held_days", "Days held", held_days, only=frozenset({"risk"}), quiet=True),
    Filter("counted", "Counted in", counted, only=frozenset({"risk"}), many=True, quiet=True),
    # The wins-and-losses screen's blocks each open their own trades of a book (TICKET-1245).
    Filter("big_loss", "Biggest losers", big_loss, only=frozenset({"math"}), quiet=True),
    Filter("quick", "Closed within 5 minutes", quick_close, only=frozenset({"math"}), quiet=True),
    Filter("half", "Half of the book's days", _half, only=frozenset({"hidden"})),
    Filter("charge", "Charge", _charge, only=frozenset({"charges"}), many=True),
    # Your process opens each figure's trades, whatever row drew it.
    Filter("line", "Your process", _line, only=frozenset({"risk"}), quiet=True),
    # Your day limit's counted figures open the trades they add up (TICKET-974).
    Filter("limit", "Your day limit", _limit, only=frozenset({"risk"}), quiet=True),
    # Rule adherence's score and governed count open the trades they counted.
    Filter("rules", "Your rules", _rule, only=frozenset({"risk"}), quiet=True),
    # The money page's max drawdown opens the trades closed in it.
    Filter("fall", "Your max drawdown", _fall, only=frozenset({"risk"}), quiet=True),
    Filter(
        "after",
        "After a loss or a win",
        _after,
        only=frozenset({"size", "back-in", "same-way", "hidden"}),
    ),
    Filter("next_day", "The day after", _next_day, only=frozenset({"next-day"})),
    Filter("held", "How long you held", _held, only=frozenset({"held"})),
    Filter("chain", "Strike against the market", _chain, only=frozenset({"strikes"})),
    Filter("tte", "Weekdays to expiry", _tte, only=frozenset({"strikes"})),
    Filter("then", "Opened while earlier ones were down", _then, only=frozenset({"hidden"})),
)


FIXED_VALUES: dict[str, frozenset[str]] = {
    "half": frozenset(v for v, _ in HALVES),
    "after": frozenset(v for v, _ in AFTERS),
    "next_day": frozenset(v for v, _ in NEXT_DAYS),
    "then": frozenset(v for v, _ in THENS),
    "fall": frozenset({"deepest"}),
    "limit": frozenset(LIMIT_FIGURES),
    "rules": frozenset(RULE_FIGURES),
}
"""The values a filter reads when it reads a figure's own trades, not the trade alone: the list
reads no other value of it."""

DAY_TRADES = re.compile(r"[0-9]{1,4}(-[0-9]{1,4}|-plus)?")
"""A third of his days by trades, as ``day_thirds`` writes it: 3, 2-4 or 5-plus."""


def _reads(f: Filter, value: str, ctx: dict, whole: list[mx.Trip], expiries: dict) -> bool:
    """Whether ``value`` is one this filter can read on his whole record."""
    if f.name in FIXED_VALUES:
        return value in FIXED_VALUES[f.name]
    if f.name == "line":
        from services.production.api import process

        return process.label(value) != process.label("")  # a line Your process names
    if f.name == "day_trades":
        return DAY_TRADES.fullmatch(value) is not None
    if f.name == "book_group":
        return value in {name for name, _ in mx.book_groups(whole)}
    if f.name == "charge":
        return value in {k for chs in _charged_on(ctx).values() for _, k, _ in chs}
    if f.name in ("chain", "tte"):
        from services.production.mirror import option_chain as oc

        cells = {f"{k}-{m}" for k, _, _ in oc.KINDS for m, _ in oc.MONEY}
        return value in (cells if f.name == "chain" else {k for k, _ in oc.LEFT})
    return any(c[1] == value for t in whole for c in f.choices(t, expiries))


def linked(
    key: str, ctx: dict, query: Mapping[str, str], whole: list[mx.Trip], expiries: dict
) -> dict[str, str]:
    """Each filter the link that opened this list chose, with a value that filter reads on his
    whole record. The report filter bar comes back with them even when the report's own choice
    leaves no trade of one here (a period with no winners), so clearing that choice opens what
    the link asked for. A filter of another list, or a value it never reads, is left out, so
    nothing is echoed."""
    return {
        f.name: query[f.name]
        for f in FILTERS
        if (f.only is None or key in f.only)
        and query.get(f.name)
        and _reads(f, query[f.name], ctx, whole, expiries)
    }


RANGE_FROM, RANGE_TO = "from", "to"
"""The list's range of trading days, both ends kept: ``?from=2026-06-03&to=2026-07-24``. Home's
last-30-trading-days figures open their trades with it (``range_href``)."""

RANGE_LABEL = "Period"
"""The range's label in the filter form: the word the report's filter bar already uses."""

_ISO_DAY = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")


def _iso_day(raw: object) -> str | None:
    """A trading day written as YYYY-MM-DD, or None. Anything else is a bad date, ignored."""
    if not isinstance(raw, str) or not raw.isascii() or not _ISO_DAY.fullmatch(raw):
        return None
    try:
        return date.fromisoformat(raw).isoformat()
    except ValueError:
        return None


def chosen_range(query: Mapping[str, str]) -> tuple[str, str] | None:
    """The range a link chose, first and last trading day, or None. Both ends must be good days
    and in order; otherwise the range is ignored as a stale filter is, never refused."""
    first, last = _iso_day(query.get(RANGE_FROM)), _iso_day(query.get(RANGE_TO))
    if first is None or last is None or first > last:
        return None
    return first, last


def range_words(first: str, last: str) -> str:
    """The range in the house date format, as the Journal heads a period: one day reads alone."""
    start, end = formatting.day(first), formatting.day(last)
    return start if start == end else f"{start} – {end}"


def range_href(first: str, last: str, **filters) -> str:
    """Every trade opened on a trading day from ``first`` to ``last``, both kept, with any other
    filter (``same_day="yes"`` for the trades a same-day figure counts)."""
    return S.see_all_href("risk", **{RANGE_FROM: first, RANGE_TO: last}, **filters)


def _charged_on(ctx: dict) -> dict[str, list[Choice]]:
    wf = ctx.get("charges")
    out: dict[str, list[Choice]] = {}
    for place, step in enumerate(wf.steps if wf is not None else ()):
        for trip_id in step.trip_ids:
            out.setdefault(trip_id, []).append((place, step.key, step.name))
    return out


EVERY_TRADE = "risk"
"""The fact whose list is every trade on the record."""


def held_parts(trips: list[mx.Trip], total=None) -> dict[str, Decimal]:
    """Held past the day and closed the same day as parts of the result printed beside them,
    by the "overnight" filter's value: each its own exact sum, the two moved to the result cut
    once (``formatting.printed_parts``), so they add up to it to the rupee. ``total`` is the
    result as the page prints it, when that is not these trades' own cut (a report on one book)."""
    sets = (mx.held_past_day(trips).trips, mx.same_day_trips(trips))
    exact = [sum((t.net for t in ts), Decimal(0)) for ts in sets]
    if total is None:
        total = mx.period_result(t.net for t in trips)
    printed = formatting.printed_parts(exact, total=formatting.whole(total))
    return {value: p for (_, value, _), p in zip(OVERNIGHTS, printed, strict=True)}


def list_total(key: str, ctx: dict, chosen: Mapping[str, str], shown) -> Decimal:
    """The Total line under a list: the figure that opened it, to the rupee.

    Every trade, nothing chosen, is the result, its exact sum cut once. One book (or one pooled
    instrument) chosen alone is that book's row on Scope home (``books_chart.figures``), and
    held past the day or closed the same day chosen alone is that part of the result
    (``held_parts``): parts printed beside the result, which add up to it. Any other list is its
    trades as it prints them, added up (``scope_map.printed_sum``), the sum every figure that
    opens a list is read from.
    """
    result = ctx["share"].total if "share" in ctx else None  # the result as its pages print it
    if key == EVERY_TRADE:
        if not chosen:
            whole = result if result is not None else mx.period_result(t.net for t in shown)
            return Decimal(formatting.whole(whole))
        if set(chosen) in ({"book"}, {"book_group"}) and "share" in ctx:
            figure = BK.figures(ctx).get(next(iter(chosen.values())))
            if figure is not None:
                return Decimal(figure)
        if set(chosen) == {"overnight"}:
            return held_parts(ctx["trips"], result)[chosen["overnight"]]
    return S.printed_sum(shown, S.printed_for(key, ctx))


def _heads_as_parts(parts: list[dict], shown, numbers: dict, total: Decimal) -> list[dict]:
    """Every trade's list, in its groups: each group's head its part of the Total (each its exact
    sum, moved to the Total cut once, ``formatting.printed_parts``), so the heads add up to it."""
    by_number = {numbers[t.trip_id]: t for t in shown}
    exact = [sum((by_number[r["number"]].net for r in g["trades"]), Decimal(0)) for g in parts]
    heads = formatting.printed_parts(exact, total=total)
    return [dict(g, net=h) for g, h in zip(parts, heads, strict=True)]


def listing(
    key: str,
    ctx: dict,
    query: Mapping[str, str],
    expiries: dict,
    history: list[mx.Trip] | None = None,
) -> dict:
    """What the trade list draws: the filters as offered, the trades they leave, the counts.

    Each filter offers what the whole list has, not what the other filters left, so a
    choice never disappears from under the trader and any two can be combined. A pair
    with nothing in common says so on the page. ``history``: his record before the report
    filter's choice, for the link's filters the way back keeps (``linked``).
    """
    behind = S.trades_behind(key, ctx)
    drawn: list[dict[str, Any]]
    drawn, shown = [], list(behind)
    lookup = {
        **expiries,
        HALF_OF: mx.half_of(behind),
        DAY_THIRD_OF: day_thirds(behind)[1],
        CHARGED_ON: _charged_on(ctx),
        BOOK_GROUP_OF: {t.trip_id: name for name, ts in mx.book_groups(behind) for t in ts},
        AFTER_OF: after_groups(key, ctx),
        NEXT_DAY_OF: ctx["day_after"].group_of if "day_after" in ctx else {},
        CHAIN_OF: ctx.get("option_marks") or {},
        **_previous_lookup(ctx),
    }
    if key == "risk" and query.get("line"):
        from services.production.api import process

        lookup[LINE_OF] = (
            query["line"],
            process.members(
                behind,
                query["line"],
                figures=ctx.get("stored_bars"),
                ranges=ctx.get("stored_ranges"),
            )
            or frozenset(),
        )
    fall = None
    if key == "risk" and query.get("fall") == "deepest":
        fall = mx.fall_from_peak(behind)
        lookup[FALL_OF] = frozenset(fall.trip_ids)
    if key == "risk" and query.get("limit") in LIMIT_FIGURES:
        lookup[LIMIT_OF] = (query["limit"], limit_members(query["limit"], behind))
    if key == "risk" and query.get("rules") in RULE_FIGURES:
        lookup[RULES_OF] = (query["rules"], ctx.get("rule_members", {}).get(query["rules"], ()))
    span = chosen_range(query)
    if span is not None:
        # A range is chosen by a link and removed in the form: its first day is the select's
        # one choice, its last rides along hidden, so "All" drops the range whole.
        first, last = span
        drawn.append(
            {
                "name": RANGE_FROM,
                "label": RANGE_LABEL,
                "choices": [{"value": first, "label": range_words(first, last), "selected": True}],
                "hidden": {RANGE_TO: last},
            }
        )
        shown = [t for t in shown if first <= t.trading_day <= last]
    for f in FILTERS:
        if f.only is not None and key not in f.only:
            continue
        if f.quiet and not query.get(f.name):
            continue
        read = [(t, f.choices(t, lookup)) for t in behind]
        # how a choice sorts is the filter's own type, the same across one filter's choices
        offered = sorted({c for _, chs in read for c in chs}, key=lambda c: cast(Any, c[0]))
        if f.quiet:
            offered = [c for c in offered if c[1] == query.get(f.name)]
            if not offered:
                continue
        if len(offered) < 2 and not f.quiet and not query.get(f.name):
            continue  # one choice narrows nothing, unless a link asked for it: then it still does
        wanted = query.get(f.name, "")
        if wanted not in {value for _, value, _ in offered}:
            wanted = ""
        drawn.append(
            {
                "name": f.name,
                "label": f.label,
                "choices": [
                    {"value": value, "label": label, "selected": value == wanted}
                    for _, value, label in offered
                ],
            }
        )
        if wanted:
            kept = {id(t) for t, chs in read if any(c[1] == wanted for c in chs)}
            shown = [t for t in shown if id(t) in kept]
    chosen = {f["name"]: c for f in drawn for c in f["choices"] if c["selected"]}
    picked = {name: c["value"] for name, c in chosen.items()}
    total = list_total(key, ctx, picked, shown) if shown else None
    # Each row keeps its own figure and the Total is worked exactly, so the rows can miss it by a
    # rupee or two; the page says so only where they do (rikk's ruling of 28 Dec 2026).
    rows_miss_total = total is not None and S.printed_sum(shown, S.printed_for(key, ctx)) != total
    sort = query.get("sort", DEFAULT_SORT)
    if sort not in SORT_KEYS:
        sort = DEFAULT_SORT
    pages = max(1, -(-len(shown) // PAGE_SIZE))
    raw_page = query.get("page", "1")
    # Only plain ASCII digits of a sensible length are a page; "²", "1.5", a 5,000-digit number
    # or anything else opens page 1, as a stale filter does, never a server error.
    raw_page = str(raw_page)
    page = (
        min(max(int(raw_page), 1), pages)
        if raw_page.isascii() and raw_page.isdigit() and len(raw_page) <= 6
        else 1
    )
    start = (page - 1) * PAGE_SIZE
    as_positions = query.get("as") == POSITIONS

    def kept_params(**changes) -> dict:
        params = {name: c["value"] for name, c in chosen.items()}
        for f in drawn:
            if f["name"] in chosen:
                params.update(f.get("hidden", {}))
        params.update({"sort": sort or None, "page": page if page > 1 else None})
        params.update({"as": POSITIONS if as_positions else None})
        params.update(changes)
        return {k: v for k, v in params.items() if v not in (None, "")}

    def href(**changes) -> str:
        kept = kept_params(**changes)
        return "?" + urlencode(kept) if kept else "?"

    # A filtered risk list was opened from another page (Your numbers, the calendar, a process
    # line): its risk-measure groups would say nothing about what is in it, so it reads as one
    # group named by its filters. Every other list keeps its groups: with no sort chosen they
    # come one after another, each newest first; a chosen sort orders the whole list across them.
    numbers = {t.trip_id: i for i, t in enumerate(ctx["trips"], start=1)}
    ordered = SORT_KEYS[sort or "newest"](shown)
    if as_positions:
        groups = _page_of(
            positions_groups(ordered, expiries, numbers, S.printed_for(key, ctx)), start
        )
    elif key == "risk" and chosen:
        words = [c["label"] for c in chosen.values()]
        if sort:
            words.append(SORT_WORDS[sort])
        title = " · ".join(words)
        nets = S.printed(ctx)
        whole = S.listed(
            title[:1].upper() + title[1:], [S.trade(t, numbers[t.trip_id], nets) for t in ordered]
        )
        if title.isdigit():
            # A list chosen to one year alone is headed by the year: a figure, not a bare number.
            whole["title"] = Figure(title, "year")
        if total is not None:
            whole["net"] = total  # its one group's head says the Total too
        groups = [dict(whole, trades=whole["trades"][start : start + PAGE_SIZE])] if ordered else []
    else:
        place = {numbers[t.trip_id]: k for k, t in enumerate(ordered)}
        parts = S.groups(key, ctx, only=shown)
        if key == EVERY_TRADE and total is not None:
            parts = _heads_as_parts(parts, shown, numbers, total)
        if sort:
            groups = _page_across(parts, start, place)
        else:
            groups = _page_of(
                [
                    dict(g, trades=sorted(g["trades"], key=lambda r: place[r["number"]]))
                    for g in parts
                ],
                start,
            )
    return {
        "filters": drawn,
        "filtered": len(shown) != len(behind)
        or any(c["selected"] for f in drawn for c in f["choices"]),
        "shown": len(shown),
        # The Total line under the list: the figure that opened it (rikk's ruling of 26 Dec 2026).
        "net_total": total,
        "rows_miss_total": rows_miss_total,
        "total": len(behind),
        "groups": groups,
        "clear_href": S.see_all_href(key, **({"sort": sort} if sort else {})),
        "sort": sort,  # the filter form carries it, so a filter keeps the sort
        "sorts": [
            {"value": v, "label": SORT_LABELS[v], "on": v == sort, "href": href(sort=v, page=None)}
            for v in SORT_KEYS
        ],
        "page": page,
        "pages": pages,
        "first": start + 1 if shown else 0,
        "last": min(start + PAGE_SIZE, len(shown)),
        "next_href": href(page=page + 1) if page < pages else None,
        "prev_href": href(page=page - 1 if page > 2 else None) if page > 1 else None,
        # The positions view (TICKET-1316's ruling: a view, not a change): offered on any list
        # with an option trade, as a plain link, so it works without a script.
        "positions": as_positions,
        "positions_offered": any(t.is_option for t in behind),
        "positions_href": href(**{"as": None if as_positions else POSITIONS, "page": None}),
        # The list's choices, page left out, with each filter the link that opened it chose: the
        # report filter bar's links come back to them (``linked``). A choice made on the list
        # wins over the link's.
        "chosen_params": {
            **linked(key, ctx, query, ctx["trips"] if history is None else history, expiries),
            **kept_params(page=None),
        },
        # The book the list applied, for the bar to name: a link's book with no trade here is not.
        "book": chosen["book"]["value"] if "book" in chosen else None,
        # His max drawdown, when the list holds its trades: the page is named for it (peak_fall).
        "fall": fall if "fall" in chosen else None,
    }


POSITIONS = "positions"
"""The trade list's ``as`` value for the positions view."""


def positions_groups(
    ordered: list[mx.Trip], expiries: dict, numbers: dict[str, int], nets: dict[str, Decimal]
) -> list[dict]:
    """The trades as the positions he built (leg_groups): each group of two or more legs, or an
    adjusted or rolled one, under its underlying, expiry and shape, then every other trade under
    one heading. Groups and trades keep the list's order; the figures are the list's own."""
    place = {t.trip_id: i for i, t in enumerate(ordered)}
    shown = [g for g in LG.group_legs(ordered, expiries) if g.is_group]
    shown.sort(key=lambda g: min(place[t.trip_id] for t in g.trips))
    grouped = {t.trip_id for g in shown for t in g.trips}
    out = []
    for g in shown:
        trips = sorted(g.trips, key=lambda t: (t.entry_ts, t.trip_id))
        title = f"{g.underlying} · expiry {formatting.day(g.expiry.isoformat())} · {LG.shape(g)}"
        out.append(S.listed(title, [S.trade(t, numbers[t.trip_id], nets) for t in trips]))
    singles = [t for t in ordered if t.trip_id not in grouped]
    if singles:
        out.append(S.listed(LG.SINGLES, [S.trade(t, numbers[t.trip_id], nets) for t in singles]))
    return out


def none_why(key: str, f: dict) -> dict | None:
    """The fact's own state, for its trades page to show when no filter is set and no trade is
    behind it: the box its fact page shows, in its words. An unworked after-click or after-close
    fact has no line of its own there, so it takes the one the minute-before page says. None when
    the fact has no state: the page keeps its filters sentence."""
    from services.production.api import before_clicked as BC

    if not f.get("state"):
        return None
    if key in ("after", "after-close") and f["state"] == "unworked":
        return {**f, "too_few": BC.too_few({"unworked": True})}
    return f


def _page_of(groups: list[dict], start: int) -> list[dict]:
    """One page of a grouped list with no sort chosen: the groups' trades in order, a hundred of
    them. A group split across pages keeps its whole count and result in its heading and says it
    continues."""
    out, seen = [], 0
    for g in groups:
        n = len(g["trades"])
        lo, hi = max(start - seen, 0), min(start + PAGE_SIZE - seen, n)
        if lo < hi:
            part = dict(g, trades=g["trades"][lo:hi])
            if lo > 0:
                part["title"] = f"{g['title']} (continued)"
            out.append(part)
        seen += n
    return out


def _page_across(groups: list[dict], start: int, place: dict[int, int]) -> list[dict]:
    """One page of a grouped list in the sort the trader chose: every trade of every group in that
    order, a hundred of them, so the groups never split the order (the founder's ruling). A
    heading stands where the group changes and counts the trades under it, up to the next heading;
    a group met again says it continues, as a run split across two pages does."""
    rows = sorted(
        ((r, n) for n, g in enumerate(groups) for r in g["trades"]),
        key=lambda x: place[x[0]["number"]],
    )
    runs: list[tuple[int, list[dict]]] = []
    for r, n in rows:
        if runs and runs[-1][0] == n:
            runs[-1][1].append(r)
        else:
            runs.append((n, [r]))
    out, met, seen = [], set(), 0
    for n, trades in runs:
        lo, hi = max(start - seen, 0), min(start + PAGE_SIZE - seen, len(trades))
        if lo < hi:
            title = groups[n]["title"]
            part = S.listed(f"{title} (continued)" if n in met or lo > 0 else title, trades)
            out.append(dict(part, trades=trades[lo:hi]))
        met.add(n)
        seen += len(trades)
    return out
