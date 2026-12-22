"""The pages Scope found something on for this upload, and which of them he opened: what Home's
"Scope found N things in your trades · M of N opened" counts.

One function, ``for_home``. A page is a fact page (``/mirror/fact/<key>``) or a hero screen
(``/scope/hero/<key>``); each is counted once, however many times and under whatever period or
book he opened it. Nothing here works a figure out: a page has a finding when the page itself
shows one.

* **A fact page** has a finding when its figure is worked out for him: its entry in the facts
  index every chapter page reads (``scope_facts.facts``) has no state (no "not enough trades",
  no empty page), and it is one of the report's pages (``scope_map.PAGES``).
* **A hero screen** has a finding when Home's dial would print its aha: the screen built as its
  route builds it (``heroes.build``), read by home_groups' own rule (``hero_item``; for Wins and
  losses, ``wins_item``), so a screen Home calls "Not enough trades yet" is not counted.

"Opened" is the reads the pages write when served (``fact_reads``), for this upload only, so a
new upload starts at none opened. With no trader (the sample), nothing is opened.
"""

from __future__ import annotations

from dataclasses import dataclass

from services.production.api import fact_reads
from services.production.api import heroes as H
from services.production.api import home_groups as HG
from services.production.api import scope_facts as SF
from services.production.api import scope_map as SM

FACT, HERO = "fact", "hero"


@dataclass(frozen=True)
class Page:
    kind: str  # FACT or HERO
    key: str

    @property
    def href(self) -> str:
        return SM.hero_href(self.key) if self.kind == HERO else SM.fact_href(self.key, lens=False)


@dataclass(frozen=True)
class Found:
    pages: tuple[Page, ...]
    """Every page with a finding for this upload, each once: fact pages in the report's order,
    then hero screens in theirs."""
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


def _hero_has_finding(key: str, record: H.Record) -> bool:
    screen = H.build(key, record)
    group = HG.Group(SM.HERO[key].title, key)
    if key == HG.WINS_AND_LOSSES:
        item = HG.wins_item(group, screen, record.context["book_math"])
    else:
        item = HG.hero_item(group, screen)
    return not item["state"]


def for_home(sess, trader, record: H.Record, figs: dict | None = None) -> Found:
    """The pages with a finding for this upload (``record.imp``), and which of them he opened.

    `record` is the record Home reads, as the hero screens read it. `figs` is the facts index
    for it (``scope_facts.facts``) when the caller has it already. `trader` is None on the
    sample: nothing is opened."""
    figs = figs if figs is not None else SF.facts(record.context, record.imp)
    facts = [Page(FACT, f.key) for f in SM.PAGES if f.key in figs and not figs[f.key].get("state")]
    heroes = [Page(HERO, h.key) for h in SM.HEROES if _hero_has_finding(h.key, record)]
    pages = tuple(dict.fromkeys([*facts, *heroes]))
    read = {Page(FACT, k) for k in fact_reads.opened(sess, trader, record.imp)}
    read |= {Page(HERO, k) for k in fact_reads.opened_heroes(sess, trader, record.imp)}
    return Found(pages, frozenset(p for p in pages if p in read))
