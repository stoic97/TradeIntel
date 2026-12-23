"""TICKET-839: the losing run and worst-day pages link that day's journal.

Each worst-day block links the journal of its day; the run page links the journal of the
day the run began and asks what the trader remembers. A day with no journal shows no link.
The link opens the newest version. Figures here are synthetic.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime

import pytest
from sqlalchemy import select

from services.production.api import formatting, journal_day
from services.production.db import models as m
from services.production.db.session import make_session
from services.shared.schemas import scope_v1 as s
from tests.helpers.no_claims import CLAIM_PATTERNS, NEVER_USED

WORST = "/mirror/fact/worst-days"
RUN = "/mirror/fact/run"
BLOCK = re.compile(r'<details class="day-block" id="day-([^"]+)">(.*?)</details>', re.DOTALL)
# TICKET-903: the link names the page it came from, so the journal links back.
# TICKET-1150: and it opens the day at its moment, the anchor on the day page.
JOURNAL = re.compile(r'href="/journals/(\d+)\?from=(?:worst-days|run)(?:#[^"]*)?"')
OPENED_AT_THE_MOMENT = re.compile(r'href="/journals/\d+\?from=(?:worst-days|run)(#[^"]*)?"')
# TICKET-1118: "on <day>" for a run inside one day, "from <first> to <last>" once it crosses
# days. The contract fixture's longest run, worked from main.json by hand: 10 losses, 2 on
# 2026-09-04 and 8 on 2026-09-07, so it reads "from 04 Sep 2026 to 07 Sep 2026".
ASKS = re.compile(
    r"You lost (\d+) in a row (?:on (\d{2} \w{3} \d{4})|from (\d{2} \w{3} \d{4}) to \d{2} \w{3} \d{4})"
    r"\. What do you remember\?"
)


def text_of(html: str) -> str:
    return " ".join(re.sub(r"<[^>]+>", " ", html).replace("&#39;", "'").split())


@pytest.fixture(autouse=True)
def looked_back(monkeypatch):
    """TICKET-1405: these pages link a day's Journal at its moment once he has looked back at
    it (no taps left); a day with taps left opens Scope's day page instead, tested below. The
    Journals here are written by hand, so every day is read as looked back at."""
    monkeypatch.setattr(journal_day, "taps_left", lambda *args, **kwargs: 0)


def _journals(engine, *, top: int = 1, skip: set[str] = frozenset()) -> None:
    """A DAY journal for every trading day in the fixture but `skip`; versions 1..top."""
    with make_session(engine) as sess:
        imp = sess.scalars(select(m.Import)).first()
        days = sorted(set(sess.scalars(select(m.Trip.trading_day))) - set(skip))
        for day in days:
            for version in range(1, top + 1):
                sess.add(
                    m.Journal(
                        trader_id=imp.trader_id,
                        import_id=imp.id,
                        unit=s.JournalUnit.DAY,
                        period_start=day,
                        period_end=day,
                        version_no=version,
                        generated_at=datetime.now(UTC),
                        trip_ids="[]",
                        sections="{}",
                    )
                )
        sess.commit()


def _day_of(engine, journal_id: str) -> str:
    with make_session(engine) as sess:
        return sess.get(m.Journal, int(journal_id)).period_start


def blocks(html: str) -> dict[str, str]:
    found = dict(BLOCK.findall(html))
    assert len(found) == 5, "the fixture has five worst days"
    return found


# ---------- Worst-day blocks ----------


def test_each_worst_day_block_links_that_days_journal(client, engine):
    _journals(engine)
    for iso, block in blocks(client.get(WORST).text).items():
        opened = JOURNAL.findall(block)
        assert len(opened) == 1, iso
        assert _day_of(engine, opened[0]) == iso


def test_a_worst_day_without_a_journal_shows_no_link(client, engine):
    """A trader whose journals cover other days: that one block has no link, the rest do."""
    first = next(iter(blocks(client.get(WORST).text)))
    _journals(engine, skip={first})
    for iso, block in blocks(client.get(WORST).text).items():
        assert bool(JOURNAL.search(block)) == (iso != first), iso


def test_with_no_journals_at_all_the_worst_days_page_links_none(client):
    assert not JOURNAL.search(client.get(WORST).text)


def test_a_worst_day_link_opens_its_newest_version(client, engine):
    _journals(engine, top=2)
    with make_session(engine) as sess:
        latest = {j.id for j in sess.scalars(select(m.Journal).where(m.Journal.version_no == 2))}
    opened = {int(i) for i in JOURNAL.findall(client.get(WORST).text)}
    assert opened and opened <= latest


# ---------- The losing run page ----------


def test_the_run_page_links_the_journal_of_the_day_the_run_began_and_asks(client, engine):
    _journals(engine)
    page = client.get(RUN).text
    opened = JOURNAL.findall(page)
    assert len(opened) == 1
    asked = ASKS.search(text_of(page))
    assert asked, "the page asks what the trader remembers"
    assert formatting.day(_day_of(engine, opened[0])) == (asked.group(2) or asked.group(3))
    assert asked.group(1) == "10"
    assert "You lost 10 in a row from 04 Sep 2026 to 07 Sep 2026." in text_of(page)


def test_the_run_page_without_a_journal_for_that_day_shows_no_link_and_no_question(client):
    page = client.get(RUN).text
    assert not JOURNAL.search(page)
    assert not ASKS.search(text_of(page))


def test_the_run_link_opens_the_newest_version(client, engine):
    _journals(engine, top=2)
    with make_session(engine) as sess:
        latest = {j.id for j in sess.scalars(select(m.Journal).where(m.Journal.version_no == 2))}
    opened = {int(i) for i in JOURNAL.findall(client.get(RUN).text)}
    assert opened and opened <= latest


# ---------- The link opens at the day's moment ----------


def test_every_worst_days_and_run_link_opens_the_day_at_its_moment(client, engine):
    """Every link the two pages carry to a Journal ends in the day page's anchor, so the
    other tests here cannot pass on a link that lacks it."""
    _journals(engine)
    for url in (WORST, RUN):
        fragments = OPENED_AT_THE_MOMENT.findall(client.get(url).text)
        assert fragments, f"{url} links no Journal"
        assert set(fragments) == {"#the-moment"}, (url, fragments)


# ---------- No new claim ----------


def test_the_new_words_ask_and_do_not_explain(client, engine):
    _journals(engine)
    for url in (WORST, RUN):
        said = text_of(client.get(url).text).lower()
        for word in NEVER_USED:
            assert not re.search(rf"\b{re.escape(word)}\b", said), (url, word)
        for pattern, why in CLAIM_PATTERNS:
            found = re.search(pattern, said)
            assert found is None, f"{url}: {why}: {found.group(0)!r}"


# ---------- TICKET-1405: a day with taps left opens Scope's day page, every trade on it ----------


def test_a_day_with_taps_left_links_scopes_day_page_not_the_journal(client, engine, monkeypatch):
    """A figure opens its evidence: before he has looked back at a day its Journal day asks its
    taps first and hides the trades, so the worst-days and run pages open Scope's day page."""
    _journals(engine)
    monkeypatch.setattr(journal_day, "taps_left", lambda *args, **kwargs: 2)
    worst = client.get(WORST).text
    assert not JOURNAL.search(worst)
    for iso, block in blocks(worst).items():
        assert f'href="/mirror/day/{iso}"' in block, iso
    run = client.get(RUN).text
    assert not JOURNAL.search(run)
    assert re.search(r'href="/mirror/day/\d{4}-\d{2}-\d{2}"', run)


def test_only_the_days_with_taps_left_move(client, engine, monkeypatch):
    _journals(engine)
    first = next(iter(blocks(client.get(WORST).text)))
    with make_session(engine) as sess:
        first_id = sess.scalars(select(m.Journal.id).where(m.Journal.period_start == first)).one()
    monkeypatch.setattr(
        journal_day, "taps_left", lambda request, sess, trader, journal: int(journal.id == first_id)
    )
    for iso, block in blocks(client.get(WORST).text).items():
        if iso == first:
            assert not JOURNAL.search(block) and f'href="/mirror/day/{iso}"' in block
        else:
            assert len(JOURNAL.findall(block)) == 1, iso


@pytest.mark.parametrize("left", [0, 2])
def test_the_link_reads_open_the_day_whichever_page_it_opens(client, engine, monkeypatch, left):
    """TICKET-1405: one text for both targets, "Open {day} ›" (the Journal at its moment once
    he has looked back at the day, Scope's day page before); never "Your journal for"."""
    _journals(engine)
    monkeypatch.setattr(journal_day, "taps_left", lambda *args, **kwargs: left)
    worst = client.get(WORST).text
    for iso, block in blocks(worst).items():
        assert f"Open {formatting.day(iso)} ›" in text_of(block), iso
    run = client.get(RUN).text
    assert re.search(r"Open \d{2} \w{3} \d{4} ›", text_of(run))
    for page in (worst, run):
        assert "Your journal for" not in page
