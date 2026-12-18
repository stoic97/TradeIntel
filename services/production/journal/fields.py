"""Journal fields, and the provenance that keeps them honest (PRD 7.4).

Every question on a Journal day is answered by one tap from a fixed list (``CHOICES``), and
none is required. Four earlier fields -- ``planned_sl``, ``rationale``, ``note``,
``stop_existed_at_entry`` -- were typed. They are no longer asked (rikk, 1 Dec
2026: the trader's input is a tap, never typed text, because free text can't be counted or
shown back). What he typed is kept and shown read-only as written before; the Journal's
route refuses a new typed answer (``TYPED``).

Every entry carries ``entered_at`` and a ``capture_phase`` **derived here** from that
timestamp against the trip's own entry and exit. ``record()`` deliberately takes no
phase argument: a caller that could pass one could pass a false one, and the whole
value of the field is that it cannot be claimed.

Why this matters more than it looks. A stop typed on Sunday about Tuesday's trade is
a recollection. The same number entered before the trade is a commitment. The
Experiment loop in v3 asks whether a trader did what he said he would, and that
question is unanswerable if the two are stored identically. In v1 every entry is
``after_close`` by construction -- the Journal exists only after an upload -- so none
of this machinery changes a single v1 figure. It exists so the data collected now is
still usable when it does.

Edits are append-only for the same reason: the first answer is evidence too, and a
changed stop tells you something a single current value cannot.

A later upload that changes a day writes a new version of its Journal. Nothing is copied
onto it, because a copy would claim to have been written then. An answer about a trade is
read by the trade, with one rule (``latest_answers``): the latest answer he gave on any of
his Journals stands, so a trade on its day's Journal and its week's has one answer and is
counted once. A trade's id is a hash of the trade, so an answer follows a trade only while
the trade is the same; one about a trade that changed stays with the trade it was about. A
note about a period is read from that version and the versions before it.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import UTC, datetime
from typing import cast

from sqlalchemy import select
from sqlalchemy.orm import Session

from services.production.db import models as m
from services.shared.schemas import scope_v1 as s

CHOICES: dict[str, tuple[tuple[str, str], ...]] = {
    # The reason list is the one the day questions name; the stop is one question
    # where it was two typed boxes. Their words wait for D9 on the ticket.
    "reason": (
        ("setup", "My setup"),
        ("saw_moving", "Saw it moving, jumped in"),
        ("win_back", "Win back the last one"),
        ("tip", "Someone's call or tip"),
        ("be_in", "Just wanted to be in"),
        ("dont_remember", "Don't remember"),
    ),
    "stop": (
        ("before_entry", "Set before entry"),
        ("in_head", "In my head"),
        ("none", "No stop"),
        ("dont_remember", "Don't remember"),
    ),
    "exit_how": (
        ("stop", "At my stop"),
        ("target", "At my target"),
        ("closed", "I closed it"),
        ("expiry", "Held to expiry"),
        ("dont_remember", "Don't remember"),
    ),
    "target": (
        ("price", "A price I set"),
        ("none", "No target"),
        ("dont_remember", "Don't remember"),
    ),
    "planned": (("yes", "Yes"), ("no", "No"), ("dont_remember", "Don't remember")),
    # Asked only at the end of re-living a trade (TICKET-1162), on its own page reached by a link,
    # never on the Journal day: taps.ORDER doesn't name it, so it is never one of the day's three.
    "again": (("yes", "Yes"), ("no", "No"), ("not_sure", "Not sure")),
}
"""The per-trade questions with fixed answers, one tap each, and no free text. A day asks
three of them at most (journal/taps.py); "again" is never one of them.
They are Journal answers like the stop question, under consent v1's "the Journals written from
those trades", and go with "every Journal" when he deletes."""

QUESTIONS = {
    "reason": "What was the trade?",
    "stop": "Did it have a stop?",
    "exit_how": "How did it end?",
    "target": "Did it have a target?",
    "planned": "Planned before the session?",
    "again": "Would you take it again?",
}
DONT_REMEMBER = "dont_remember"
"""An answer, counted as one, and left out of every rate."""

# TICKET-1162: "again" is never in COUNTED.
COUNTED = ("exit_how", "target", "planned")
"""The answers Your Journals counts against results. The reason and the stop are
not among them: ask, never score (founder, 12 Nov 2026) bars setting a reason against a result.
Nor is "again", the re-live question: whether he would take a trade again is asked, never scored.
"""

TYPED = frozenset({"planned_sl", "rationale", "stop_existed_at_entry", "note"})
"""Typed fields from before the taps-only rule. Kept and shown as written before; never asked
again."""

PER_TRIP_FIELDS = frozenset({"planned_sl", "rationale", "stop_existed_at_entry", *CHOICES})
PER_PERIOD_FIELDS = frozenset({"note"})
KNOWN_FIELDS = PER_TRIP_FIELDS | PER_PERIOD_FIELDS


class UnknownField(Exception):
    """A field name the Journal does not have, or an answer one of its fixed questions doesn't
    offer. Both sets are closed on purpose."""


def capture_phase(
    entered_at: datetime, trip_entry: datetime | None, trip_exit: datetime | None
) -> s.CapturePhase:
    """When this was written, relative to the trade it is about.

    The boundaries belong to the trade: a field filled at the instant of entry was
    not filled *before* it, and one filled at the exit was written while the
    position still existed. Both are DURING_TRADE. Treating either as a commitment
    would be the generous reading, and this field exists to refuse generous
    readings.
    """
    if trip_entry is None or trip_exit is None:
        return s.CapturePhase.AFTER_CLOSE
    if entered_at < trip_entry:
        return s.CapturePhase.BEFORE_ENTRY
    if entered_at <= trip_exit:
        return s.CapturePhase.DURING_TRADE
    return s.CapturePhase.AFTER_CLOSE


def _lineage(sess: Session, journal: m.Journal) -> list[int]:
    """This version and the versions before it. Never the ones after."""
    ids = [journal.id]
    earlier = journal.supersedes
    while earlier is not None:
        ids.append(earlier)
        earlier = sess.scalar(select(m.Journal.supersedes).where(m.Journal.id == earlier))
    return ids


def latest_answers(
    sess: Session, *, trader_id: int, fields: Iterable[str], trip_ids: Iterable[str] | None = None
) -> dict[str, dict[str, m.JournalFieldEntry]]:
    """His answer as it stands to each of these trade questions, by trade: the latest answer
    he gave on any of his Journals. The one rule every count, card and changed answer reads,
    so the stop count, the card and Your Journals never disagree about what he said."""
    query = (
        select(m.JournalFieldEntry)
        .join(m.Journal, m.JournalFieldEntry.journal_id == m.Journal.id)
        .where(
            m.Journal.trader_id == trader_id,
            m.JournalFieldEntry.field.in_(tuple(fields)),
            m.JournalFieldEntry.trip_id.is_not(None),
        )
        .order_by(m.JournalFieldEntry.id)
    )
    if trip_ids is not None:
        query = query.where(m.JournalFieldEntry.trip_id.in_(tuple(trip_ids)))
    out: dict[str, dict[str, m.JournalFieldEntry]] = {}
    for row in sess.scalars(query).all():
        # the query keeps only rows with a trip_id
        out.setdefault(cast(str, row.trip_id), {})[row.field] = row
    return out


def _latest(
    sess: Session, journal: m.Journal, field: str, trip_id: str | None
) -> m.JournalFieldEntry | None:
    if trip_id is not None:
        found = latest_answers(
            sess, trader_id=journal.trader_id, fields=(field,), trip_ids=(trip_id,)
        )
        return found.get(trip_id, {}).get(field)
    return sess.scalars(
        select(m.JournalFieldEntry)
        .where(
            m.JournalFieldEntry.journal_id.in_(_lineage(sess, journal)),
            m.JournalFieldEntry.field == field,
            m.JournalFieldEntry.trip_id.is_(None),
        )
        .order_by(m.JournalFieldEntry.id.desc())
    ).first()


def record(
    sess: Session,
    *,
    journal: m.Journal,
    field: str,
    value: str,
    trip_id: str | None,
    trip_entry: datetime | None = None,
    trip_exit: datetime | None = None,
) -> m.JournalFieldEntry:
    """Record an answer. Never an update: a changed answer is a new row.

    There is no ``capture_phase`` parameter, and there must never be one.
    """
    if field not in KNOWN_FIELDS:
        raise UnknownField(
            f"{field!r} is not a Journal field. The set is closed: {sorted(KNOWN_FIELDS)}"
        )

    if field in CHOICES and value not in {v for v, _ in CHOICES[field]}:
        raise UnknownField(
            f"{value!r} is not an answer to {field!r}: {[v for v, _ in CHOICES[field]]}"
        )

    entered_at = datetime.now(UTC)
    previous = _latest(sess, journal, field, trip_id)
    entry = m.JournalFieldEntry(
        journal_id=journal.id,
        trip_id=trip_id,
        field=field,
        value=value,
        entered_at=entered_at,
        capture_phase=capture_phase(entered_at, trip_entry, trip_exit),
        previous_entry_id=previous.id if previous else None,
    )
    sess.add(entry)
    sess.flush()
    return entry


def current(
    sess: Session, *, journal: m.Journal, field: str, trip_id: str | None
) -> m.JournalFieldEntry | None:
    """His answer as it stands. The earlier ones are still there."""
    return _latest(sess, journal, field, trip_id)


def history(
    sess: Session, *, journal: m.Journal, field: str, trip_id: str | None
) -> list[m.JournalFieldEntry]:
    """Every answer he has given to this field, oldest first: about a trade, on any of his
    Journals; about a period, on this version and the ones before it."""
    if trip_id is not None:
        where = (m.Journal.trader_id == journal.trader_id, m.JournalFieldEntry.trip_id == trip_id)
    else:
        where = (
            m.JournalFieldEntry.journal_id.in_(_lineage(sess, journal)),
            m.JournalFieldEntry.trip_id.is_(None),
        )
    return list(
        sess.scalars(
            select(m.JournalFieldEntry)
            .join(m.Journal, m.JournalFieldEntry.journal_id == m.Journal.id)
            .where(m.JournalFieldEntry.field == field, *where)
            .order_by(m.JournalFieldEntry.id)
        ).all()
    )


def trips_with_a_planned_stop(sess: Session, *, trader_id: int) -> set[str]:
    """Which of his trades have a planned stop recorded, as his latest answer stands.

    The Journal's 'no planned stop recorded on N trades that lost' line counts the
    losses NOT in this set. Counting all losses would tell a trader who recorded
    every stop that he recorded none. A stop given on the day counts on its week.
    """
    answers = latest_answers(sess, trader_id=trader_id, fields=("planned_sl",))
    return {trip_id for trip_id, given in answers.items() if given["planned_sl"].value}


def answers_by_trip(sess: Session, trader: m.Trader) -> dict[str, dict[str, str]]:
    """His answer as it stands to each fixed question, for every trade he has answered, across
    all his Journals. A trade's id is a hash of the trade, so an answer follows it
    from one version of a Journal to the next; the latest answer stands."""
    return {
        # record() always writes a value, so a stored answer is never None
        trip_id: {name: cast(str, row.value) for name, row in given.items()}
        for trip_id, given in latest_answers(sess, trader_id=trader.id, fields=CHOICES).items()
    }
