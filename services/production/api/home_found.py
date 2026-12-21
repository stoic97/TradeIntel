"""Home's end band, "What Scope found": how many report pages found something in his trades,
how many of those he has opened, three questions from the ones he hasn't, and the stale-file line.

Ported from the local prototype ``proto/home-story`` (round 13).

- **N** counts the report pages (``scope_map.PAGES``) whose figure is worked out for him: no empty
  or "not enough trades" state in the facts index every chapter page reads.
- **M** counts the pages of N he has opened in this upload. N and M are read through
  ``for_home`` and nowhere else, so what counts as found or opened (today a ``fact_read`` row)
  changes in one place.
- **Question cards**: unopened pages with a finding, at most one per chapter, a page whose trades
  are a clear minority of his record first; the teaser "Seen in N of your trades" only when N is
  under 60 of 100 of his trades.
- **Stale file**: his last trade closed over 30 days ago.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from services.production.api import fact_reads
from services.production.api import scope_facts as SF
from services.production.api import scope_map as SM

QUESTIONS = 3
"""Question cards at most."""
TEASER_UNDER = 60
"""The teaser shows only when a page's trades are under this many of 100 of his record."""
STALE_DAYS = 30
"""His file is stale once his last trade closed more than this many days ago."""

ASKED = {
    "down": "What did you do after two straight losses?",
    "back-in": "How soon did you trade again after closing?",
    "before": "What did the market do in the minute before you bought?",
    "next-day": "What did you do the day after a big day?",
    "size": "Did your size change after a losing trade?",
    "after": "What did the price do after your entry?",
    "after-close": "What did the price do after you closed?",
    "same-way": "When did you trade the same direction again?",
    "busiest": "What happened on the day you made the most trades?",
    "held": "How long did you hold your trades?",
    "strikes": "Which strikes and expiries did you pick?",
    "hidden": "What don't your broker's statements show?",
    "worst-days": "What happened on your five worst days?",
    "best-days": "What happened on your five best days?",
    "run": "What happened in your longest losing run?",
    "money": "Which trades made and lost you the most?",
    "charges": "How much did charges take from each trade?",
    "math": "How often did you win, and by how much?",
    "clock": "Which hours went best and worst for you?",
}
"""Each report page's title as a question about his own trades (the signed D9 list); a page with
none keeps its own line (``scope_map.PAGE_LINES``). Most striking first: cards are picked in this
order."""


FACT, HERO = "fact", "hero"


@dataclass(frozen=True)
class Page:
    """A page with a finding: a fact page (``/mirror/fact/<key>``) or a hero screen."""

    kind: str  # FACT or HERO
    key: str

    @property
    def href(self) -> str:
        return SM.hero_href(self.key) if self.kind == HERO else SM.fact_href(self.key, lens=False)


@dataclass(frozen=True)
class Found:
    pages: tuple[Page, ...]
    """Every page with a finding for this upload, each once, in the report's order."""
    opened: frozenset[Page]
    """The ones among them he has opened in this upload."""

    @property
    def n(self) -> int:
        return len(self.pages)

    @property
    def m(self) -> int:
        return len(self.opened)

    def is_opened(self, page: Page) -> bool:
        return page in self.opened


def for_home(sess, trader, record, figs: dict | None = None) -> Found:
    """The pages with a finding for this upload (``record.imp``) and which of them he opened:
    the one place Home reads N and M from. A fact page has a finding when its entry in the
    facts index every chapter page reads has no state; "opened" is its ``fact_read`` rows for
    this upload. Same signature and shape as the seam the hero-reads work adds, so Home moves
    to that one (which also counts hero screens) by changing one import."""
    figs = figs if figs is not None else SF.facts(record.context, record.imp)
    pages = tuple(
        Page(FACT, f.key) for f in SM.PAGES if f.key in figs and not figs[f.key].get("state")
    )
    read = {Page(FACT, k) for k in fact_reads.opened(sess, trader, record.imp)}
    return Found(pages, frozenset(p for p in pages if p in read))


def questions(facts: dict, found: Found, total: int) -> list[dict]:
    """Up to three cards from fact pages with a finding he hasn't opened, at most one per
    chapter; pages whose trades are under 60 of 100 of his record first, then the rest."""
    unopened = {p.key: p for p in found.pages if p.kind == FACT and not found.is_opened(p)}
    order = list(ASKED) + [f.key for f in SM.PAGES if f.key not in ASKED]
    cands = []
    for key in order:
        if key not in unopened:
            continue
        count = (facts.get(key) or {}).get("trade_count") or 0
        minority = bool(count) and bool(total) and count * 100 < TEASER_UNDER * total
        chapter, _ = SM.chapter_of(key)
        cands.append(
            {
                "key": key,
                "group": chapter.name,
                "question": ASKED.get(key) or SM.PAGE_LINES.get(key) or key,
                "count": count if minority else None,
                "minority": minority,
                "href": unopened[key].href,
            }
        )
    picked: list[dict] = []
    for want_minority in (True, False):
        for c in cands:
            if len(picked) == QUESTIONS:
                break
            if c["minority"] != want_minority or any(p["group"] == c["group"] for p in picked):
                continue
            picked.append(c)
    return picked


def months_between(a: date, b: date) -> int:
    """About how many months, to the nearest (a month is 30.44 days on average)."""
    return int(Decimal((b - a).days) / Decimal("30.44") + Decimal("0.5"))


def band(
    facts: dict,
    found: Found,
    total: int,
    last_exit: date,
    today: date,
    worst_day: str | None,
    year: int | None,
) -> dict:
    """The end band's view."""
    stale = (today - last_exit).days > STALE_DAYS
    return {
        "n": found.n,
        "m": found.m,
        "questions": questions(facts, found, total),
        "stale": stale,
        "last_exit": last_exit.isoformat(),
        "months": months_between(last_exit, today),
        "worst_day": worst_day if stale else None,
        "year": year,
    }
