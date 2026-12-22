"""TICKET-1240: the day's Journal comes pre-filled with the decisions his fills prove.

Gate (approved by the founder, 18 Dec 2026, comment 18412):
1. [phone] A Journal day lists, under "From your file", the decisions the ledger holds for that
   day, in time order, each in a few words and opening its trade. He types nothing to get them.
2. [phone] The day still asks three taps at most (journal/taps.py), and no question asks what a
   listed decision already states.
3. [test] A day he has read or answered keeps its version, its answers and its read mark when the
   decisions are added: adding them writes no new version of an unchanged day.
4. [test] Each listed decision is a ledger row of a type in the signed catalogue, certain from
   the fills. Nothing about intent is stated, and nothing pairs an answer with a result.

Ruling (rikk as founder, 21 Dec 2026, comment 18916, "1240 Q1: b"): until the ledger lands, list
only T3, T4, T7, T10 (leaving out "settlement not known") and T11 of the signed catalogue
(docs/product/decision_catalogue_v1.md), read from the fills when the page is drawn; nothing is
stored. Hide the day question when a listed decision already states what it asks.

Every trade here is made up. The expected lines are worked by hand from the catalogue's
definitions and the four trades below, not read back from the module that writes them. The
words are new and wait for D9 on the ticket.

The day, in IST, NIFTY options bought (a NIFTY lot is 65 on these dates):
  d1 09:20-09:23  CE  1 lot  -300   hold 3 min
  d2 09:30-09:50  PE  2 lots +400   prior d1 (closed 09:23): 7 min later, CE->PE, 1->2 lots
  d3 10:00-10:04  PE  2 lots -100   prior d2 (closed 09:50): 10 min later, PE->PE, 2->2 lots
  d4 10:02-next day 10:00  CE  1 lot  +200   prior d2 (d3 still open at 10:02): CE after PE,
     2->1 lots; not the first entry after d2 closed (d3 came at 10:00), so no wait (T4).
"""

from __future__ import annotations

import html as htmllib
import re
from datetime import UTC, date, datetime, time, timedelta, timezone
from decimal import Decimal

import pytest
from sqlalchemy import func, select

from services.production.accounts import auth
from services.production.accounts.consent import CURRENT as CONSENT_TEXT
from services.production.db import models as m
from services.production.db.session import make_session
from services.production.journal import generate as gen
from services.production.journal import recency
from services.production.mirror import loader
from services.shared.schemas import scope_v1 as s
from tests.helpers.contracts import give_trips_their_contracts
from tests.helpers.journals import CSRF, PASSWORD, _sign_in, journals_engine

IST = timezone(timedelta(hours=5, minutes=30))
DAY = date(2026, 3, 2)
NEXT = date(2026, 3, 3)
EXPIRY_DAY = date(2026, 3, 4)
TODAY = date(2026, 3, 6)  # every day here is new: no "Do you remember this day?" door
LOT = 65

TRADES = (  # trip id, day opened, opened, day closed, closed, option, lots, net, held to expiry
    ("d1", DAY, time(9, 20), DAY, time(9, 23), "CE", 1, -300, False),
    ("d2", DAY, time(9, 30), DAY, time(9, 50), "PE", 2, 400, False),
    ("d3", DAY, time(10, 0), DAY, time(10, 4), "PE", 2, -100, False),
    ("d4", DAY, time(10, 2), NEXT, time(10, 0), "CE", 1, 200, False),
    ("e1", EXPIRY_DAY, time(10, 0), date(2026, 3, 5), time(15, 30), "CE", 1, -150, True),
)

EXPECTED = [
    "09:23 · Closed the same day · Closed within five minutes",
    "09:30 · The other way from the trade before · Opened 7 min after the trade before closed"
    " · Larger than the trade before: 2 lots after 1",
    "09:50 · Closed the same day · Held longer than five minutes",
    "10:00 · The same way as the trade before · Opened 10 min after the trade before closed"
    " · The same size as the trade before",
    "10:02 · The other way from the trade before · Smaller than the trade before: 1 lot after 2",
    "10:04 · Closed the same day · Closed within five minutes",
    "03 Mar 2026 10:00 · Held past the day · Held longer than five minutes",
]
"""Hand-worked, one line for each moment a decision was made, in time order. d1's entry has no
prior trip, so it lists nothing (T3, T4 and T7 do not apply)."""

DECISION_WORDS = (
    "The same way as the trade before",
    "The other way from the trade before",
    "Opened within a minute of the trade before closing",
    r"Opened \d+ min after the trade before closed",
    "Larger than the trade before: \\d+ lots? after \\d+",
    "The same size as the trade before",
    "Smaller than the trade before: \\d+ lots? after \\d+",
    "Closed the same day",
    "Held past the day",
    "Held to expiry",
    "Closed within five minutes",
    "Held longer than five minutes",
)
"""Every label the five ruled types can list (T3, T4, T7, T10 without "settlement not known",
T11): the catalogue's labels, with a type's "does not apply" never listed."""

HIDDEN_QUESTIONS = ("Your size went from", "Your next trade came", "You switched between")
"""The day questions a listed decision states: the size steps (T7), the wait before the next
trade (T4) and switching sides (T3). day_questions.py writes them; typed here from it."""


def _at(day: date, clock: time) -> datetime:
    return datetime.combine(day, clock, tzinfo=IST).astimezone(UTC)


@pytest.fixture()
def engine(monkeypatch):
    monkeypatch.setattr(recency, "today", lambda: TODAY)
    engine = journals_engine()
    with make_session(engine) as sess:
        trader = m.Trader(
            display_name="Fixture",
            login_id="prefilled",
            created_at=datetime.now(UTC),
            password_hash=auth.hash_password(PASSWORD),
            development_data=True,
        )
        sess.add(trader)
        sess.flush()
        raw = m.RawFile(
            trader_id=trader.id,
            sha256="d" * 64,
            original_name="f.csv",
            size=1,
            stored_path="/tmp/f",
            uploaded_at=datetime.now(UTC),
        )
        sess.add(raw)
        sess.flush()
        imp = m.Import(
            trader_id=trader.id,
            raw_file_id=raw.id,
            source_account="A",
            adapter_id="dhan_tradebook_v1",
            adapter_version="1",
            filemap_version="1",
            code_version="fixturesha",
            outcome=s.ImportOutcome.ACCEPTED_PARTIAL_FIELDS,
            rows_in=len(TRADES) * 2,
            rows_parsed=len(TRADES) * 2,
            rows_excluded=0,
            fees_available=False,
            version_no=1,
            trips_reconstructed=len(TRADES),
            density_default_unit="day",
            export_date="2026-03-06",
            created_at=datetime.now(UTC),
        )
        sess.add(imp)
        sess.flush()
        for trip_id, opened_on, opened, closed_on, closed, kind, lots, net, expired in TRADES:
            sess.add(
                m.Trip(
                    import_id=imp.id,
                    trip_id=trip_id,
                    trading_day=opened_on.isoformat(),
                    exchange="NSE",
                    symbol="NIFTY",
                    segment="OPT",
                    direction="LONG",
                    option_type=kind,
                    strike=Decimal(22000),
                    entry_ts=_at(opened_on, opened),
                    exit_ts=_at(closed_on, closed),
                    quantity=lots * LOT,
                    entry_price=Decimal(100),
                    exit_price=Decimal(100),
                    gross=Decimal(net),
                    fees=Decimal(0),
                    net=Decimal(net),
                    fees_available=False,
                    risk_unit_source=s.RiskUnitSourceV1.PREMIUM_PAID,
                    held_to_expiry=expired,
                )
            )
        give_trips_their_contracts(sess, imp)
        sess.add(
            m.ConsentEvent(
                trader_id=trader.id,
                purpose=s.ConsentPurpose.DIAGNOSIS,
                scope="v1",
                terms_version=CONSENT_TEXT.version,
                granted=True,
                at=datetime.now(UTC),
                method="web",
                wording_shown="x" * 100,
            )
        )
        sess.commit()
        trips, current = loader.load_for(sess, trader)
        gen.generate(sess, trader=trader, imp=current, trips=trips, preference=s.JournalUnit.DAY)
        sess.commit()
    return engine


@pytest.fixture()
def client(engine):
    return _sign_in("prefilled")


def _journal(engine, day: date) -> m.Journal:
    with make_session(engine) as sess:
        return sess.scalars(
            select(m.Journal).where(
                m.Journal.period_start == day.isoformat(), m.Journal.period_end == day.isoformat()
            )
        ).one()


def _main(html: str) -> str:
    return html.split("<main", 1)[1].split("</main>", 1)[0]


def _text(fragment: str) -> str:
    return htmllib.unescape(" ".join(re.sub(r"<[^>]+>", " ", fragment).split()))


def _from_your_file(html: str) -> str:
    """The "From your file" section's HTML, or "" when the page has none."""
    found = re.search(
        r"<section[^>]*>\s*<h2[^>]*>\s*From your file\s*</h2>(.*?)</section>", _main(html), re.S
    )
    return found.group(1) if found else ""


def _decision_links(html: str) -> list[tuple[str, str]]:
    """(href, words) for each listed decision line, in page order."""
    return [
        (htmllib.unescape(href), _text(words))
        for href, words in re.findall(
            r'<a[^>]*href="([^"]*)"[^>]*>(.*?)</a>', _from_your_file(html), re.S
        )
        if "What you have said" not in words
    ]


def _taps_asked(html: str) -> int:
    """The day's one-tap questions on the page: each day question and each card's chip row."""
    main = _main(html)
    return len(re.findall(r'action="[^"]*/day-answer"', main)) + main.count(
        '<fieldset class="journal-chips">'
    )


# ---------- gate 1: listed in time order, each opening its trade, nothing typed ----------


def test_the_day_lists_the_decisions_his_fills_prove_in_time_order(engine, client):
    html = client.get(f"/journals/{_journal(engine, DAY).id}").text
    assert [words for _, words in _decision_links(html)] == EXPECTED


def test_he_types_nothing_to_get_them(engine, client):
    """The first GET of the day shows them: no form, no field, no tap comes first."""
    html = client.get(f"/journals/{_journal(engine, DAY).id}").text
    assert _decision_links(html), "nothing listed on the first read of the day"
    assert "<input" not in _from_your_file(html).split("<form", 1)[0]


def test_each_decision_opens_its_trade(engine, client):
    journal_id = _journal(engine, DAY).id
    html = client.get(f"/journals/{journal_id}").text
    owners = ["d1", "d2", "d2", "d3", "d4", "d3", "d4"]  # by hand, from the table above
    links = _decision_links(html)
    assert len(links) == len(owners)
    for (href, words), trip_id in zip(links, owners, strict=True):
        assert href.endswith(f"#trade-{trip_id}"), (words, href)
        target = client.get(href.split("#", 1)[0] or f"/journals/{journal_id}").text
        card = re.search(rf'<(form|div)[^>]*id="trade-{trip_id}"', _main(target))
        assert card is not None, (words, href)
        # a card folded under "The other trades" is opened by its own link
        before = _main(target)[: card.start()]
        if before.rfind("<details") > before.rfind("</details>"):
            opening = before[before.rfind("<details") :].split(">", 1)[0]
            assert " open" in opening, (words, href)


# ---------- gate 2: three taps at most, and no question asks what a decision states ----------


def test_no_day_question_asks_what_a_listed_decision_states(engine, client):
    html = client.get(f"/journals/{_journal(engine, DAY).id}").text
    assert _decision_links(html)
    for words in HIDDEN_QUESTIONS:
        assert words not in _text(_main(html)), words


def test_the_day_still_asks_three_taps_at_most(engine, client):
    for day in (DAY, EXPIRY_DAY):
        html = client.get(f"/journals/{_journal(engine, day).id}").text
        assert _taps_asked(html) <= 3, day


def test_a_trade_held_to_expiry_is_not_asked_how_it_ended(engine, client):
    """T10 lists "Held to expiry", which is one of "How did it end?"'s own answers."""
    html = client.get(f"/journals/{_journal(engine, EXPIRY_DAY).id}").text
    assert [words for _, words in _decision_links(html)] == [
        "05 Mar 2026 15:30 · Held to expiry",  # T11 does not apply: closed by the exchange
    ]
    assert "How did it end?" not in _text(_main(html))
    assert _taps_asked(html) == 3  # the tap goes to the next question, not lost


# ---------- gate 3: an answered, read day keeps its version, answers and read mark ----------


def test_an_answered_day_keeps_its_version_answers_and_read_mark(engine, client):
    before = _journal(engine, DAY)
    first = client.get(f"/journals/{before.id}").text
    opened_at = _journal(engine, DAY).opened_at
    assert opened_at is not None
    token = CSRF.search(first).group(1)
    key = re.search(r'name="key" value="([^"]+)"', first)
    assert key is not None, "the day asks no question to answer"
    client.post(
        f"/journals/{before.id}/day-answer",
        data={"key": key.group(1), "answer": "yes", "csrf_token": token},
    )
    client.post(
        f"/journals/{before.id}/field",
        data={"trip_id": "d1", "reason": "setup", "csrf_token": token},
    )
    again = client.get(f"/journals/{before.id}").text
    after = _journal(engine, DAY)
    assert [words for _, words in _decision_links(again)] == EXPECTED
    assert (after.id, after.version_no, after.opened_at) == (before.id, 1, opened_at)
    assert "You said: Yes" in _text(_main(again))
    assert 'value="setup" aria-pressed="true"' in again
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader).where(m.Trader.login_id == "prefilled")).one()
        trips, current = loader.load_for(sess, trader)
        gen.generate(sess, trader=trader, imp=current, trips=trips, preference=s.JournalUnit.DAY)
        sess.commit()
        versions = sess.scalar(
            select(func.count())
            .select_from(m.Journal)
            .where(m.Journal.period_start == DAY.isoformat())
        )
    assert versions == 1


# ---------- gate 4: only the ruled types, nothing about intent, no answer beside a result ----


def test_every_listed_decision_is_one_of_the_ruled_types_labels(engine, client):
    for day in (DAY, EXPIRY_DAY):
        html = client.get(f"/journals/{_journal(engine, day).id}").text
        links = _decision_links(html)
        assert links, day
        for _, line in links:
            parts = line.split(" · ")[1:]  # the first part is the moment
            for part in parts:
                assert any(re.fullmatch(p, part) for p in DECISION_WORDS), part


def test_nothing_about_intent_and_no_result_in_what_is_listed(engine, client):
    html = client.get(f"/journals/{_journal(engine, DAY).id}").text
    listed = " ".join(words for _, words in _decision_links(html)).lower()
    assert listed
    for word in (
        "why",
        "revenge",
        "tilt",
        "chase",
        "discipline",
        "plan",
        "fear",
        "greed",
        "impuls",
        "panic",
        "should",
        "mistake",
        "settlement",
    ):
        assert word not in listed, word
    assert "₹" not in listed and "rupee" not in listed
    assert "You said" not in " ".join(words for _, words in _decision_links(html))


def test_a_journal_longer_than_a_day_lists_none(engine, client):
    """A week or ten-trade Journal is not a day: the decisions are a day's."""
    with make_session(engine) as sess:
        longer = sess.scalars(
            select(m.Journal).where(m.Journal.period_start != m.Journal.period_end)
        ).all()
    for journal in longer:
        assert _decision_links(client.get(f"/journals/{journal.id}").text) == []
