"""Deletion that executes (PRD 3, PRD 10).

The consent screen says: *"The file, every artefact derived from it, and every
Journal. Backups roll off within 30 days, so your data is gone from those too.
What we keep is the record that you consented and the record that you deleted."*
This is the code that has to be worth that sentence.

Three things it is careful about.

**It deletes from a list, and the list is the data-flow map.** Anything holding a
trader's data that is not in ``LOCATIONS`` is a location nobody checks. The map is
in ``docs/runbooks/data-deletion.md`` and the two are meant to be read together.

**A shared file is not deleted twice.** The store is content-addressed by the hash
of the plaintext, so two traders who upload byte-identical exports share one
encrypted blob. Deleting it because one of them asked would delete the other's
file -- silently, since nothing would error until he next opened his record. The
blob goes only when no other trader's row still points at it.

**Insert-only does not mean undeletable.** Those tables refuse UPDATE, so a
correction is a new row; a deletion is not a correction. The guard permits DELETE
deliberately, and a test pins that, because tightening it later would turn this
promise into a silent failure.

What survives, and the consent text says so: the record that he consented, and the
record that he deleted. No name, no trades, no derived figure. The first is
``deletion_consent_kept``: each consent he gave, its version and when, and the id of
the second. His consent ledger itself goes, wording, purpose and account id with it.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, cast

from sqlalchemy import CursorResult, Engine, delete, event, select
from sqlalchemy.orm import Session

from services.production.accounts.file_store import FileStore
from services.production.db import models as m

log = logging.getLogger(__name__)

LOCATIONS = (
    "the application database",
    "the encrypted file store on the server disk",
)
"""Everywhere this code can reach. Backups are the runbook's, not the code's.

Scope's nightly backup holds yesterday's copy of both, and no code of ours can
reach into it. The consent text promises 30 days because that is the retention,
and the runbook is what checks it. Saying so here keeps the gap visible rather
than letting this list imply a completeness it does not have.
"""

RETAINED = (
    "the record that this account consented, and the record that it was deleted. "
    "No name, no trades, no figure derived from them."
)


@dataclass
class Removed:
    """What came out, by table, plus the files that went with it."""

    rows: dict[str, int] = field(default_factory=dict)
    files_deleted: list[str] = field(default_factory=list)
    files_kept_shared: list[str] = field(default_factory=list)

    def record(self, table: str, count: int) -> None:
        if count:
            self.rows[table] = self.rows.get(table, 0) + count

    @property
    def total_rows(self) -> int:
        return sum(self.rows.values())


def _ids(sess: Session, column, where) -> list[int]:
    return list(sess.scalars(select(column).where(where)).all())


def _delete_where(sess: Session, model, where, removed: Removed) -> None:
    # a DELETE's result is a CursorResult, which carries rowcount
    result = cast(CursorResult[Any], sess.execute(delete(model).where(where)))
    removed.record(model.__tablename__, result.rowcount or 0)


def delete_trader(
    sess: Session,
    store: FileStore,
    *,
    trader: m.Trader,
    requested_at: datetime | None = None,
) -> m.DeletionRecord:
    """Remove this trader and everything derived from him. Returns the record.

    Children before parents, so nothing is left pointing at something gone. The
    caller commits, and his stored file goes only when that commit has: until then a
    failure anywhere leaves everything as it was.
    """
    trader_id = trader.id
    requested_at = requested_at or datetime.now(UTC)
    removed = Removed()

    import_ids = _ids(sess, m.Import.id, m.Import.trader_id == trader_id)
    journal_ids = _ids(sess, m.Journal.id, m.Journal.trader_id == trader_id)
    digests = list(
        sess.scalars(select(m.RawFile.sha256).where(m.RawFile.trader_id == trader_id)).all()
    )
    # Read before his ledger goes, written once the deletion record has an id. One
    # transaction, so a failure anywhere keeps the ledger and writes neither.
    consents_given = sess.execute(
        select(m.ConsentEvent.terms_version, m.ConsentEvent.at)
        .where(m.ConsentEvent.trader_id == trader_id, m.ConsentEvent.granted.is_(True))
        .order_by(m.ConsentEvent.at, m.ConsentEvent.id)
    ).all()

    if journal_ids:
        _delete_where(
            sess, m.JournalFieldEntry, m.JournalFieldEntry.journal_id.in_(journal_ids), removed
        )
    _delete_where(sess, m.WtpAnswer, m.WtpAnswer.trader_id == trader_id, removed)
    _delete_where(sess, m.WtpAsked, m.WtpAsked.trader_id == trader_id, removed)
    # Whether he remembered a day (TICKET-906). Before the Journals it points at.
    _delete_where(
        sess, m.JournalRememberAnswer, m.JournalRememberAnswer.trader_id == trader_id, removed
    )
    # What he answered to the day's questions (TICKET-915). Before the Journals it points at.
    _delete_where(sess, m.JournalDayAnswer, m.JournalDayAnswer.trader_id == trader_id, removed)
    _delete_where(sess, m.Journal, m.Journal.trader_id == trader_id, removed)

    # What he said about a whole report (TICKET-825), in his own words.
    _delete_where(sess, m.ReportFeedback, m.ReportFeedback.trader_id == trader_id, removed)
    # His answers to "Does this match your trading?" (B4), reasons first. Before the
    # imports, which each answer points at.
    feedback_ids = _ids(sess, m.ChapterFeedback.id, m.ChapterFeedback.trader_id == trader_id)
    if feedback_ids:
        _delete_where(
            sess,
            m.ChapterFeedbackReason,
            m.ChapterFeedbackReason.feedback_id.in_(feedback_ids),
            removed,
        )
    _delete_where(sess, m.ChapterFeedback, m.ChapterFeedback.trader_id == trader_id, removed)
    # The same question on each hero screen, kept against the screen's key: reasons first.
    hero_ids = _ids(sess, m.HeroFeedback.id, m.HeroFeedback.trader_id == trader_id)
    if hero_ids:
        _delete_where(
            sess, m.HeroFeedbackReason, m.HeroFeedbackReason.feedback_id.in_(hero_ids), removed
        )
        _delete_where(
            sess, m.HeroFeedbackChange, m.HeroFeedbackChange.feedback_id.in_(hero_ids), removed
        )
    _delete_where(sess, m.HeroFeedback, m.HeroFeedback.trader_id == trader_id, removed)
    _delete_where(sess, m.GuessAnswer, m.GuessAnswer.trader_id == trader_id, removed)
    # The leaving card (B7): that it was shown, and his words.
    model: type[Any]  # the loops below run over different tables
    for model in (m.LeavingCardAnswer, m.LeavingCardShown):
        _delete_where(sess, model, model.trader_id == trader_id, removed)

    # The pages he opened, per upload (the dial's reading ring). Before the imports.
    _delete_where(sess, m.FactRead, m.FactRead.trader_id == trader_id, removed)

    # His bar figures (TICKET-999). The market files hold no trader data and stay.
    _delete_where(sess, m.BarFigureJob, m.BarFigureJob.trader_id == trader_id, removed)
    if import_ids:
        for model in (
            m.BarTradeFigure,
            m.BarPathSummary,
            m.BarDayRange,
            m.TripCharge,
            m.Trip,
            m.OpenPosition,
            m.SkippedTrip,
            m.ImportRow,
        ):
            _delete_where(sess, model, model.import_id.in_(import_ids), removed)
    _delete_where(sess, m.Import, m.Import.trader_id == trader_id, removed)

    # A challenge names his rules, so it goes before them; its share link goes with it.
    _delete_where(sess, m.Challenge, m.Challenge.trader_id == trader_id, removed)
    for model in (
        m.TradingDayVersion,
        m.RiskBudgetDeclaration,
        m.DayLimitDeclaration,
        m.BrokerageDeclaration,
        m.DwellEvent,
        m.RuleChoice,
        m.RuleDeclaration,
        m.AdherenceEvent,
        m.PreTradeNote,
        m.ConsentEvent,
        m.ChargeStatement,
        m.BrokerConnection,
        m.BrokerApp,
        m.ColumnMap,
        m.ApiKey,
        m.GoogleSignIn,
        m.RecoveryEmail,
        m.PasswordResetToken,
        m.DayInEmailSent,
        m.RawFile,
    ):
        _delete_where(sess, model, model.trader_id == trader_id, removed)

    _delete_where(sess, m.Trader, m.Trader.id == trader_id, removed)

    sess.flush()
    _remove_files(sess, store, digests, removed)

    record = m.DeletionRecord(
        trader_id=trader_id,
        requested_at=requested_at,
        completed_at=datetime.now(UTC),
        what_removed=json.dumps(
            {
                "rows": removed.rows,
                "files_deleted": len(removed.files_deleted),
                "files_kept_because_another_account_has_the_same_bytes": len(
                    removed.files_kept_shared
                ),
            },
            sort_keys=True,
        ),
        what_retained=RETAINED,
        locations_checked=json.dumps(list(LOCATIONS)),
    )
    sess.add(record)
    sess.flush()
    sess.add_all(
        m.DeletionConsentKept(
            deletion_record_id=record.id, terms_version=version, given_at=given_at
        )
        for version, given_at in consents_given
    )
    sess.flush()
    return record


def remove_demo(sess: Session, store: FileStore, *, trader: m.Trader) -> Removed:
    """Remove his demo upload and everything derived from it (TICKET-842). Caller commits.

    Run when a real upload with trades arrives, before it is written, so the real upload
    is exactly as if the demo had never been there: version 1 of its own account, with
    no day versions or Journal versions behind it, and nothing written on a demo Journal
    carried forward. What is his and not the demo's stays: his account, his consent, his
    own number, his dwell and his words on the leaving card.

    The same children-before-parents order as ``delete_trader``, narrowed to the demo's
    imports, and the same rule for the stored file: the demo's bytes are the same for
    every account that loads it, so the blob stays while anyone else still points at it.
    """
    from services.production import demo  # one name for the demo account, kept with it

    return _remove_imports(sess, store, trader=trader, source_account=demo.ACCOUNT)


def remove_records(sess: Session, store: FileStore, *, trader: m.Trader) -> Removed:
    """Remove every file he sent and everything built from them, and keep his account: his
    sign-in, his consent, his settings and his API keys. Caller commits.

    What the API's delete does, after the figures or at any time. Each upload is read together
    with the files before it, so one file can't be taken out of a record on its own: a delete
    takes the record, exactly as ``remove_demo`` takes the demo's, and the stored bytes go when
    no other account points at them.
    """
    return _remove_imports(sess, store, trader=trader, source_account=None)


def _remove_imports(
    sess: Session, store: FileStore, *, trader: m.Trader, source_account: str | None
) -> Removed:
    """His imports of one account (the demo's), or of every account (None), and everything
    derived from them, children before parents, as ``delete_trader`` orders them."""
    removed = Removed()
    which = m.Import.trader_id == trader.id
    if source_account is not None:
        which = which & (m.Import.source_account == source_account)
    import_ids = _ids(sess, m.Import.id, which)
    if not import_ids:
        return removed
    raw_ids = _ids(sess, m.Import.raw_file_id, m.Import.id.in_(import_ids))
    if source_account is None:
        # Every file he sent: the files read together with an upload too, not only each
        # import's own; a charges statement keeps the file it was read from.
        kept = select(m.ChargeStatement.raw_file_id).where(m.ChargeStatement.trader_id == trader.id)
        raw_ids = _ids(
            sess, m.RawFile.id, (m.RawFile.trader_id == trader.id) & m.RawFile.id.not_in(kept)
        )
    digests = list(sess.scalars(select(m.RawFile.sha256).where(m.RawFile.id.in_(raw_ids))))

    journal_ids = _ids(sess, m.Journal.id, m.Journal.import_id.in_(import_ids))
    if journal_ids:
        model: type[Any]  # the loops below run over different tables
        for model in (
            m.JournalFieldEntry,
            m.WtpAnswer,
            m.WtpAsked,
            m.JournalRememberAnswer,
            m.JournalDayAnswer,
        ):
            _delete_where(sess, model, model.journal_id.in_(journal_ids), removed)
        _delete_where(sess, m.Journal, m.Journal.id.in_(journal_ids), removed)

    feedback_ids = _ids(sess, m.ChapterFeedback.id, m.ChapterFeedback.import_id.in_(import_ids))
    if feedback_ids:
        _delete_where(
            sess,
            m.ChapterFeedbackReason,
            m.ChapterFeedbackReason.feedback_id.in_(feedback_ids),
            removed,
        )
    hero_ids = _ids(sess, m.HeroFeedback.id, m.HeroFeedback.import_id.in_(import_ids))
    if hero_ids:
        _delete_where(
            sess, m.HeroFeedbackReason, m.HeroFeedbackReason.feedback_id.in_(hero_ids), removed
        )
        _delete_where(
            sess, m.HeroFeedbackChange, m.HeroFeedbackChange.feedback_id.in_(hero_ids), removed
        )
    for model in (
        m.ChapterFeedback,
        m.HeroFeedback,
        m.ReportFeedback,
        m.GuessAnswer,
        m.FactRead,
        m.BarFigureJob,
        m.BarTradeFigure,
        m.BarPathSummary,
        m.BarDayRange,
        m.TripCharge,
        m.Trip,
        m.OpenPosition,
        m.SkippedTrip,
        m.ImportRow,
    ):
        _delete_where(sess, model, model.import_id.in_(import_ids), removed)
    days = m.TradingDayVersion.trader_id == trader.id
    if source_account is not None:
        days = days & (m.TradingDayVersion.source_account == source_account)
    _delete_where(sess, m.TradingDayVersion, days, removed)
    # Newest first: a version supersedes only an earlier version.
    for import_id in sorted(import_ids, reverse=True):
        _delete_where(sess, m.Import, m.Import.id == import_id, removed)
    _delete_where(sess, m.RawFile, m.RawFile.id.in_(raw_ids), removed)
    # A challenge counted on the removed days counts nothing once they are gone.
    _delete_where(sess, m.Challenge, m.Challenge.trader_id == trader.id, removed)

    sess.flush()
    _remove_files(sess, store, digests, removed)
    return removed


def _remove_files(sess: Session, store: FileStore, digests: list[str], removed: Removed) -> None:
    """Delete each stored file no other account still points at, once the rows have gone.

    The store is keyed by the hash of the plaintext, so identical exports from two
    traders are one blob on disk. Deleting it for one of them would take the
    other's file with it, and nothing would say so until he opened his record.

    The files go after the commit, never before it. Deleted first, a commit
    that then failed left every row in place pointing at a file that was gone: half a
    deletion, which is the one outcome the page cannot describe. A rollback drops the list.
    """
    going: list[str] = []
    for digest in dict.fromkeys(digests):
        if _still_referenced(sess, digest):
            removed.files_kept_shared.append(digest)
        elif store.exists(digest):
            removed.files_deleted.append(digest)
            going.append(digest)
    if not going:
        return

    def after_commit(committed: Session) -> None:
        pending, going[:] = list(going), []
        bind = cast(Engine, committed.get_bind())  # the app's sessions are bound to an Engine
        with bind.connect() as conn:  # a new upload of the same bytes keeps it
            pending = [d for d in pending if _still_referenced(conn, d) is None]
        for digest in pending:
            try:
                store.delete(digest)
            except OSError:
                log.error(
                    "a stored file could not be removed after its rows were deleted; "
                    "the deletion drill will find it"
                )

    def after_rollback(_rolled_back: Session) -> None:
        going.clear()

    event.listen(sess, "after_commit", after_commit, once=True)
    event.listen(sess, "after_rollback", after_rollback, once=True)


def _still_referenced(conn, digest: str) -> int | None:
    """Whether any account's row still points at this file; a session or a connection."""
    return conn.execute(select(m.RawFile.id).where(m.RawFile.sha256 == digest).limit(1)).scalar()


def nothing_remains(sess: Session, store: FileStore, trader_id: int) -> list[str]:
    """Every place this trader's data is still found. Empty is the point.

    Used by the test suite and by the deletion drill the release gate requires
    (PRD 10, step 3). It asks the database the question the runbook asks a human,
    so the drill checks the same list twice rather than two different ones.
    """
    found: list[str] = []
    model: type[Any]  # the loops below run over different tables
    for model in (
        m.ConsentEvent,
        m.RiskBudgetDeclaration,
        m.DayLimitDeclaration,
        m.BrokerageDeclaration,
        m.ChargeStatement,
        m.BrokerConnection,
        m.BrokerApp,
        m.ColumnMap,
        m.ApiKey,
        m.GoogleSignIn,
        m.RecoveryEmail,
        m.PasswordResetToken,
        m.DayInEmailSent,
        m.RawFile,
        m.Import,
        m.TradingDayVersion,
        m.Journal,
        m.WtpAnswer,
        m.WtpAsked,
        m.DwellEvent,
        m.RuleChoice,
        m.RuleDeclaration,
        m.AdherenceEvent,
        m.PreTradeNote,
        m.ChapterFeedback,
        m.ReportFeedback,
        m.GuessAnswer,
        m.LeavingCardShown,
        m.LeavingCardAnswer,
        m.JournalDayAnswer,
        m.JournalRememberAnswer,
        m.FactRead,
        m.Challenge,
    ):
        if sess.scalars(select(model.id).where(model.trader_id == trader_id).limit(1)).first():
            found.append(model.__tablename__)

    if sess.get(m.Trader, trader_id) is not None:
        found.append("trader")

    journal_ids = _ids(sess, m.Journal.id, m.Journal.trader_id == trader_id)
    if (
        journal_ids
        and sess.scalars(
            select(m.JournalFieldEntry.id)
            .where(m.JournalFieldEntry.journal_id.in_(journal_ids))
            .limit(1)
        ).first()
    ):
        found.append("journal_field_entry")

    import_ids = _ids(sess, m.Import.id, m.Import.trader_id == trader_id)
    if import_ids:
        for model in (m.TripCharge, m.Trip, m.OpenPosition, m.SkippedTrip, m.ImportRow):
            if sess.scalars(
                select(model.id).where(model.import_id.in_(import_ids)).limit(1)
            ).first():
                found.append(model.__tablename__)
    return found
