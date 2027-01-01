"""The Scope's map: four chapters, eleven facts, and the trades behind each (handoff 4, 5).

The Mirror's nine counted facts, told as a story in four chapters: Home, a chapter,
a fact - two taps to any fact, never more than three. This module is the one place
that order, the names, the links and the trades behind each fact are decided; the
routes look a fact up here and the templates draw what they are given.

Every trade behind a fact is listed, never a sample (handoff 7, the fact page). The
lists are the old Mirror drawers' lists where the Mirror had a drawer, and B3's new
ones (strike rate, longest losing run, busiest day) where it did not.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from decimal import Decimal
from typing import cast
from urllib.parse import urlencode

from services.production.api import formatting
from services.production.mirror import metrics as mx
from services.shared.schemas import scope_v1 as s


@dataclass(frozen=True)
class Fact:
    key: str  # its URL and its dwell key (/mirror/fact/<key>)
    title: str  # the Mirror's own heading
    chart: str  # the scope_geometry chart that draws it
    on_phone_dial: bool = True
    """Whether it has a wedge on its chapter's phone dial. The kit sized the wedges for
    the facts main has; a fact added after them sits in a list under the phone dial instead, and
    keeps its wedge on desktop. A new fact sets this on purpose: test_phone_dial_list names the
    rest."""
    on_desktop_dial: bool = True
    """Whether it has a wedge on its chapter's desktop dial. Every fact has, as on main; one set
    False is reached from its neighbouring pages and the chapter's list instead, and the desktop
    dial and its ring are drawn as they were without it. The dial's reading line still counts it,
    as it counts every page in the chapter."""


@dataclass(frozen=True)
class Chapter:
    number: int
    name: str
    facts: tuple[Fact, ...]
    feedback: bool  # "Does this match your trading?" - chapters 1-3 only


CHAPTERS: tuple[Chapter, ...] = (
    Chapter(
        1,
        "Where your results came from",
        (
            Fact("hidden", "What your tradebook has been hiding", "notold"),
            Fact("worst-days", "Your worst trading days", "worst"),
            # The worst days' page with the sign turned, and one picture of both. Drawn by
            # charts.ten_days_chart, not by the kit. Off the phone dial like every fact added after
            # it was sized, and off the desktop dial too (ruled 18 Dec: no fifth wedge): it is
            # reached from the worst days' page and the chapter's list.
            Fact(
                "best-days",
                "Your best trading days",
                "best",
                on_phone_dial=False,
                on_desktop_dial=False,
            ),
            Fact("money", "Where the money came from", "money"),
            Fact("charges", "Where the money went", "waterfall", on_phone_dial=False),
        ),
        feedback=True,
    ),
    Chapter(
        2,
        "Your patterns",
        (
            Fact("math", "Your wins and losses", "strike"),
            Fact("run", "Longest losing run", "run"),
            Fact("clock", "The clock", "clock"),
            # Every trade by how long it was held: rows and a table, so off the phone dial.
            Fact("held", "How long you held", "held", on_phone_dial=False),
            # Every single option by strike against the market and by days to expiry: two
            # tables, so off the phone dial.
            Fact("strikes", "Your strikes and expiries", "strikes", on_phone_dial=False),
            # The market in the minute before he bought, then after (TICKET-899): counts and
            # words, so no chart; off the phone dial like "after", which it sits beside.
            Fact("before", "The minute before you bought", "before", on_phone_dial=False),
            Fact("after", "After you clicked", "after", on_phone_dial=False),
        ),
        feedback=True,
    ),
    Chapter(
        3,
        "Your behaviour",
        (
            Fact("down", "After two straight losses", "down"),
            Fact("size", "Your size after a loss", "size", on_phone_dial=False),
            # What you do next: off the phone dial, so the phone keeps the wedges it had.
            Fact("back-in", "How fast you went back in", "backin", on_phone_dial=False),
            Fact("same-way", "Same way again", "sameway", on_phone_dial=False),
            Fact("next-day", "The day after a big day", "nextday", on_phone_dial=False),
            Fact("busiest", "Your busiest day", "busy"),
            Fact("after-close", "After you closed", "after-close", on_phone_dial=False),
        ),
        feedback=True,
    ),
    Chapter(
        4,
        "What we read",
        (
            Fact("unread", "What we read", "read"),
            Fact("risk", "Trades with a risk figure", "risk"),
            Fact("not-told", "What we have not told you", "notold"),
        ),
        feedback=False,
    ),
)

FACTS: dict[str, Fact] = {f.key: f for c in CHAPTERS for f in c.facts}


@dataclass(frozen=True)
class TourStep:
    """One step on a tour card: the part of the page it points at (a selector) and its words.
    Tapping it lights that part, as a card lights its own."""

    target: str
    text: str


@dataclass(frozen=True)
class TourCard:
    """One card of a page's "Guide me" tour: the part of the page it points at (a class on the
    fact page) and what it says. Never a figure, a verdict or a cause (D9-signed words). A card
    may carry steps, each pointing at its own part of the page."""

    target: str
    title: str
    text: str
    steps: tuple[TourStep, ...] = ()


def tour(key: str, counted_days: int | None = None) -> tuple[TourCard, ...]:
    """A report page's "Guide me" tour, declared here once for every fact page. The first card
    names the page by its own title, as the page names itself (``named``, by his count of days,
    when the page passes it); the rest point at the parts every fact page has. A card whose part
    isn't on the page (a page in a "too few" state has no trade list) is skipped there."""
    title = FACTS[key].title if counted_days is None else named(key, counted_days).title
    return (
        TourCard(
            ".fact__title",
            title,
            "What this page shows, counted trade by trade from the file.",
        ),
        TourCard(
            ".fact__head",
            "Under the title",
            "The figures, and the lines that say what each one counts.",
        ),
        TourCard(
            ".page-notes",
            "How it was counted",
            "Tap Notes beside the label to read how this page was counted and which file it came "
            "from.",
        ),
        TourCard(
            ".evidence",
            "The trades behind this",
            "Every trade behind these figures is listed here.",
        ),
    )


HOME_TOUR_STEPS = (
    "After each session, your trades come in: sync your broker, or upload a file.",
    "Read your edge, then tap Why?",
    "Check your rules: tap Your rules.",
    "On Sunday, see your week: tap Your week.",
)
"""Guide me's four steps on Home, as signed by the founder."""


def home_tour(edge: bool = True, focus: bool = True, week: bool = True) -> tuple[TourCard, ...]:
    """Home's "Guide me": it opens with how Scope works, four steps, each pointing at the place
    on Home it names. Home opens it only from the button, never by itself. The steps say where
    things are; never a figure, a score or advice. A step whose place is not on this Home lights
    the place that holds it instead (a founder ruling): Your edge's chip or Account progress; Your
    focus's "Your rules ›" or the nav's Rules; "Your week ›" or the Recently row."""
    one, two, three, four = HOME_TOUR_STEPS
    return (
        TourCard(
            ".hs-actions",
            "How Scope works",
            "Four steps. Tap one to see where it is on Home.",
            steps=(
                TourStep("#how", one),
                TourStep(".hs-find" if edge else "#how", two),
                TourStep(
                    '.hm-focus a[href="/rules"]' if focus else '.bottom-nav a[href="/rules"]',
                    three,
                ),
                TourStep(".hn-week__link" if week else ".hn-recent", four),
            ),
        ),
    )


FIGURES: dict[str, Fact] = {**FACTS, "share": Fact("share", "Share of your losses", "share")}
"""Everything with a figure. The share has no page of its own now: its one new row is a line on
the worst-days page, and /mirror/fact/share goes there. Home and the reveal still read it."""

OLD_DWELL_LINES = {
    "worst-days": "worst-days",
    "best-worst-trades": "money",
    "two-straight-losses": "down",
    "holding-time": "math",
    "by-hour": "clock",
    "hold": "math",
    "strike": "math",
    "share": "worst-days",
}
"""The long Mirror page's dwell keys, and the fact page each is now read on.

Dwell events are keyed by fact page from here on (handoff 9). Events stored before
the Scope keep their old keys; this is how to read the two together. How long you hold
and Strike rate were fact pages of their own until they merged, and the share was one until its
line moved to worst days, so their keys are here too.
"""

MOVED_FACTS = {"hold": "math", "strike": "math"}
"""Fact URLs that have moved, and where to. A bookmark or an old link still arrives."""


@dataclass(frozen=True)
class Hero:
    """A hero screen: one subject, its blocks drawn from figures Scope already prints, then the
    numbers to remember and the place for his rule (the frame: scope/hero/frame.html).

    Declared here and nowhere else; services/production/api/heroes.py has one builder per key,
    which says which blocks it has, in order. Until the new home has its wedges, a screen is one
    tap from its chapter's page, under its title (the founder's ruling of 17 Dec 2026)."""

    key: str  # its URL: /scope/hero/<key>
    title: str  # the link's words on its chapter's page, and its heading unless it has one
    chapter: int  # the chapter page that links to it
    heading: str = ""  # the screen's own heading, where it differs from the link's words

    @property
    def screen_title(self) -> str:
        return self.heading or self.title


HEROES: tuple[Hero, ...] = (
    Hero("money", "Scope into your tradebook", 1, "Where your money went"),
    Hero("clock", "Scope into your clock", 2),
    Hero(
        "wins-and-losses",
        "Scope into your wins and losses",
        2,
        "Your wins and losses, book by book",
    ),
    Hero("behaviour", "Scope into your behaviour", 3),
    Hero("after-loss", "Scope into your decisions", 3, "What you did after a loss"),
)

HERO: dict[str, Hero] = {h.key: h for h in HEROES}


def hero_href(key: str) -> str:
    return f"/scope/hero/{key}"


def heroes_in(n: int) -> list[Hero]:
    """The hero screens chapter n links to, in the order they are declared."""
    return [h for h in HEROES if h.chapter == n]


def chapter(n: int) -> Chapter:
    """Chapter n (1-4). KeyError for any other: the route turns that into a 404."""
    if not 1 <= n <= len(CHAPTERS):
        raise KeyError(n)
    return CHAPTERS[n - 1]


def chapter_of(key: str) -> tuple[Chapter, int]:
    """The chapter a fact sits in, and its place there (0-based, slice order)."""
    for c in CHAPTERS:
        for i, f in enumerate(c.facts):
            if f.key == key:
                return c, i
    raise KeyError(key)


# ---------- A page's name on one record ----------


def title_of(key: str, counted_days: int) -> str:
    """A page's name on one record. The worst-days page, and the best-days page beside it, follow
    their own body: under five counted days they name "trading days", never "worst" or "best"
    (D9). With no day counted, every position held past its day, a page keeps its own name."""
    if counted_days == 0:
        return FIGURES[key].title
    if key == "worst-days" and counted_days < 5:
        only = "only " if counted_days == 1 else ""
        return f"Your {only}{formatting.worst_days_noun(counted_days)}"
    if key == "best-days" and counted_days < 5:  # the count is in the name
        if counted_days == 1:
            return "Your only trading day"
        return f"Your {formatting.count(counted_days)} trading days"
    return FIGURES[key].title


def named(key: str, counted_days: int) -> Fact:
    """A fact under the name this record's pages give it."""
    return replace(FACTS[key], title=title_of(key, counted_days))


# ---------- Links ----------
# Each carries the kit's ?enter= so the page knows which transition brought it there
# (handoff T6). The motion comes in Phase 3; the links are right from the start.


def _with(path: str, **query) -> str:
    query = {k: v for k, v in query.items() if v is not None}
    return f"{path}?{urlencode(query)}" if query else path


def home_href(tap: int | None = None) -> str:
    """Home; from a chapter's centre, scoping out (tap: the chapter left)."""
    return _with("/mirror", enter="out" if tap else None, tap=tap)


def chapter_href(n: int, *, from_home: bool = False, fact: int | None = None) -> str:
    """A chapter: scoped into from Home, or backed out to from one of its facts."""
    if from_home:
        return _with(f"/mirror/chapter/{n}", enter="in", tap=n)
    return _with(f"/mirror/chapter/{n}", enter="back" if fact else None, fact=fact)


def fact_href(key: str, *, lens: bool = True) -> str:
    """A fact, shrinking the dial to the lens on the way in."""
    return _with(f"/mirror/fact/{key}", enter="lens" if lens else None)


def see_all_href(key: str, **filters) -> str:
    """Every trade behind a fact, on its own page, with any filter already chosen
    (trade_list.FILTERS names them): the clock can link to one hour, chapter 3 to one book."""
    return _with(f"/mirror/fact/{key}/trades", **filters)


# ---------- The report's pages, in order (TICKET-903) ----------
# One order, read from here and nowhere else: the rail, Previous and Next, All pages, Continue,
# each chapter's way on, and the reveal's. Ruled 13 Nov 2026 (round 2, section N):
# the pages are the facts, chapter by chapter; Next says so when it crosses into a new chapter,
# and the last page hands over to the Journal, not Home.

PAGES: tuple[Fact, ...] = tuple(f for c in CHAPTERS for f in c.facts)

PAGE_LINES: dict[str, str] = {
    "hidden": "The counts your broker's statements don't show",
    "worst-days": "The five days with the largest losses",
    "best-days": "The five days with the largest gains",
    "money": "Your largest wins and losses, trade by trade",
    "charges": "Charges and taxes taken from each trade",
    "math": "How often you won, and by how much",
    "run": "Your longest string of losing trades",
    "clock": "Your results by the hour you traded",
    "held": "Your trades by how long you held them",
    "strikes": "Your single options by strike and expiry",
    "before": "The market in the minute before you bought",
    "after": "What the price did after your entry",
    "down": "What you did after two straight losses",
    "size": "Your trade size after a losing trade",
    "back-in": "How soon you traded again after closing",
    "same-way": "When you traded the same direction again",
    "next-day": "Your trading the day after a big day",
    "busiest": "The day you made the most trades",
    "after-close": "What the price did after you closed",
    "unread": "Which rows of your file we read",
    "risk": "Trades where your file gave a risk figure",
    "not-told": "What this report leaves out, and why",
}
"""What each page holds, in one line under its title in Previous and Next: at most eight
words, what the page shows and never what it found. One per page; a page added without one fails
its test. The words are D9-signed on the ticket that added them."""

LAST_STEP = {
    "key": None,
    "small": "You've read the report",
    "title": "Start with your days worth a look",
    "label": "You've read the report. Start with your days worth a look.",
    "href": "/journals",
    "line": "Your Journal, one day at a time",
}


def page_number(key: str) -> int:
    """A page's place in the report, counted from 1."""
    return [f.key for f in PAGES].index(key) + 1


def _step(to: Fact, small: str, counted_days: int) -> dict:
    title = title_of(to.key, counted_days)
    return {
        "key": to.key,
        "small": small,
        "title": title,
        "label": f"{small}: {title}",
        "href": fact_href(to.key),
        # Fewer than five days are never called five: the best days' line waits for them.
        "line": "" if to.key == "best-days" and counted_days < 5 else PAGE_LINES[to.key],
    }


def previous_step(key: str, counted_days: int) -> dict | None:
    i = page_number(key) - 1
    return _step(PAGES[i - 1], "Previous", counted_days) if i > 0 else None


def next_step(key: str, counted_days: int) -> dict:
    i = page_number(key) - 1
    if i + 1 == len(PAGES):
        return dict(LAST_STEP)
    to = PAGES[i + 1]
    there = chapter_of(to.key)[0].number
    crosses = there != chapter_of(key)[0].number
    return _step(to, f"Next, chapter {there}" if crosses else "Next", counted_days)


def chapter_step(n: int, counted_days: int) -> dict:
    """A chapter's overview goes on to its own first page."""
    return _step(chapter(n).facts[0], "Next", counted_days)


def read_from(keys) -> frozenset[str]:
    """The pages read, from the dwell keys kept: a page's own key, or the long page's old key
    for it (OLD_DWELL_LINES)."""
    return frozenset(OLD_DWELL_LINES.get(k, k) for k in keys) & frozenset(FACTS)


def continue_step(read: frozenset[str], counted_days: int) -> dict | None:
    """The first page not yet read, by name; None once every page has been read."""
    for f in PAGES:
        if f.key not in read:
            return {
                "key": f.key,
                "label": f"Continue: {title_of(f.key, counted_days)}",
                "href": fact_href(f.key),
            }
    return None


def back_from(key: str | None, counted_days: int) -> dict:
    """Where a Journal goes back to: the report page that opened it, or Home when that is not
    one of the report's pages (TICKET-903, ruled 13 Nov 2026)."""
    if key in FACTS:
        return {"href": fact_href(key, lens=False), "title": title_of(key, counted_days)}
    return {"href": "/", "title": "Home"}


def spine(key: str, read: frozenset[str], counted_days: int) -> dict:
    """What a report page draws around itself: the rail, Previous and Next, All pages."""
    return {
        "number": page_number(key),
        "total": len(PAGES),
        "previous": previous_step(key, counted_days),
        "next": next_step(key, counted_days),
        "chapters": [
            {
                "number": c.number,
                "name": c.name,
                "pages": [
                    {
                        "key": f.key,
                        "title": title_of(f.key, counted_days),
                        "number": page_number(f.key),
                        "href": fact_href(f.key),
                        "read": f.key in read,
                        "current": f.key == key,
                    }
                    for f in c.facts
                ],
            }
            for c in CHAPTERS
        ],
    }


# ---------- The trades behind each fact ----------

INLINE_TRADES = 30
"""The longest list a fact page draws. Past this it links to the list instead (TICKET-822).

Long enough for a losing run, the best and worst five, and a busy day, which the tickets
after this one read on the page itself; short enough to keep a fact page a page."""


def trades_behind(key: str, ctx: dict) -> list[mx.Trip]:
    """Every trade a fact is counted from, in the order the trader opened them.

    ctx is scope_facts.record_context(). "unread" is rows, not trades, and
    "not-told" has nothing behind it: both list none here.
    """
    trips: list[mx.Trip] = ctx["trips"]
    if key in ("worst-days", "share"):
        days = {d.trading_day for d in ctx["worst_days"].days}
        return [t for t in mx.same_day_trips(trips) if t.trading_day in days]
    if key == "best-days":
        days = {d.trading_day for d in ctx["best_days"].days}
        return [t for t in mx.same_day_trips(trips) if t.trading_day in days]
    if key == "money":
        ids = {t.trip_id for t in ctx["best"] + ctx["worst"] + ctx["held_past_day"].trips}
        return [t for t in trips if t.trip_id in ids]
    if key == "charges":  # the trades the waterfall counts; the left-out ones are counted apart
        ids = set(ctx["charges"].included)
        return [t for t in trips if t.trip_id in ids]
    if key == "down":
        return mx.subset(trips, ctx["two_losses"].condition_trip_ids)
    if key == "size":
        return mx.subset(trips, list(ctx["size_after"].group_of))
    if key == "back-in":
        return mx.subset(trips, list(ctx["next_trades"].back_in_group_of))
    if key == "same-way":
        return mx.subset(trips, list(ctx["next_trades"].way_ids))
    if key == "next-day":
        return mx.subset(trips, list(ctx["day_after"].group_of))
    if key == "run":
        return mx.subset(trips, ctx["run"].trip_ids)
    if key == "busiest":
        return [t for t in mx.same_day_trips(trips) if t.trading_day == ctx["days"].busiest_day]
    if key in ("math", "clock", "hidden"):
        return mx.same_day_trips(trips)
    if key == "risk":
        return list(trips)
    if key in ("unread", "not-told"):
        return []
    if key == "before":  # the trades either figure was counted from: every one, never a sample
        from services.production.api import before_clicked

        ids = set(before_clicked.view(ctx)["measured_ids"])
        return [t for t in trips if t.trip_id in ids]
    if key == "after":  # the trades whose 30 minutes after the click were measured
        stored = (ctx.get("bars") or {}).get("trades", {})
        return [
            t
            for t in trips
            if (r := stored.get(t.trip_id)) is not None and r["reason"] is None and r["path"]
        ]
    if key == "after-close":  # the losing trades the market came back past the entry on
        from services.production.api import after_closed

        back = set(after_closed.view(ctx)["came_back_ids"])
        return [t for t in trips if t.trip_id in back]
    if key == "held":  # every trade with its times sits in one holding-time row
        return mx.timed_trips(list(trips))
    if key == "strikes":  # every single option: a spread has no one strike
        from services.production.mirror import option_chain

        return [t for t in trips if option_chain.single_option(t) is not None]
    raise KeyError(key)


OUTCOMES = (("Winners", "is_win"), ("Losers", "is_loss"), ("Finished level", "is_scratch"))

RISK_SOURCES = (
    ("Your declared budget", (s.RiskUnitSourceV1.DECLARED_BUDGET,)),
    ("Your stop", (s.RiskUnitSourceV1.DEFINED_STOP,)),
    ("Premium paid", (s.RiskUnitSourceV1.PREMIUM_PAID,)),
    (
        "Stocks, ETFs and futures: no premium to measure against",
        (s.RiskUnitSourceV1.UNAVAILABLE, s.RiskUnitSourceV1.INFERRED_ATR),
    ),
    ("A spread's maximum loss", (s.RiskUnitSourceV1.STRUCTURE_MAX_LOSS,)),
    ("Uncapped: a sold option", (s.RiskUnitSourceV1.UNCAPPED,)),
)
"""As the Mirror's risk table names them; ATR is among "nothing we could use" there too."""


def _money_parts(ctx: dict, shown: list[mx.Trip]) -> list[tuple[str, list[mx.Trip]]]:
    """Best five and worst five in rank order, then what was held (TICKET-818). With under ten
    same-day trades one can be on both lists; a list of every trade counts it once."""
    kept = {t.trip_id for t in shown}
    parts = []
    for title, listed in (
        ("Best five", ctx["best"]),
        ("Worst five", ctx["worst"]),
        ("Held past the day", ctx["held_past_day"].trips),
    ):
        parts.append((title, [t for t in listed if t.trip_id in kept]))
        kept -= {t.trip_id for t in listed}
    return parts


def ranked(trips: list[mx.Trip], ctx: dict) -> list[dict]:
    """One of the money fact's lists, as the trade macro draws it, in the order it was ranked."""
    numbers = {t.trip_id: i for i, t in enumerate(ctx["trips"], start=1)}
    nets = printed(ctx)
    return [trade(t, numbers[t.trip_id], nets) for t in trips]


def groups(key: str, ctx: dict, only: list[mx.Trip] | None = None) -> list[dict]:
    """The trades behind a fact, grouped as the fact reads them, for the trades macro.

    By how a trade ended for the two facts about outcomes, by the hour it was opened
    for the clock, by what it was measured against for risk; by trading day for the
    rest. A group with no trades is left out. `only` narrows it to these of them, as the
    trade list's filters do.
    """
    shown = trades_behind(key, ctx) if only is None else only
    numbers = {t.trip_id: i for i, t in enumerate(ctx["trips"], start=1)}
    if key == "money":
        parts = _money_parts(ctx, shown)
    elif key == "math":
        parts = [(title, [t for t in shown if getattr(t, flag)]) for title, flag in OUTCOMES]
    elif key == "clock":
        # By the hour opened: a trade from a day-level file has no hour (definitions_v1.md).
        shown = [t for t in shown if mx.has_times(t)]
        hours = sorted({t.entry_ts.hour for t in shown})
        books = sorted({mx.trade_book(t) for t in shown})
        if len(books) > 1:  # one book per clock, so the list keeps them apart too
            parts = [
                (
                    f"{book} · {h:02d}:00",
                    [t for t in shown if mx.trade_book(t) == book and t.entry_ts.hour == h],
                )
                for book in books
                for h in hours
            ]
        else:
            parts = [(f"{h:02d}:00", [t for t in shown if t.entry_ts.hour == h]) for h in hours]
    elif key == "risk":
        parts = [
            (title, [t for t in shown if t.risk_unit_source in sources])
            for title, sources in RISK_SOURCES
        ]
    elif key == "held":  # by the holding-time rows the page draws, in their order
        parts = [
            (label, [t for t in shown if mx.held_bucket(t) == k]) for k, label in mx.HELD_BUCKETS
        ]
    elif key == "strikes":  # by the strike cells the page draws, in its order
        from services.production.mirror import option_chain

        marks = ctx.get("option_marks") or {}
        got = option_chain.chain(shown, marks)
        cells = [c for r in got.grid for c in r]
        parts = [(c.label, [t for t in shown if t.trip_id in c.trip_ids]) for c in cells]
        placed = {i for c in cells for i in c.trip_ids}
        parts.append(("Not placed by strike", [t for t in shown if t.trip_id not in placed]))
    elif key == "run":  # a run's days are named by their dates: "Day 1" says nothing (TICKET-820)
        parts = [
            (formatting.day(d), [t for t in shown if t.trading_day == d])
            for d in sorted({t.trading_day for t in shown})
        ]
    else:
        days = sorted({t.trading_day for t in shown})
        # A list of one day names it by its date: "Day 1" says nothing on a page about that day.
        parts = [
            (
                f"Day {i} · {formatting.day(d)}" if len(days) > 1 else formatting.day(d),
                [t for t in shown if t.trading_day == d],
            )
            for i, d in enumerate(days, start=1)
        ]
    # shown is the run's own trades here, so run_story has trades and is never None
    gaps = (
        cast(mx.RunStory, mx.run_story(ctx["trips"], ctx["run"].trip_ids)).gaps
        if key == "run" and shown
        else {}
    )
    nets = printed_for(key, ctx)
    return [
        listed(title, [trade(t, numbers[t.trip_id], nets, gaps.get(t.trip_id)) for t in trips])
        for title, trips in parts
        if trips
    ]


def listed(title: str, rows: list[dict]) -> dict:
    """One list of trade rows for the trades macro. Its total is the sum of its rows as printed,
    so a list adds up to the total beside it to the rupee."""
    return {
        "title": title,
        "trade_count": len(rows),
        "net": sum((r["net"] for r in rows), Decimal(0)),
        "trades": rows,
    }


def trade_nets(trips: list[mx.Trip]) -> dict[str, Decimal]:
    """Each trade's net as every page prints it, by trip id: the one place a trade is rounded.

    Pass the whole record. Day by day, the trades run in the order they closed
    (``mx.day_path``), and a trade is the step between the day's running result before it and
    after it, both as printed (``formatting.printed_parts``): "The day as numbers" rule. So a
    day's trades add up to the day's total as printed, and the trade prints its day page's figure
    on every list, card and sentence that names it, whatever else is on that list.
    """
    by_day: dict[str, list[mx.Trip]] = {}
    for t in trips:
        by_day.setdefault(t.trading_day, []).append(t)
    out: dict[str, Decimal] = {}
    for day_trips in by_day.values():
        before = Decimal(0)
        for p in mx.day_path(day_trips).points:
            out[p.trip.trip_id] = formatting.printed_parts([p.running - before], start=before)[0]
            before = p.running
    return out


def printed_sum(trips: list[mx.Trip], nets: dict[str, Decimal]) -> Decimal:
    """A figure made of these trades, as the trades page it opens totals them: each trade's one
    figure (``trade_nets``, passed as ``nets``) added up, the sum ``listed`` heads a list with.

    Every figure that opens a list of trades is read here, so the figure and the list it opens
    agree to the rupee. Cutting the exact sum once instead lands a few rupees off over many
    trades with paise, with the same count of trades on both pages.
    """
    return sum((nets[t.trip_id] for t in trips), Decimal(0))


def printed(ctx: dict) -> dict[str, Decimal]:
    """The record's trade figures (``trade_nets``): computed once with the context, or here for a
    context made without them."""
    return ctx["printed"] if "printed" in ctx else trade_nets(ctx["trips"])


def book_nets(trips: list[mx.Trip]) -> dict[str, Decimal]:
    """Each trade's figure along its own book's day: ``trade_nets`` over each book's trades
    alone. The figures a view with that book chosen prints, whatever other books the record
    holds, so a book's hour is one figure under All books and with the book chosen."""
    by_book: dict[str, list[mx.Trip]] = {}
    for t in trips:
        by_book.setdefault(mx.trade_book(t), []).append(t)
    out: dict[str, Decimal] = {}
    for book_trips in by_book.values():
        out.update(trade_nets(book_trips))
    return out


BY_BOOK_KEYS = frozenset({"clock"})
"""The facts drawn one book at a time (one clock per book): their trades read ``book_nets``."""


def printed_for(key: str, ctx: dict) -> dict[str, Decimal]:
    """The trade figures a fact's trades list prints: its book's own for a fact drawn one book at
    a time, else the record's (``printed``)."""
    if key in BY_BOOK_KEYS:
        return ctx["book_printed"] if "book_printed" in ctx else book_nets(ctx["trips"])
    return printed(ctx)


def gap_words(seconds: int | None) -> str | None:
    """A row's gap since the last trade's exit, as minutes:seconds (TICKET-820)."""
    if seconds is None:
        return None
    if seconds < 0:
        return "Opened before the last trade closed"
    return f"Back in after {formatting.minutes_seconds(seconds)}"


def trade(
    t: mx.Trip, number: int, nets: dict[str, Decimal] | None = None, gap: int | None = None
) -> dict:
    """One trade as the trades macro draws it.

    The fills under it (B5) are not kept yet (handoff D4), so the fills table is left off.
    `number` is the trade's place in his record: it identifies a row for code and is not
    drawn, because it means nothing to him (TICKET-822). A position of several legs has
    its side, size and prices on each leg, and no premium. `gap` is on a run's rows only.
    `nets` is the record's trade figures (``trade_nets``): the row prints the trade's one figure,
    and a position's legs add up to it (``formatting.printed_parts``). Every page passes its
    record's; left out, the trade is read as a record of its own.
    """
    only_line = t.lines[0] if len(t.lines) == 1 else None
    net = (nets if nets is not None else trade_nets([t]))[t.trip_id]
    legs = formatting.printed_parts([leg.net for leg in t.legs], total=net) if t.legs else []
    return {
        "number": number,
        "instrument": t.instrument,
        "side": only_line.side if only_line else None,
        "qty": only_line.quantity if only_line else None,
        "lots": t.lots if mx.in_lots(t) and only_line else None,  # an option's size; shares: Qty
        # where no lot is known for the contract, its size in units, said as "N units"
        "units": t.units if t.lot_read == mx.LOT_IN_UNITS and only_line else None,
        "lot_read": t.lot_read,
        "entry_price": only_line.entry_price if only_line else None,
        "exit_price": only_line.exit_price if only_line else None,
        "paid": t.premium,
        "result_percent": t.result_percent,
        "day": formatting.day(t.trading_day),
        # A day-level file gives the day and no time: no time is printed, and a trade opened
        # and closed the same day has no hold to say (definitions_v1.md).
        "time_in": t.entry_ts.strftime("%H:%M") if mx.has_times(t) else None,
        "time_out": t.exit_ts.strftime("%H:%M") if mx.has_times(t) else None,
        "held_seconds": t.holding_seconds if mx.has_times(t) or not t.closed_same_day else None,
        "net": net,
        "fill_minutes": [0, t.holding_seconds / 60],
        "fills": [],
        "legs": [
            {
                "label": leg.label,
                "net": leg_net,
                "qty": line.quantity,
                "entry_price": line.entry_price,
                "exit_price": line.exit_price,
            }
            for leg, line, leg_net in zip(t.legs, t.lines, legs, strict=False)
        ],
        "uncapped": t.uncapped,
        "held_to_expiry": t.held_to_expiry,
        "gap": gap_words(gap),
    }


# ---------- What each view reads from the file (TICKET-1464, rikk's gate of 25 Dec) ----------
# Every view and chip Scope shows is tagged here, and only here, with the fields of the file it
# reads. Where the record lacks one, the view stays in its usual place and says "Not in your
# file: <field>": no figure, no invented value, no "not enough trades yet". Each page carries one
# fix line per missing field, naming what fills it for that broker (FIX_LINES). Nothing is
# removed or regrouped; in lists, items missing a field come after the rest.
#
# A view is named by kind: a fact page by its key, a hero screen "hero:<key>", a block on a hero
# screen "block:<key>" (one keyed per book, "quick-0", by its stem), a row or line of Your
# process "process:<key>", a chip on Home "home:<key>". ``fields_of`` raises on an untagged one.

TIMES, CHARGES, STOP = "times", "charges", "stop"

FIELD_WORDS: dict[str, str] = {TIMES: "trade times", CHARGES: "charges", STOP: "stop"}
"""A field as every missing-field state names it, and only here: "Not in your file: trade
times" on a view, "No trade times" on a chip. Universal: never a broker's name (rikk, 25 Dec)."""

NOT_IN_FILE = "Not in your file"
"""The existing state's words; the field follows them."""

_T, _C, _S = frozenset({TIMES}), frozenset({CHARGES}), frozenset({STOP})
_0: frozenset[str] = frozenset()

VIEW_FIELDS: dict[str, frozenset[str]] = {
    # fact pages (FIGURES)
    "hidden": _0,
    "worst-days": _0,
    "best-days": _0,
    "money": _0,
    "charges": _C,
    "math": _0,
    "run": _T,  # a run of losing trades is their order within a day, and the order needs times
    "clock": _T,
    "held": _T,
    "strikes": _0,
    "before": _T,  # the minute before he bought: the minute is a time
    "after": _T,  # how far the price went for and against him after entry
    "down": _T,
    "size": _T,
    "back-in": _T,
    "same-way": _T,
    "next-day": _0,
    "busiest": _0,
    "after-close": _T,
    "unread": _0,
    "risk": _S,
    "not-told": _0,
    "share": _0,
    # hero screens
    "hero:money": _0,
    "hero:clock": _T,
    "hero:wins-and-losses": _0,
    "hero:behaviour": _0,
    "hero:after-loss": _T,  # every decision there is the trade that came next in the day
    # blocks on hero screens
    "block:books": _0,
    "block:days": _0,
    "block:each-book": _0,
    "block:by-hour": _T,
    "block:grid": _T,
    "block:first-30": _T,
    "block:overnight": _0,  # held past the day: opened one day, closed a later one
    "block:story": _T,  # one day told trade by trade, in order
    "block:back-in": _T,
    "block:size": _T,
    "block:same-way": _T,
    "block:down": _T,
    "block:before": _T,
    "block:after": _T,
    "block:after-close": _T,
    "block:bars": _T,
    "block:day-trades": _0,
    "block:busiest": _0,
    "block:next-day": _0,
    "block:run": _T,
    "block:even": _0,
    "block:losers": _0,
    "block:quick": _T,  # closed within 5 minutes: a hold
    "block:too-few": _0,
    "block:carry": _0,
    # Your process: its rows, and a line tagged where it reads more than its row
    "process:risk": _0,
    "process:sizing": _0,
    "process:size-after": _T,
    "process:drawdown": _0,
    "process:day-control": _T,  # "down … at some point" is the order of trades within a day
    "process:usual-losing-day": _0,  # each losing day's total: no time needed
    "process:consistency": _0,
    "process:execution": _T,  # kept points need the hold (45 minutes or more)
    "process:market": _0,
    # Home's ID strip
    "home:style": _T,  # Scalper or Intraday, read from the median hold
    "home:hold": _T,
    "home:hour": _T,
}


def fields_of(view: str) -> frozenset[str]:
    """The fields of the file a view reads. KeyError on a view not tagged above: a new view is
    tagged before it can be shown."""
    if view not in VIEW_FIELDS and view.startswith("block:"):
        head, _, tail = view.rpartition("-")
        if tail.isdigit():
            return VIEW_FIELDS[head]
    return VIEW_FIELDS[view]


def fields_missing(trips) -> frozenset[str]:
    """The fields this record lacks across the record: trade times, where it has trades and not
    one with its times (``metrics.has_times``: a Dhan Global Transactions file alone). Charges
    and the stop are decided by their own pages' states (``scope_facts``)."""
    return _T if trips and not mx.timed_trips(list(trips)) else _0


def missing_for(view: str, missing: frozenset[str]) -> list[str]:
    """The fields a view reads that this record lacks, in FIELD_WORDS order."""
    need = fields_of(view) & missing
    return [f for f in FIELD_WORDS if f in need]


def missing_words(fields) -> str:
    """ "Not in your file: trade times" (two fields joined by "and")."""
    return f"{NOT_IN_FILE}: " + " and ".join(FIELD_WORDS[f] for f in fields)


NO_TIMES_STATE = {"state": "no-times", "missing": missing_words([TIMES])}
"""The no-times state (scope/_state.html), for a block or a part of a page that needs times."""


def short_words(fields) -> str:
    """A chip's value where its field is missing: "No trade times"."""
    return "No " + " and ".join(FIELD_WORDS[f] for f in fields)


def dial_words(fields) -> list[str]:
    """A wedge's two short lines where its field is missing: the chip's words, split in two."""
    words = short_words(fields).lower().split()
    cut = (len(words) + 1) // 2
    return [" ".join(words[:cut]), " ".join(words[cut:])] if len(words) > 1 else words


FIX_LINES: dict[tuple[str, str], tuple[str, str]] = {
    ("dhan", TIMES): ("Connect Dhan to add your trade times ›", "/connect/dhan"),
}
"""The one table of fix lines: by broker and missing field, what fills it there, and where.
Each broker adds its own lines in its own pass; templates read only this, never a broker."""

FIX_ANY: dict[str, tuple[str, str]] = {
    TIMES: ("Upload a file with trade times to add them ›", "/upload"),
    CHARGES: ("Upload a file with charges to add them ›", "/upload"),
    STOP: ("Set your budget so Scope can read your risk ›", "/budget"),  # no broker file has one
}
"""The universal fallback, for an unknown broker or a field its table has no line for."""


def fix_lines(missing, broker: str | None) -> list[dict]:
    """A page's fix lines: one per missing field, each naming what fills it for this broker."""
    out = []
    for f in FIELD_WORDS:
        if f in missing:
            words, href = FIX_LINES.get((broker or "", f)) or FIX_ANY[f]
            out.append({"field": f, "words": words, "href": href})
    return out


# ---------- The file's banner: what the file shows, and the one way to see more ----------

_DHAN_DAYS = (
    "Your Dhan file shows each day's trades, not each trade or its time.",
    "Connect Dhan to see every trade ›",
    "/connect/dhan",
)

FILE_LINES: dict[tuple[str, str], tuple[str, str, str]] = {
    ("dhan", "global"): _DHAN_DAYS,
    ("dhan", "joined"): _DHAN_DAYS,  # both Dhan files, some days only in Global Transactions
}
"""The banner over a page counting a record whose file is not one line per trade, by broker
and file kind: its sentence, its one link's words, and where the link goes. Templates read
only this. It replaces the unit's line on those pages (``units.Unit.line``)."""

FILE_ANY = (
    "Your file shows each day's trades, not each trade or its time.",
    "Upload a file with every trade ›",
    "/upload",
)
"""The universal banner, for a broker or file kind with no line of its own."""

FILE_COVERS = _T
"""The fields the banner's link fills: a page with the banner has no second line for them."""


def _adapter_parts(adapter_id: str | None) -> tuple[str, str]:
    parts = (adapter_id or "").split("_")
    return (parts[0], parts[1]) if len(parts) > 1 else (parts[0], "")


def broker_of(adapter_id: str | None) -> str:
    """The broker a reader is for, by its id ("dhan_global_v1": dhan)."""
    return _adapter_parts(adapter_id)[0]


def file_line(adapter_id: str | None) -> dict:
    """The banner for a record read by this reader ("dhan_global_v1": Dhan, global)."""
    sentence, fix, href = FILE_LINES.get(_adapter_parts(adapter_id)) or FILE_ANY
    return {"sentence": sentence, "fix": fix, "href": href}


def page_fix(missing, adapter_id: str | None, banner: bool) -> list[dict]:
    """A page's fix lines for these missing fields: those the banner's link does not fill
    where the banner shows, else one per field."""
    left = frozenset(missing) - (FILE_COVERS if banner else _0)
    return fix_lines(left, broker_of(adapter_id))


STATE_FIELDS = frozenset({"single-trades", "no-times", "not-in-file"})
"""A fact's states that mean the file lacks a field the fact reads (``scope_facts._state``):
a record of contract-days or with no times, no charge in the file, no stop and no budget."""


def state_missing(key: str, state: str) -> str | None:
    """What a fact in this state says in place of its figure: "Not in your file: <field>"."""
    if state not in STATE_FIELDS or not fields_of(key):
        return None
    return missing_words([f for f in FIELD_WORDS if f in fields_of(key)])
