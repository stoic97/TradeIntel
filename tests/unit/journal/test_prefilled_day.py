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

TICKET-1390 (approved by rikk, 22 Dec 2026) reshapes this list: the day now opens with its taps
one at a time, then "How the day went" marks each trade, in the order opened, with the decisions
above where they stood out (gate 3 of 1390: the same side and the same size are never marked, a
wait of ten minutes or more is not marked, and "closed within 5 min" is said once in the day's
chips when it is most of the day). These tests read those marks; 1240's gates still hold on them.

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
from services.production.journal import fields, recency
from services.production.journal import generate as gen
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

EXPECTED = {
    "d1": ["Closed within 5 min"],
    "d2": ["Switched side", "7 min after the last close", "Bigger size: 2 after 1"],
    "d3": ["Closed within 5 min"],
    "d4": ["Switched side", "Smaller size: 1 after 2", "Held past the day"],
}
"""Hand-worked from the table, each trade's marks in the order the decisions were made. d1's entry
has no prior trip. d2: CE->PE, 7 min after d1's close, 1->2 lots; its 20-min same-day close is the
default. d3: the same side and size are never marked and its wait is 10 min (not marked); closed
in 4 min. d4: PE->CE, 2->1 lots; it has no wait (d3 opened first after d2's close); closed the
next day. Two quick closes of four trades is not most of the day, so each is marked."""

DEFAULTS = ("Closed the same day", "Held longer than five minutes")
"""The two labels the review of 22 Dec 2026 leaves out: same-day and longer are the default."""

BUSY = (  # one day, five 2-minute trades 10 minutes apart, CE and PE in turn, 1 lot each
    ("b1", DAY, time(9, 20), DAY, time(9, 22), "CE", 1, 100, False),
    ("b2", DAY, time(9, 30), DAY, time(9, 32), "PE", 1, -100, False),
    ("b3", DAY, time(9, 40), DAY, time(9, 42), "CE", 1, 100, False),
    ("b4", DAY, time(9, 50), DAY, time(9, 52), "PE", 1, -100, False),
    ("b5", DAY, time(10, 0), DAY, time(10, 2), "CE", 1, 100, False),
)
BUSY_EXPECTED = {  # by hand: b1 has no prior trip; each next one switches side 8 min later
    "b1": [],
    "b2": ["Switched side", "8 min after the last close"],
    "b3": ["Switched side", "8 min after the last close"],
    "b4": ["Switched side", "8 min after the last close"],
    "b5": ["Switched side", "8 min after the last close"],
}
"""Every close is within five minutes (five of five, most of the day), so it is said once in the
chips and on no trade; the same size is never marked."""

DECISION_WORDS = (
    "Switched side",
    "Within a minute of the last close",
    r"\d+ min after the last close",
    r"Bigger size: \d+ after \d+",
    r"Smaller size: \d+ after \d+",
    "Held past the day",
    "Held to expiry",
    "Closed within 5 min",
)
"""Every mark the five ruled types can put on a trade, in 1390's words (D9 on that ticket)."""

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


def _marks(html: str) -> dict[str, list[str]]:
    """Each trade's marks on the timeline, by its trade, in page order."""
    return {
        trip_id: [
            _text(t)
            for t in re.findall(
                r'<span class="jx-tag jx-tag--(?!you)[^"]*">((?:[^<]|<span class="num">[^<]*</span>)*)</span>',
                row,
                re.S,
            )
        ]
        for trip_id, row in re.findall(
            r'<li class="jx-tl__trade" id="trade-([^"]+)">(.*?)</li>', _main(html), re.S
        )
    }


def _chips(html: str) -> str:
    found = re.search(r'<p class="jx-pchips">(.*?)</p>', html, re.S)
    return _text(found.group(1)) if found else ""


def _step_count(html: str) -> int:
    """The day's taps, from the step's "1 of n" (0 when the day asks none)."""
    found = re.search(
        r"Before you see how it ended\s*</span>\s*<span>.*?of.*?(\d+)</span>", html, re.S
    )
    return int(found.group(1)) if found else 0


def _walk(client, journal_id: int) -> list[str]:
    """Answer every step with its first chip; each step's question, in order."""
    asked = []
    for _ in range(6):
        html = client.get(f"/journals/{journal_id}").text
        step = re.search(r'<section class="card jx-step"[^>]*>(.*?)</section>', html, re.S)
        if not step:
            return asked
        asked.append(
            _text(re.search(r'<h2[^>]*id="jx-step-q">(.*?)</h2>', step.group(1), re.S).group(1))
        )
        form = re.search(r'<form[^>]*action="([^"]+)"[^>]*>(.*?)</form>', step.group(1), re.S)
        data = dict(
            re.findall(r'<input type="hidden" name="([^"]+)" value="([^"]*)"', form.group(2))
        )
        name, value = re.search(
            r'<button[^>]*name="([^"]+)" value="([^"]+)"', form.group(2)
        ).groups()
        data[name] = value
        assert client.post(form.group(1), data=data, follow_redirects=False).status_code == 303
    raise AssertionError("the day never opened")


def _open(client, journal_id: int, more: str = "") -> str:
    return client.get(f"/journals/{journal_id}?then=day{more}").text


# ---------- gate 1: each decision on its trade, in time order, nothing typed ----------


def test_each_trade_is_marked_with_the_decisions_his_fills_prove(engine, client):
    html = _open(client, _journal(engine, DAY).id)
    assert _marks(html) == EXPECTED
    assert list(_marks(html)) == ["d1", "d2", "d3", "d4"], "in the order he opened them"


def test_he_types_nothing_to_get_them(engine, client):
    """The day shows them as it opens: no field, and no typed box anywhere on the day."""
    html = _open(client, _journal(engine, DAY).id)
    timeline = re.search(r'<ol class="jx-tl">.*</ol>', _main(html), re.S).group(0)
    assert "<input" not in timeline and "<textarea" not in html


def test_the_same_day_and_longer_than_five_minutes_are_never_listed(engine, client):
    """Review point 1: same-day and longer are the default (d2's close at 09:50 gets no mark)."""
    for day in (DAY, EXPIRY_DAY):
        html = _open(client, _journal(engine, day).id)
        listed = " ".join(w for ws in _marks(html).values() for w in ws)
        for words in DEFAULTS:
            assert words not in listed, (day, words)


def test_the_questions_come_before_the_day(engine, client, monkeypatch):
    """Review point 3, as 1390 shapes it: the pay question and the taps come before the day."""
    from services.production.api import routes_journal

    # This page is the one that asks (DAY is his worst day to date, which is passed over).
    monkeypatch.setattr(routes_journal.wtp, "ask_here", lambda *a, **k: True)
    html = _main(client.get(f"/journals/{_journal(engine, DAY).id}").text)
    assert 'action="/journals/' in html and "/wtp" in html
    assert "jx-tl__trade" not in html, "the trades show before the questions are answered"


def test_the_trades_show_and_closed_within_five_minutes_is_said_once(busy_engine):
    client = _sign_in("prefilled")
    html = _open(client, _journal(busy_engine, DAY).id)
    assert _marks(html) == BUSY_EXPECTED
    assert "5× closed within 5 min" in _chips(html)
    assert "<details" not in html.split('class="jx-tl"', 1)[1].split("</section>", 1)[0]


def test_folding_writes_nothing(busy_engine):
    """Gate 3: opening the day or a trade's link writes no new version and keeps the read mark."""
    client = _sign_in("prefilled")
    journal_id = _journal(busy_engine, DAY).id
    client.get(f"/journals/{journal_id}")
    opened_at = _journal(busy_engine, DAY).opened_at
    client.get(f"/journals/{journal_id}?then=day&trade=b5")
    after = _journal(busy_engine, DAY)
    assert (after.id, after.version_no, after.opened_at) == (journal_id, 1, opened_at)


# ---------- gate 2: three taps at most, and no question asks what a decision states ----------


def test_no_day_question_asks_what_a_listed_decision_states(engine, client):
    journal_id = _journal(engine, DAY).id
    assert _marks(_open(client, journal_id))
    asked = " ".join(_walk(client, journal_id))
    for words in HIDDEN_QUESTIONS:
        assert words not in asked, words


def test_the_day_still_asks_three_taps_at_most(engine, client):
    for day in (DAY, EXPIRY_DAY):
        journal_id = _journal(engine, day).id
        assert _step_count(client.get(f"/journals/{journal_id}").text) <= 3, day
        assert len(_walk(client, journal_id)) <= 3, day


def test_a_trade_held_to_expiry_is_not_asked_how_it_ended(engine, client):
    """T10 marks "Held to expiry", which is one of "How did it end?"'s own answers."""
    journal_id = _journal(engine, EXPIRY_DAY).id
    # T11 does not apply: closed by the exchange
    assert _marks(_open(client, journal_id)) == {"e1": ["Held to expiry"]}
    assert _step_count(client.get(f"/journals/{journal_id}").text) == 3  # the tap is not lost
    assert "How did it end?" not in _walk(client, journal_id)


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
    client.get(f"/journals/{before.id}?then=day&trade=d4")  # a trade's link writes nothing
    again = _open(client, before.id)
    after = _journal(engine, DAY)
    assert _marks(again) == EXPECTED
    assert (after.id, after.version_no, after.opened_at) == (before.id, 1, opened_at)
    assert "Yes" in _text(_main(client.get("/journals/answers").text))
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader).where(m.Trader.login_id == "prefilled")).one()
        assert fields.answers_by_trip(sess, trader)["d1"]["exit_how"] == "stop"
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


def test_every_mark_is_one_of_the_ruled_types_labels(engine, client):
    for day in (DAY, EXPIRY_DAY):
        marks = [w for ws in _marks(_open(client, _journal(engine, day).id)).values() for w in ws]
        assert marks, day
        for mark in marks:
            assert any(re.fullmatch(p, mark) for p in DECISION_WORDS), mark


def test_nothing_about_intent_and_no_result_in_what_is_marked(engine, client):
    html = _open(client, _journal(engine, DAY).id)
    listed = (
        " ".join(w for ws in _marks(html).values() for w in ws).lower() + " " + _chips(html).lower()
    )
    assert listed.strip()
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
        "₹",
    ):
        assert word not in listed, word
