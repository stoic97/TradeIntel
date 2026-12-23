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

Review of 22 Dec 2026 (rikk, as founder, revising 18916): T10 lists only "Held past the day" and
"Held to expiry", T11 only "Closed within five minutes", and a moment with nothing left to list
gets no line; each line names its trade with the card head's own instrument words; the day's
questions (915's and the pay question) come before the list, which shows six moments and folds
the rest under "All N moments ›", opened by a ?trade= link to a folded trade.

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
    "09:23 · NIFTY 22000 CE · Closed within five minutes",
    "09:30 · NIFTY 22000 PE · The other way from the trade before"
    " · Opened 7 min after the trade before closed · Larger than the trade before: 2 lots after 1",
    "10:00 · NIFTY 22000 PE · The same way as the trade before"
    " · Opened 10 min after the trade before closed · The same size as the trade before",
    "10:02 · NIFTY 22000 CE · The other way from the trade before"
    " · Smaller than the trade before: 1 lot after 2",
    "10:04 · NIFTY 22000 PE · Closed within five minutes",
    "03 Mar 2026 10:00 · NIFTY 22000 CE · Held past the day",
]
"""Hand-worked, one line for each moment a decision was made, in time order, named by the
trade's instrument as its card head writes it (symbol, strike, option: NIFTY 22000 CE). d1's
entry has no prior trip, so it lists nothing (T3, T4 and T7 do not apply). d2's close at 09:50
was the same day and after more than five minutes: nothing left to list, so no line. d4's close
on the next day lists "Held past the day" only (it was held longer than five minutes)."""

OWNERS = ["d1", "d2", "d3", "d4", "d3", "d4"]
"""The trade each EXPECTED line opens, by hand from the table above."""

DEFAULTS = ("Closed the same day", "Held longer than five minutes")
"""The two labels the review of 22 Dec 2026 leaves out: same-day and longer are the default."""

BUSY = (  # one day, five 2-minute trades 10 minutes apart, CE and PE in turn, 1 lot each
    ("b1", DAY, time(9, 20), DAY, time(9, 22), "CE", 1, 100, False),
    ("b2", DAY, time(9, 30), DAY, time(9, 32), "PE", 1, -100, False),
    ("b3", DAY, time(9, 40), DAY, time(9, 42), "CE", 1, 100, False),
    ("b4", DAY, time(9, 50), DAY, time(9, 52), "PE", 1, -100, False),
    ("b5", DAY, time(10, 0), DAY, time(10, 2), "CE", 1, 100, False),
)
BUSY_EXPECTED = [  # by hand: b1's entry lists nothing; every close is quick; 9 moments
    "09:22 · NIFTY 22000 CE · Closed within five minutes",
    "09:30 · NIFTY 22000 PE · The other way from the trade before"
    " · Opened 8 min after the trade before closed · The same size as the trade before",
    "09:32 · NIFTY 22000 PE · Closed within five minutes",
    "09:40 · NIFTY 22000 CE · The other way from the trade before"
    " · Opened 8 min after the trade before closed · The same size as the trade before",
    "09:42 · NIFTY 22000 CE · Closed within five minutes",
    "09:50 · NIFTY 22000 PE · The other way from the trade before"
    " · Opened 8 min after the trade before closed · The same size as the trade before",
    "09:52 · NIFTY 22000 PE · Closed within five minutes",
    "10:00 · NIFTY 22000 CE · The other way from the trade before"
    " · Opened 8 min after the trade before closed · The same size as the trade before",
    "10:02 · NIFTY 22000 CE · Closed within five minutes",
]

DECISION_WORDS = (
    "The same way as the trade before",
    "The other way from the trade before",
    "Opened within a minute of the trade before closing",
    r"Opened \d+ min after the trade before closed",
    "Larger than the trade before: \\d+ lots? after \\d+",
    "The same size as the trade before",
    "Smaller than the trade before: \\d+ lots? after \\d+",
    "Held past the day",
    "Held to expiry",
    "Closed within five minutes",
)
"""Every label the five ruled types can list (T3, T4, T7, T10 without "settlement not known",
T11): the catalogue's labels, with a type's "does not apply" never listed, and without the two
defaults the review of 22 Dec 2026 leaves out (DEFAULTS)."""

HIDDEN_QUESTIONS = ("Your size went from", "Your next trade came", "You switched between")
"""The day questions a listed decision states: the size steps (T7), the wait before the next
trade (T4) and switching sides (T3). day_questions.py writes them; typed here from it."""


def _at(day: date, clock: time) -> datetime:
    return datetime.combine(day, clock, tzinfo=IST).astimezone(UTC)


@pytest.fixture()
def engine(monkeypatch):
    return _build(monkeypatch, TRADES)


@pytest.fixture()
def busy_engine(monkeypatch):
    return _build(monkeypatch, BUSY)


def _build(monkeypatch, trades):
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
            rows_in=len(trades) * 2,
            rows_parsed=len(trades) * 2,
            rows_excluded=0,
            fees_available=False,
            version_no=1,
            trips_reconstructed=len(trades),
            density_default_unit="day",
            export_date="2026-03-06",
            created_at=datetime.now(UTC),
        )
        sess.add(imp)
        sess.flush()
        for trip_id, opened_on, opened, closed_on, closed, kind, lots, net, expired in trades:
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


def _moments_fold(html: str) -> str:
    """The opening tag of the "All N moments" <details>, or "" when the list does not fold."""
    found = re.search(
        r"(<details[^>]*>)\s*<summary[^>]*>\s*All [^<]*moments", _from_your_file(html)
    )
    return found.group(1) if found else ""


def _card_heads(html: str) -> dict[str, str]:
    """Each card's head as it reads, by its trade."""
    return {
        trip_id: _text(head)
        for trip_id, head in re.findall(
            r'id="trade-([^"]+)".*?<p class="journal-trade__head"><span>(.*?)</span>',
            _main(html),
            re.S,
        )
    }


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
    assert "<input" not in re.sub(r"<form.*?</form>", "", _from_your_file(html), flags=re.S)


def test_each_decision_opens_its_trade(engine, client):
    journal_id = _journal(engine, DAY).id
    html = client.get(f"/journals/{journal_id}").text
    links = _decision_links(html)
    assert len(links) == len(OWNERS)
    for (href, words), trip_id in zip(links, OWNERS, strict=True):
        assert href.endswith(f"#trade-{trip_id}"), (words, href)
        target = client.get(href.split("#", 1)[0] or f"/journals/{journal_id}").text
        card = re.search(rf'<(form|div)[^>]*id="trade-{trip_id}"', _main(target))
        assert card is not None, (words, href)
        # a card folded under "The other trades" is opened by its own link
        before = _main(target)[: card.start()]
        if before.rfind("<details") > before.rfind("</details>"):
            opening = before[before.rfind("<details") :].split(">", 1)[0]
            assert " open" in opening, (words, href)


def test_the_same_day_and_longer_than_five_minutes_are_never_listed(engine, client):
    """Review point 1: same-day and longer are the default; an exit with nothing else gets no
    line (d2's close at 09:50)."""
    for day in (DAY, EXPIRY_DAY):
        html = client.get(f"/journals/{_journal(engine, day).id}").text
        listed = " ".join(words for _, words in _decision_links(html))
        for words in DEFAULTS:
            assert words not in listed, (day, words)
        assert not any(w.startswith("09:50") for w in listed.split(" · ")), day


def test_each_line_names_its_trade_as_its_card_head_does(engine, client):
    """Review point 2: after the moment, the instrument words of the card the line opens."""
    journal_id = _journal(engine, DAY).id
    heads = {}
    for trade in ("", "?trade=d3", "?trade=d4"):  # folded cards show once their fold is open
        heads.update(_card_heads(client.get(f"/journals/{journal_id}{trade}").text))
    html = client.get(f"/journals/{journal_id}").text
    for (_, words), trip_id in zip(_decision_links(html), OWNERS, strict=True):
        instrument = words.split(" · ")[1]  # the first part is the moment
        assert instrument in heads[trip_id].split(" · ")[:2], (words, heads[trip_id])
        assert instrument in ("NIFTY 22000 CE", "NIFTY 22000 PE")  # by hand, from the table


def test_the_questions_come_before_the_list(engine, client, monkeypatch):
    """Review point 3: 915's day question and the pay question sit above the listed moments."""
    from services.production.api import routes_journal

    # This page is the one that asks (DAY is his worst day to date, which is passed over).
    monkeypatch.setattr(routes_journal.wtp, "ask_here", lambda *a, **k: True)
    html = _main(client.get(f"/journals/{_journal(engine, DAY).id}").text)
    first_line = html.find("#trade-")
    assert first_line > 0
    day_question = html.find("/day-answer")
    pay_question = html.find("/wtp")
    assert 0 < day_question < first_line, "the day question is below the list"
    assert 0 < pay_question < first_line, "the pay question is below the list"


def test_six_moments_show_and_the_rest_fold(busy_engine):
    """Review point 3: the first six moments, then the rest under "All 9 moments ›", closed."""
    client = _sign_in("prefilled")
    html = client.get(f"/journals/{_journal(busy_engine, DAY).id}").text
    assert [words for _, words in _decision_links(html)] == BUSY_EXPECTED
    section = _from_your_file(html)
    fold = re.search(r"<details[^>]*>(.*?)</details>", section, re.S)
    assert fold is not None, "the list does not fold"
    assert "All 9 moments ›" in _text(fold.group(1))
    folded = [
        _text(w)
        for _, w in re.findall(r'<a[^>]*href="([^"]*)"[^>]*>(.*?)</a>', fold.group(1), re.S)
    ]
    assert folded == BUSY_EXPECTED[6:]
    assert " open" not in _moments_fold(html)


def test_a_link_to_a_trade_past_the_sixth_opens_the_fold(busy_engine):
    client = _sign_in("prefilled")
    journal_id = _journal(busy_engine, DAY).id
    assert " open" in _moments_fold(client.get(f"/journals/{journal_id}?trade=b5").text)
    # b1's one line is the first: its link leaves the fold shut
    assert _moments_fold(client.get(f"/journals/{journal_id}?trade=b1").text)
    assert " open" not in _moments_fold(client.get(f"/journals/{journal_id}?trade=b1").text)


def test_folding_writes_nothing(busy_engine):
    """Gate 3: showing or folding moments writes no new version and keeps the read mark."""
    client = _sign_in("prefilled")
    journal_id = _journal(busy_engine, DAY).id
    client.get(f"/journals/{journal_id}")
    opened_at = _journal(busy_engine, DAY).opened_at
    client.get(f"/journals/{journal_id}?trade=b5")
    after = _journal(busy_engine, DAY)
    assert (after.id, after.version_no, after.opened_at) == (journal_id, 1, opened_at)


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
    assert (
        [words for _, words in _decision_links(html)]
        == [
            "05 Mar 2026 15:30 · NIFTY 22000 CE · Held to expiry",  # T11 does not apply: closed by the exchange
        ]
    )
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
        # "How did it end?" is the first card question (TICKET-1389).
        data={"trip_id": "d1", "exit_how": "stop", "csrf_token": token},
    )
    client.get(f"/journals/{before.id}?trade=d4")  # a fold opened by a link writes nothing
    again = client.get(f"/journals/{before.id}").text
    after = _journal(engine, DAY)
    assert [words for _, words in _decision_links(again)] == EXPECTED
    assert (after.id, after.version_no, after.opened_at) == (before.id, 1, opened_at)
    assert "You said: Yes" in _text(_main(again))
    assert 'name="exit_how" value="stop" aria-pressed="true"' in again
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
            parts = line.split(" · ")[2:]  # the moment, then the trade's instrument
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
