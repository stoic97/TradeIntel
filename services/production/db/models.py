"""The Scope v1 product tables (design section 3).

Two guarantees are enforced here rather than left to discipline:

**Insert-only.** Every table the PRD or the thesis calls versioned, append-only or a
ledger refuses an UPDATE at the session level. A correction is a new row that points
at what it supersedes. The guard is a mapper event, so it fires whether the update
comes from the ORM or from a Core statement.

**No archetype.** PRD section 3 puts archetypes -- as a field, an inference or a
label -- outside v1. A test walks the metadata and asserts no column is named one.

Money is ``DecimalText`` and timestamps are ``AwareDateTime``; both refuse the wrong
type rather than coercing it. ``trading_day`` is an ISO date string in the instrument
profile's timezone, computed once at import and never recomputed from a timestamp
(definitions_v1.md section 1).
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from sqlalchemy import (
    Boolean,
    Date,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    event,
    false,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from services.production.db.types import AwareDateTime, DecimalText, EnumText
from services.shared.schemas import scope_v1 as s


class InsertOnlyViolation(Exception):
    """An UPDATE against a table whose rows are history. Write a new row instead."""


class Base(DeclarativeBase):
    pass


class _InsertOnly:
    """Marker: rows of this table are never updated (design section 3)."""

    if TYPE_CHECKING:
        __tablename__: str  # every insert-only class is also a mapped table


class Trader(Base):
    __tablename__ = "trader"
    id: Mapped[int] = mapped_column(primary_key=True)
    display_name: Mapped[str] = mapped_column(String(200))
    login_id: Mapped[str] = mapped_column(String(100), unique=True)
    password_hash: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime | None] = mapped_column(AwareDateTime)
    journal_unit_pref: Mapped[str | None] = mapped_column(String(32))
    journal_unit_n: Mapped[int | None] = mapped_column(Integer)
    deletion_state: Mapped[str | None] = mapped_column(String(32))
    development_data: Mapped[bool] = mapped_column(Boolean, default=False)
    # The opt-in "Your day is in" email: off for every trader until he turns it
    # on. Turning it on keeps, on the switch itself, the version of the words he saw and when;
    # nothing is sent without them (notify/day_in.py).
    day_in_email_on: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    day_in_email_wording: Mapped[str | None] = mapped_column(String(32))
    day_in_email_on_at: Mapped[datetime | None] = mapped_column(AwareDateTime)
    # When he was told, once, that his figures now take off calculated charges; None for a
    # trader not told, which is every trader whose figures did not change (charges/record.py).
    charges_told_at: Mapped[datetime | None] = mapped_column(AwareDateTime)


class ConsentEvent(Base, _InsertOnly):
    """Thesis 19.3: one row per consent event, with the exact wording shown.

    A withdrawal is a new row with ``granted`` false, never an edit. A deletion deletes
    these rows with everything else. What survives as proof (thesis 19.4) is
    ``deletion_record`` and one ``deletion_consent_kept`` row per consent he gave: its
    version and when, nothing more.
    """

    __tablename__ = "consent_event"
    id: Mapped[int] = mapped_column(primary_key=True)
    trader_id: Mapped[int] = mapped_column(ForeignKey("trader.id"))
    purpose: Mapped[s.ConsentPurpose] = mapped_column(EnumText(s.ConsentPurpose, 64))
    scope: Mapped[str] = mapped_column(String(64))
    terms_version: Mapped[str] = mapped_column(String(32))
    granted: Mapped[bool] = mapped_column(Boolean)
    at: Mapped[datetime] = mapped_column(AwareDateTime)
    method: Mapped[str] = mapped_column(String(32))
    wording_shown: Mapped[str] = mapped_column(Text)


class BrokerConnection(Base):
    """TICKET-896: the stored key behind a read-only broker pull. One row per trader per broker.

    Kept between visits (ruling B): ``key_expires_at`` is the broker's own expiry, and
    ``last_fetched_at`` is when the last fetch began (None before the first).

    Not insert-only: disconnecting deletes the row, and so does /delete. When the broker's key
    ends or is refused, the key is deleted (``broker_connection.lapse``): the row itself goes too
    when a kept app remembers the account, and otherwise stays with no key, so the accounts list
    can say which account needs reconnecting. The key is held
    encrypted (the same Fernet key as uploaded files) and never logged: only
    ``accounts.broker_connection.store_key`` writes the column and only ``key_for_fetch`` opens it.
    The consent for it
    is a ``broker_pull`` row in the ledger, kept apart from the diagnosis consent.
    """

    # Kept between visits: TICKET-1186.
    __tablename__ = "broker_connection"
    __table_args__ = (
        UniqueConstraint("trader_id", "broker", name="uq_broker_connection_trader_broker"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    trader_id: Mapped[int] = mapped_column(ForeignKey("trader.id"))
    broker: Mapped[str] = mapped_column(String(32))
    token_ciphertext: Mapped[str] = mapped_column(Text)
    connected_at: Mapped[datetime] = mapped_column(AwareDateTime)
    key_expires_at: Mapped[datetime] = mapped_column(AwareDateTime)
    last_fetched_at: Mapped[datetime | None] = mapped_column(AwareDateTime)
    # Step 3's chip: the broker's id for his account, matched at connect (shown masked), and when
    # the fetch now running began (one run at a time).
    account: Mapped[str | None] = mapped_column(String(32))
    fetch_started_at: Mapped[datetime | None] = mapped_column(AwareDateTime)
    # The accounts list: when the last sync that did not finish began, and its kind in one word
    # (``broker_connection.SYNC_FAILED``); both empty once a sync finishes.
    fetch_failed_at: Mapped[datetime | None] = mapped_column(AwareDateTime)
    fetch_failed: Mapped[str | None] = mapped_column(String(16))
    # The earliest India day (YYYY-MM-DD) a fetch brought a trade for: how far back the broker's
    # history reached. Empty until a fetch brings one.
    fetched_from: Mapped[str | None] = mapped_column(String(10))


class BrokerApp(Base):
    """The app a trader made on his broker's developer site, for brokers whose daily sign-in needs
    it (Zerodha's Kite Connect). One row per trader per broker.

    The founder's ruling of 18 Dec 2026 on the broker-connect epic: Scope keeps the app's key and
    secret, encrypted with the same Fernet key as the day's key and never shown, so each morning
    he only signs in. Unlike ``broker_connection`` the row outlives the day's key: it goes when
    he disconnects or deletes his account. ``client_id`` is his broker account's id, the one his
    sign-in must match; it is an account name, not a credential, and pages show its last four
    characters only. Written only by ``accounts.broker_connection.store_app``.

    ``fetched_days`` is the India days a fetch with this app read, as ISO dates separated by
    spaces (``broker_connection.note_fetch_day``): the broker gives an app only the day's trades,
    so a trading day between two of them with no fetch is a day his record may be missing.
    """

    __tablename__ = "broker_app"
    __table_args__ = (UniqueConstraint("trader_id", "broker", name="uq_broker_app_trader_broker"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    trader_id: Mapped[int] = mapped_column(ForeignKey("trader.id"))
    broker: Mapped[str] = mapped_column(String(32))
    client_id: Mapped[str] = mapped_column(String(32))
    key_ciphertext: Mapped[str] = mapped_column(Text)
    secret_ciphertext: Mapped[str] = mapped_column(Text)
    saved_at: Mapped[datetime] = mapped_column(AwareDateTime)
    fetched_days: Mapped[str] = mapped_column(Text, default="", server_default="")
    # The trading days the after-close sync found his day's key ended, in the same form: a day
    # missed unless a later fetch or his tradebook fills it (fetch_gaps). 0046.
    missed_days: Mapped[str] = mapped_column(Text, default="", server_default="")


class ApiKey(Base):
    """A key an account's own system calls Scope's API with (/api/v1).

    Made with a tap on /account and shown once: Scope keeps only its SHA-256, so a key can't be
    read back out of Scope. ``revoked_at`` set means it is refused from the next call. Not
    insert-only: a call sets ``last_used_at``, and /delete removes an account's keys with it. A
    key acts as its account and reads only that account's own trades.
    """

    __tablename__ = "api_key"
    __table_args__ = (
        UniqueConstraint("key_hash", name="uq_api_key_hash"),
        Index("ix_api_key_trader_id", "trader_id"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    trader_id: Mapped[int] = mapped_column(ForeignKey("trader.id"))
    key_hash: Mapped[str] = mapped_column(String(64))
    prefix: Mapped[str] = mapped_column(String(16))
    created_at: Mapped[datetime] = mapped_column(AwareDateTime)
    last_used_at: Mapped[datetime | None] = mapped_column(AwareDateTime)
    revoked_at: Mapped[datetime | None] = mapped_column(AwareDateTime)


class GoogleSignIn(Base):
    """Continue with Google: the Google account an account signs in with, when he chose it.
    One per account, and one account per Google account.

    Found by ``google_sub``, Google's own id for the account, which never changes; never by
    ``email``, which a Google account can change and another account can later hold. The email
    is kept only to show him which Google account it is. Nothing else of Google's is kept: no
    token, no name, no picture. Not insert-only: Disconnect on /account deletes the row, and so
    does /delete.
    """

    __tablename__ = "google_sign_in"
    __table_args__ = (
        UniqueConstraint("google_sub", name="uq_google_sign_in_sub"),
        UniqueConstraint("trader_id", name="uq_google_sign_in_trader"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    trader_id: Mapped[int] = mapped_column(ForeignKey("trader.id"))
    google_sub: Mapped[str] = mapped_column(String(255))
    email: Mapped[str] = mapped_column(String(320))
    created_at: Mapped[datetime] = mapped_column(AwareDateTime)


class RecoveryEmail(Base):
    """Password reset by email: the email an account with a password has given for its reset
    links. One per account. It counts only from ``confirmed_at``, set when he opens the link
    sent to it, so a link never goes to an address he didn't prove is his. A Continue with
    Google sign-up, or a connect with no email here yet, puts Google's verified email here,
    confirmed at once. Used for the reset
    link, and for the "Your day is in" email only if he switches that on. Not insert-only:
    Remove on /account deletes it, and so does /delete.
    """

    __tablename__ = "recovery_email"
    __table_args__ = (UniqueConstraint("trader_id", name="uq_recovery_email_trader"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    trader_id: Mapped[int] = mapped_column(ForeignKey("trader.id"))
    email: Mapped[str] = mapped_column(String(320))
    created_at: Mapped[datetime] = mapped_column(AwareDateTime)
    confirmed_at: Mapped[datetime | None] = mapped_column(AwareDateTime)


class PasswordResetToken(Base):
    """A reset link that has been mailed and not yet used: only the SHA-256 of its token, so a
    copy of the database can't reset anyone's password. It lasts ``recovery.RESET_SECONDS`` from
    ``created_at``. Using it deletes it, and so does a newer link, a change or removal of the
    recovery email, and /delete. Not insert-only."""

    __tablename__ = "password_reset_token"
    __table_args__ = (UniqueConstraint("token_hash", name="uq_password_reset_token_hash"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    trader_id: Mapped[int] = mapped_column(ForeignKey("trader.id"))
    token_hash: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(AwareDateTime)


class DayInEmailSent(Base):
    """A day the "Your day is in" email went out for: one row per day, so a day is
    never mailed twice, and the newest ``sent_at`` keeps it to one email a day. Only the day and
    the Journal it opened; nothing of what the email said. Deleted with his account."""

    __tablename__ = "day_in_email_sent"
    __table_args__ = (
        UniqueConstraint("trader_id", "trading_day", name="uq_day_in_email_sent_day"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    trader_id: Mapped[int] = mapped_column(ForeignKey("trader.id"))
    trading_day: Mapped[str] = mapped_column(String(10))
    journal_id: Mapped[int] = mapped_column(Integer)
    sent_at: Mapped[datetime] = mapped_column(AwareDateTime)


class RiskBudgetDeclaration(Base, _InsertOnly):
    """PRD 5.5. A percentage requires the capital, or no trip has a denominator."""

    __tablename__ = "risk_budget_declaration"
    id: Mapped[int] = mapped_column(primary_key=True)
    trader_id: Mapped[int] = mapped_column(ForeignKey("trader.id"))
    value: Mapped[Decimal] = mapped_column(DecimalText)
    unit: Mapped[str] = mapped_column(String(8))
    capital_amount: Mapped[Decimal | None] = mapped_column(DecimalText)
    effective_from: Mapped[str] = mapped_column(String(10))
    declared_at: Mapped[datetime] = mapped_column(AwareDateTime)
    retrospective: Mapped[bool] = mapped_column(Boolean, default=False)


class DayLimitDeclaration(Base, _InsertOnly):
    """The most he will let a day lose, in rupees, as he declared it (TICKET-974).

    Kept as risk_budget_declaration is: never edited, a new limit is a new row. It counts from
    ``effective_from``, which is the day it was declared in India and never earlier, so trades
    before it are not counted and nothing reads them as if it had been in force.
    """

    __tablename__ = "day_limit_declaration"
    id: Mapped[int] = mapped_column(primary_key=True)
    trader_id: Mapped[int] = mapped_column(ForeignKey("trader.id"))
    value: Mapped[Decimal] = mapped_column(DecimalText)
    effective_from: Mapped[str] = mapped_column(String(10))
    declared_at: Mapped[datetime] = mapped_column(AwareDateTime)


class BrokerageDeclaration(Base, _InsertOnly):
    """His own brokerage per executed order for one broker. Insert-only.

    ``per_order`` None is a clearing declaration: it returns that broker to its published
    plan. The one in force for a broker is the latest by (declared_at, id); earlier ones stay.
    """

    __tablename__ = "brokerage_declaration"
    id: Mapped[int] = mapped_column(primary_key=True)
    trader_id: Mapped[int] = mapped_column(ForeignKey("trader.id"))
    broker: Mapped[str] = mapped_column(String(32))
    per_order: Mapped[Decimal | None] = mapped_column(DecimalText, nullable=True)
    declared_at: Mapped[datetime] = mapped_column(AwareDateTime)


class RawFile(Base, _InsertOnly):
    __tablename__ = "raw_file"
    id: Mapped[int] = mapped_column(primary_key=True)
    trader_id: Mapped[int] = mapped_column(ForeignKey("trader.id"))
    sha256: Mapped[str] = mapped_column(String(64))
    original_name: Mapped[str] = mapped_column(Text)
    size: Mapped[int] = mapped_column(Integer)
    stored_path: Mapped[str] = mapped_column(Text)
    uploaded_at: Mapped[datetime] = mapped_column(AwareDateTime)


class Import(Base, _InsertOnly):
    """One upload's outcome and every version that produced it (PRD 5.3, 9)."""

    __tablename__ = "import"
    id: Mapped[int] = mapped_column(primary_key=True)
    trader_id: Mapped[int] = mapped_column(ForeignKey("trader.id"))
    raw_file_id: Mapped[int] = mapped_column(ForeignKey("raw_file.id"))
    # Every raw file this reading read, oldest first, as a JSON list of ids, when it read
    # more than one (a Groww trader's stocks and F&O files). Empty: ``raw_file_id`` alone.
    reads_files: Mapped[str | None] = mapped_column(Text)
    source_account: Mapped[str] = mapped_column(String(100))
    export_date: Mapped[str | None] = mapped_column(String(10))
    export_date_source: Mapped[str | None] = mapped_column(String(16))
    adapter_id: Mapped[str] = mapped_column(String(64))
    adapter_version: Mapped[str] = mapped_column(String(32))
    filemap_version: Mapped[str] = mapped_column(String(32))
    profile_versions: Mapped[str | None] = mapped_column(Text)
    code_version: Mapped[str] = mapped_column(String(40))
    # Empty means read before this was recorded, so older than any current reading.
    reconstruction_version: Mapped[str | None] = mapped_column(String(32))
    snapshot_digest: Mapped[str | None] = mapped_column(String(64))
    outcome: Mapped[s.ImportOutcome] = mapped_column(EnumText(s.ImportOutcome, 32))
    rejection_text: Mapped[str | None] = mapped_column(Text)
    rows_in: Mapped[int] = mapped_column(Integer)
    rows_parsed: Mapped[int] = mapped_column(Integer)
    rows_excluded: Mapped[int] = mapped_column(Integer)
    fees_available: Mapped[bool] = mapped_column(Boolean)
    partial_fields: Mapped[str | None] = mapped_column(Text)
    trips_reconstructed: Mapped[int] = mapped_column(Integer, default=0)
    trips_refused: Mapped[int] = mapped_column(Integer, default=0)
    density_default_unit: Mapped[str | None] = mapped_column(String(32))
    version_no: Mapped[int] = mapped_column(Integer)
    supersedes_import_id: Mapped[int | None] = mapped_column(ForeignKey("import.id"))
    created_at: Mapped[datetime] = mapped_column(AwareDateTime)


class ImportRow(Base, _InsertOnly):
    """Every row of the export, retained. Nothing is dropped silently (PRD 5.4)."""

    __tablename__ = "import_row"
    id: Mapped[int] = mapped_column(primary_key=True)
    import_id: Mapped[int] = mapped_column(ForeignKey("import.id"))
    row_no: Mapped[int] = mapped_column(Integer)
    raw_text: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16))
    reason: Mapped[str | None] = mapped_column(Text)
    flag: Mapped[s.RowFlag | None] = mapped_column(EnumText(s.RowFlag, 32))
    dup_group: Mapped[str | None] = mapped_column(String(64))
    fill_id: Mapped[str | None] = mapped_column(String(64))


class TradingDayVersion(Base, _InsertOnly):
    """Uploads version days; they never append to them (PRD 5.4)."""

    __tablename__ = "trading_day_version"
    id: Mapped[int] = mapped_column(primary_key=True)
    trader_id: Mapped[int] = mapped_column(ForeignKey("trader.id"))
    source_account: Mapped[str] = mapped_column(String(100))
    trading_day: Mapped[str] = mapped_column(String(10))
    import_id: Mapped[int] = mapped_column(Integer)
    rows_before: Mapped[int] = mapped_column(Integer)
    rows_after: Mapped[int] = mapped_column(Integer)
    diff: Mapped[s.DayDiff] = mapped_column(EnumText(s.DayDiff, 16))
    day_shrank: Mapped[bool] = mapped_column(Boolean, default=False)
    superseded_by: Mapped[int | None] = mapped_column(Integer)


class Trip(Base, _InsertOnly):
    __tablename__ = "trip"
    id: Mapped[int] = mapped_column(primary_key=True)
    import_id: Mapped[int] = mapped_column(ForeignKey("import.id"))
    trip_id: Mapped[str] = mapped_column(String(64))
    trading_day: Mapped[str] = mapped_column(String(10))
    exchange: Mapped[str | None] = mapped_column(String(16))
    symbol: Mapped[str | None] = mapped_column(String(64))
    segment: Mapped[str | None] = mapped_column(String(8))
    direction: Mapped[str | None] = mapped_column(String(8))
    entry_ts: Mapped[datetime | None] = mapped_column(AwareDateTime)
    exit_ts: Mapped[datetime | None] = mapped_column(AwareDateTime)
    quantity: Mapped[int | None] = mapped_column(Integer)
    entry_price: Mapped[Decimal | None] = mapped_column(DecimalText)
    exit_price: Mapped[Decimal | None] = mapped_column(DecimalText)
    gross: Mapped[Decimal] = mapped_column(DecimalText)
    fees: Mapped[Decimal] = mapped_column(DecimalText)
    net: Mapped[Decimal] = mapped_column(DecimalText)
    fees_available: Mapped[bool] = mapped_column(Boolean)
    ctr_risk_source: Mapped[str | None] = mapped_column(String(32))
    risk_unit_value: Mapped[Decimal | None] = mapped_column(DecimalText)
    risk_unit_source: Mapped[s.RiskUnitSourceV1] = mapped_column(EnumText(s.RiskUnitSourceV1, 32))
    risk_budget_ref: Mapped[int | None] = mapped_column(ForeignKey("risk_budget_declaration.id"))
    position_id: Mapped[str | None] = mapped_column(String(64))
    """The position this leg is part of, when it has more than one leg (Annex H). Null
    is a position of its own, which is every trip of an import made before Annex H."""
    option_type: Mapped[str | None] = mapped_column(String(2))
    strike: Mapped[Decimal | None] = mapped_column(DecimalText)
    uncapped: Mapped[bool | None] = mapped_column(Boolean)
    """Whether its position can lose without limit. Kept apart from risk_unit_source, which
    says what it is measured against: a budget changes that, and does not cap the loss."""
    held_to_expiry: Mapped[bool | None] = mapped_column(Boolean)
    """An option no row closed, settled by the exchange at expiry. None on every
    trip stored before it was kept, none of which was."""
    occurrence: Mapped[int] = mapped_column(Integer, default=1)
    """Which occurrence of an identical trip this is, within one import.

    trip_id is a content hash (ctr_v1), so two genuinely identical trades -- the same
    contract, direction, times, quantity and prices -- share one. That happens when a
    trader repeats a trade and when a file repeats a block, and PRD 5.4 forbids
    dropping either. The constraint stays, widened by this column: identical trips
    are distinguishable rows, while writing the same occurrence twice still collides.
    """

    __table_args__ = (UniqueConstraint("import_id", "trip_id", "occurrence"),)


class TripCharge(Base, _InsertOnly):
    """What one trip was charged and where that came from (TICKET-995).

    Kept as the import computed it, so "where the money went" reads it back rather than
    working it out again. One row per component when the charges were calculated
    (BROKERAGE, STT, CTT, EXCHANGE, SEBI, STAMP, GST, IPFT); one row with no component for
    any other source (``tradebook``, ``statement``, ``not_priced``, ``none``), except that a
    ``not_priced`` row keeps in ``component`` why the pricing step could not price it
    (``charges.compute.WHY``). One stored before that was kept has none.
    """

    __tablename__ = "trip_charge"
    id: Mapped[int] = mapped_column(primary_key=True)
    import_id: Mapped[int] = mapped_column(ForeignKey("import.id"))
    trip_row_id: Mapped[int] = mapped_column(ForeignKey("trip.id"))
    source: Mapped[str] = mapped_column(String(16))
    component: Mapped[str | None] = mapped_column(String(16))
    amount: Mapped[Decimal | None] = mapped_column(DecimalText)


class OpenPosition(Base, _InsertOnly):
    __tablename__ = "open_position"
    id: Mapped[int] = mapped_column(primary_key=True)
    import_id: Mapped[int] = mapped_column(ForeignKey("import.id"))
    description: Mapped[str] = mapped_column(Text)


class SkippedTrip(Base, _InsertOnly):
    __tablename__ = "skipped_trip"
    id: Mapped[int] = mapped_column(primary_key=True)
    import_id: Mapped[int] = mapped_column(ForeignKey("import.id"))
    reason: Mapped[str] = mapped_column(Text)
    detail: Mapped[str | None] = mapped_column(Text)


class Journal(Base, _InsertOnly):
    """Immutable once written; a correction is a new version (PRD 7.2)."""

    __tablename__ = "journal"
    id: Mapped[int] = mapped_column(primary_key=True)
    trader_id: Mapped[int] = mapped_column(ForeignKey("trader.id"))
    import_id: Mapped[int] = mapped_column(ForeignKey("import.id"))
    unit: Mapped[s.JournalUnit] = mapped_column(EnumText(s.JournalUnit, 32))
    period_start: Mapped[str] = mapped_column(String(10))
    period_end: Mapped[str] = mapped_column(String(10))
    version_no: Mapped[int] = mapped_column(Integer)
    supersedes: Mapped[int | None] = mapped_column(Integer)
    generated_at: Mapped[datetime] = mapped_column(AwareDateTime)
    opened_at: Mapped[datetime | None] = mapped_column(AwareDateTime)
    trip_ids: Mapped[str] = mapped_column(Text)
    sections: Mapped[str] = mapped_column(Text)


class JournalFieldEntry(Base, _InsertOnly):
    """PRD 7.4: capture_phase is derived from entered_at, never chosen."""

    __tablename__ = "journal_field_entry"
    id: Mapped[int] = mapped_column(primary_key=True)
    journal_id: Mapped[int] = mapped_column(ForeignKey("journal.id"))
    trip_id: Mapped[str | None] = mapped_column(String(64))
    field: Mapped[str] = mapped_column(String(32))
    value: Mapped[str | None] = mapped_column(Text)
    entered_at: Mapped[datetime] = mapped_column(AwareDateTime)
    capture_phase: Mapped[s.CapturePhase] = mapped_column(EnumText(s.CapturePhase, 32))
    previous_entry_id: Mapped[int | None] = mapped_column(Integer)


class WtpAnswer(Base, _InsertOnly):
    __tablename__ = "wtp_answer"
    id: Mapped[int] = mapped_column(primary_key=True)
    trader_id: Mapped[int] = mapped_column(ForeignKey("trader.id"))
    journal_id: Mapped[int] = mapped_column(ForeignKey("journal.id"))
    answer: Mapped[str] = mapped_column(String(16))
    free_text: Mapped[str | None] = mapped_column(Text)
    uploads_so_far: Mapped[int] = mapped_column(Integer)
    days_since_first_upload: Mapped[int] = mapped_column(Integer)
    asked_at: Mapped[datetime] = mapped_column(AwareDateTime)
    day_net_sign: Mapped[int | None] = mapped_column(Integer)
    """1, -1 or 0: the sign of the net of the day the answer was given on, so
    winning-day and losing-day answers can be read apart. Empty on answers given before it, and
    where none of his trades on the day could be read."""


class WtpAsked(Base, _InsertOnly):
    """Which Journal the willingness-to-pay question was put on. It is asked there and nowhere
    else: this row is the "asked once" flag, written when the question is first drawn."""

    __tablename__ = "wtp_asked"
    id: Mapped[int] = mapped_column(primary_key=True)
    trader_id: Mapped[int] = mapped_column(ForeignKey("trader.id"), unique=True)
    journal_id: Mapped[int] = mapped_column(ForeignKey("journal.id"))
    asked_at: Mapped[datetime] = mapped_column(AwareDateTime)


class ChapterFeedback(Base, _InsertOnly):
    """B4: "Does this match your trading?" under chapters 1-3 (handoff 9).

    One answer per chapter per trader: the unique constraint holds it, so a second
    tap cannot quietly become a second vote. The import is the record he was
    looking at when he answered, so an answer can be read against the figures it
    was about.
    """

    __tablename__ = "chapter_feedback"
    __table_args__ = (UniqueConstraint("trader_id", "chapter"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    trader_id: Mapped[int] = mapped_column(ForeignKey("trader.id"))
    chapter: Mapped[int] = mapped_column(Integer)
    answer: Mapped[str] = mapped_column(String(16))
    import_id: Mapped[int] = mapped_column(ForeignKey("import.id"))
    answered_at: Mapped[datetime] = mapped_column(AwareDateTime)


class ChapterFeedbackReason(Base, _InsertOnly):
    """The optional reason after "Wrong" - its own row, because it comes later and
    an answer is never edited. At most one per answer."""

    __tablename__ = "chapter_feedback_reason"
    id: Mapped[int] = mapped_column(primary_key=True)
    feedback_id: Mapped[int] = mapped_column(ForeignKey("chapter_feedback.id"), unique=True)
    reason: Mapped[str] = mapped_column(String(32))
    given_at: Mapped[datetime] = mapped_column(AwareDateTime)


class HeroFeedback(Base, _InsertOnly):
    """The question "Does this match your trading?" on a hero screen, as a chapter asks it (B4).

    One answer per screen per trader per upload, kept against the screen's key (scope_map.HEROES)
    and the import he was looking at when he answered: each upload is a new reading, asked again
    (ruling (c), 20 Dec 2026). The row is never changed; a change is a HeroFeedbackChange."""

    __tablename__ = "hero_feedback"
    __table_args__ = (UniqueConstraint("trader_id", "screen", "import_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    trader_id: Mapped[int] = mapped_column(ForeignKey("trader.id"))
    screen: Mapped[str] = mapped_column(String(32))
    answer: Mapped[str] = mapped_column(String(16))
    import_id: Mapped[int] = mapped_column(ForeignKey("import.id"))
    answered_at: Mapped[datetime] = mapped_column(AwareDateTime)


class HeroFeedbackReason(Base, _InsertOnly):
    """The optional reason after "Wrong" on a hero screen: its own row, at most one."""

    __tablename__ = "hero_feedback_reason"
    id: Mapped[int] = mapped_column(primary_key=True)
    feedback_id: Mapped[int] = mapped_column(ForeignKey("hero_feedback.id"), unique=True)
    reason: Mapped[str] = mapped_column(String(32))
    given_at: Mapped[datetime] = mapped_column(AwareDateTime)


class HeroFeedbackChange(Base, _InsertOnly):
    """A change to the answer on a hero screen for one upload ("Change"), kept with its time.
    The latest stands; the first answer and every change before it are kept."""

    __tablename__ = "hero_feedback_change"
    id: Mapped[int] = mapped_column(primary_key=True)
    feedback_id: Mapped[int] = mapped_column(ForeignKey("hero_feedback.id"), index=True)
    answer: Mapped[str] = mapped_column(String(16))
    changed_at: Mapped[datetime] = mapped_column(AwareDateTime)


class ReportFeedback(Base, _InsertOnly):
    """TICKET-825: "Does this match your trading?" about a whole report, with a note.

    One route for what a trader says is wrong: trading_day is empty for the whole
    report and is there for TICKET-817's "Is this day wrong?". One answer per report,
    so a new upload, being a new report, asks again.
    """

    __tablename__ = "report_feedback"
    __table_args__ = (UniqueConstraint("trader_id", "import_id", "trading_day"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    trader_id: Mapped[int] = mapped_column(ForeignKey("trader.id"))
    import_id: Mapped[int] = mapped_column(ForeignKey("import.id"))
    trading_day: Mapped[str] = mapped_column(String(10), default="")
    answer: Mapped[str] = mapped_column(String(16))
    note: Mapped[str | None] = mapped_column(Text)
    answered_at: Mapped[datetime] = mapped_column(AwareDateTime)


class GuessAnswer(Base, _InsertOnly):
    """B6: the trader's guess, before the reveal shows him his five worst days.

    One per trader, ever: a guess made after seeing the answer is not a guess. The
    label is one of the frozen set (TR-009) or "unknown" for "I don't know". The
    import is the record the reveal then showed him.
    """

    __tablename__ = "guess_answer"
    id: Mapped[int] = mapped_column(primary_key=True)
    trader_id: Mapped[int] = mapped_column(ForeignKey("trader.id"), unique=True)
    answer: Mapped[str] = mapped_column(String(32))
    labels_version: Mapped[str] = mapped_column(String(32))
    import_id: Mapped[int] = mapped_column(ForeignKey("import.id"))
    answered_at: Mapped[datetime] = mapped_column(AwareDateTime)


class LeavingCardShown(Base, _InsertOnly):
    """B7: that the leaving card was shown to this trader. It is shown once, ever:
    this row is the "shown once" flag, written when the card is drawn, so a card he
    scrolls past is not shown again."""

    __tablename__ = "leaving_card_shown"
    id: Mapped[int] = mapped_column(primary_key=True)
    trader_id: Mapped[int] = mapped_column(ForeignKey("trader.id"), unique=True)
    copy_version: Mapped[str] = mapped_column(String(32))
    shown_at: Mapped[datetime] = mapped_column(AwareDateTime)


class LeavingCardAnswer(Base, _InsertOnly):
    """B7: what he did with the leaving card - his answer in his own words, or
    "Not now". One per trader, never edited. The words are his, so deletion takes
    them with everything else."""

    __tablename__ = "leaving_card_answer"
    id: Mapped[int] = mapped_column(primary_key=True)
    trader_id: Mapped[int] = mapped_column(ForeignKey("trader.id"), unique=True)
    outcome: Mapped[str] = mapped_column(String(16))  # answered | dismissed
    answer: Mapped[str | None] = mapped_column(Text)
    copy_version: Mapped[str] = mapped_column(String(32))
    answered_at: Mapped[datetime] = mapped_column(AwareDateTime)


class JournalRememberAnswer(Base, _InsertOnly):
    """TICKET-906: his answer to "Do you remember this day?", with the day's age.

    One per trader per trading day, never edited: the first stands, so a later version of
    that day's Journal does not ask again. A fixed answer, yes or no, counted - never a
    typed word, so consent v1 is untouched. The day's age (calendar days from the trading
    day to the answer, in IST) is what lets NEW_DAY_WITHIN_DAYS be checked against what
    traders say. Deletion takes it with everything else of his.
    """

    __tablename__ = "journal_remember_answer"
    __table_args__ = (UniqueConstraint("trader_id", "trading_day"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    trader_id: Mapped[int] = mapped_column(ForeignKey("trader.id"))
    journal_id: Mapped[int] = mapped_column(ForeignKey("journal.id"))
    trading_day: Mapped[str] = mapped_column(String(10))
    answer: Mapped[str] = mapped_column(String(3))
    day_age_days: Mapped[int] = mapped_column(Integer)
    answered_at: Mapped[datetime] = mapped_column(AwareDateTime)


class JournalDayAnswer(Base, _InsertOnly):
    """TICKET-915: his answer to one of the day's questions, with the words he saw.

    A fixed answer (yes, no or wrong), never a typed word, so consent v1 is untouched. A
    changed answer is a new row: the rows are his history to read back. Never paired with an
    outcome, counted by result or ranked anywhere (founder, 12 Nov 2026; Pawan, 17 Nov).
    Deletion takes it with everything else of his.
    """

    __tablename__ = "journal_day_answer"
    id: Mapped[int] = mapped_column(primary_key=True)
    trader_id: Mapped[int] = mapped_column(ForeignKey("trader.id"))
    journal_id: Mapped[int] = mapped_column(ForeignKey("journal.id"))
    trading_day: Mapped[str] = mapped_column(String(10))
    question_key: Mapped[str] = mapped_column(String(32))
    question_text: Mapped[str] = mapped_column(Text)
    answer: Mapped[str] = mapped_column(String(5))
    answered_at: Mapped[datetime] = mapped_column(AwareDateTime)


class FactRead(Base, _InsertOnly):
    """That he opened a report page, once per upload: what the dial's ring reads.

    Written on the server when the page is served, so "read" never waits on a script. Keyed to
    the upload, so a new upload starts unread; the period and book he was looking through are
    kept beside it. Deletion takes it with everything else of his."""

    __tablename__ = "fact_read"
    __table_args__ = (UniqueConstraint("trader_id", "import_id", "fact_key", "period", "book"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    trader_id: Mapped[int] = mapped_column(ForeignKey("trader.id"))
    import_id: Mapped[int] = mapped_column(ForeignKey("import.id"))
    fact_key: Mapped[str] = mapped_column(String(32))
    period: Mapped[str] = mapped_column(String(16))
    book: Mapped[str] = mapped_column(String(64))
    opened_at: Mapped[datetime] = mapped_column(AwareDateTime)


class DwellEvent(Base, _InsertOnly):
    __tablename__ = "dwell_event"
    id: Mapped[int] = mapped_column(primary_key=True)
    trader_id: Mapped[int] = mapped_column(ForeignKey("trader.id"))
    surface: Mapped[str] = mapped_column(String(32))
    key: Mapped[str] = mapped_column(String(64))
    event: Mapped[str] = mapped_column(String(32))
    at: Mapped[datetime] = mapped_column(AwareDateTime)
    duration_ms: Mapped[int | None] = mapped_column(Integer)


class ChargeStatement(Base, _InsertOnly):
    """A second file, the broker's own charges by day (TICKET-828). Kept apart from the
    trips: ``trip.fees`` and ``fees_available`` go on saying what the tradebook said."""

    __tablename__ = "charge_statement"
    id: Mapped[int] = mapped_column(primary_key=True)
    trader_id: Mapped[int] = mapped_column(ForeignKey("trader.id"))
    raw_file_id: Mapped[int] = mapped_column(ForeignKey("raw_file.id"))
    reader: Mapped[str] = mapped_column(String(64))
    days: Mapped[str] = mapped_column(Text)  # JSON: trading day -> amount, as a string
    uploaded_at: Mapped[datetime] = mapped_column(AwareDateTime)


class RuleDeclaration(Base, _InsertOnly):
    """A rule the trader set, by tapping, dated before it is tested (TICKET-922).

    ``factor`` and ``value`` are chips from ``rules.chips``; ``text`` keeps the rule's
    words as they read when he set it. Never updated: a newer one governs only the
    trades after it. ``applies_from``/``applies_to`` are India dates; one day for a
    before-the-session commitment, open-ended for a standing rule.
    """

    __tablename__ = "rule_declaration"
    id: Mapped[int] = mapped_column(primary_key=True)
    trader_id: Mapped[int] = mapped_column(ForeignKey("trader.id"))
    text: Mapped[str] = mapped_column(Text)
    declared_at: Mapped[datetime] = mapped_column(AwareDateTime)
    factor: Mapped[str | None] = mapped_column(String(32))
    value: Mapped[int | None] = mapped_column(Integer)
    applies_from: Mapped[str | None] = mapped_column(String(10))
    applies_to: Mapped[str | None] = mapped_column(String(10))
    screen: Mapped[str | None] = mapped_column(String(32))


class RuleChoice(Base, _InsertOnly):
    """Keep or pause, tapped on a rule's card or on the month's list of his rules.

    ``on_day`` is the India date he tapped. "pause" ends the rule that day: the rule row is never
    updated, so the rules are read with this day as their ``applies_to`` (routes_rules._rules).
    "keep" changes nothing in the counting; the card asks again only from the days after it."""

    __tablename__ = "rule_choice"
    id: Mapped[int] = mapped_column(primary_key=True)
    trader_id: Mapped[int] = mapped_column(ForeignKey("trader.id"))
    rule_id: Mapped[int] = mapped_column(ForeignKey("rule_declaration.id"))
    choice: Mapped[str] = mapped_column(String(16))
    on_day: Mapped[str] = mapped_column(String(10))
    chosen_at: Mapped[datetime] = mapped_column(AwareDateTime)


class Challenge(Base):
    """A challenge he set himself: 10 or 20 exchange trading days and one to three
    of the rules he set. Written once when he starts it; only how it ended (with its card) and his
    share link change after that, so it is not insert-only. ``rule_ids`` is a JSON list of
    ``rule_declaration`` ids; ``start_day`` an India date."""

    __tablename__ = "challenge"
    id: Mapped[int] = mapped_column(primary_key=True)
    trader_id: Mapped[int] = mapped_column(ForeignKey("trader.id"))
    rule_ids: Mapped[str] = mapped_column(Text)
    length: Mapped[int] = mapped_column(Integer)
    start_day: Mapped[str] = mapped_column(String(10))
    started_at: Mapped[datetime] = mapped_column(AwareDateTime)
    ended_at: Mapped[datetime | None] = mapped_column(AwareDateTime, nullable=True)
    ended_how: Mapped[str | None] = mapped_column(String(16), nullable=True)
    share_token: Mapped[str | None] = mapped_column(String(64), nullable=True, unique=True)
    card_line: Mapped[str | None] = mapped_column(Text, nullable=True)
    """The card as it read when it ended; a later upload never recounts it."""
    main_exchange: Mapped[str] = mapped_column(String(16))
    main_sessions: Mapped[str] = mapped_column(String(32))
    """The exchange most of his trades were on when he started it, and the sessions he traded there
    (``closures.main_exchange``), the latter as sorted names joined by commas. Its days are counted
    on that calendar for as long as it lives; a later upload never moves them."""


class PreTradeNote(Base, _InsertOnly):
    """Two taps before a click: the book and the reason, matched to a fill on upload."""

    __tablename__ = "pre_trade_note"
    id: Mapped[int] = mapped_column(primary_key=True)
    trader_id: Mapped[int] = mapped_column(ForeignKey("trader.id"))
    book: Mapped[str] = mapped_column(String(64))
    reason: Mapped[str] = mapped_column(String(32))
    entered_at: Mapped[datetime] = mapped_column(AwareDateTime)


class AdherenceEvent(Base, _InsertOnly):
    __tablename__ = "adherence_event"
    id: Mapped[int] = mapped_column(primary_key=True)
    trader_id: Mapped[int] = mapped_column(ForeignKey("trader.id"))
    rule_declaration_id: Mapped[int | None] = mapped_column(Integer)
    observed_at: Mapped[datetime] = mapped_column(AwareDateTime)
    detail: Mapped[str | None] = mapped_column(Text)


class DeletionRecord(Base, _InsertOnly):
    """Survives the deletion it records (thesis 19.4)."""

    __tablename__ = "deletion_record"
    id: Mapped[int] = mapped_column(primary_key=True)
    trader_id: Mapped[int] = mapped_column(Integer)
    requested_at: Mapped[datetime] = mapped_column(AwareDateTime)
    completed_at: Mapped[datetime | None] = mapped_column(AwareDateTime)
    what_removed: Mapped[str | None] = mapped_column(Text)
    what_retained: Mapped[str | None] = mapped_column(Text)
    locations_checked: Mapped[str | None] = mapped_column(Text)


class DeletionConsentKept(Base, _InsertOnly):
    """That a deleted account had consented: one row per consent it gave, kept with its deletion.

    The pages promise two kept rows, that he agreed and that he asked to be deleted and was.
    This is the first: the version he agreed to and when, and the deletion record it goes with.
    No account id, no name, no file, no trade, no figure; his consent ledger itself is deleted.
    """

    __tablename__ = "deletion_consent_kept"
    id: Mapped[int] = mapped_column(primary_key=True)
    deletion_record_id: Mapped[int] = mapped_column(ForeignKey("deletion_record.id"), index=True)
    terms_version: Mapped[str] = mapped_column(String(32))
    given_at: Mapped[datetime] = mapped_column(AwareDateTime)


class AdminAction(Base, _InsertOnly):
    """Thesis 19.1: least-privilege access with an audit log."""

    __tablename__ = "admin_action"
    id: Mapped[int] = mapped_column(primary_key=True)
    actor: Mapped[str] = mapped_column(String(100))
    action: Mapped[str] = mapped_column(String(64))
    target: Mapped[str | None] = mapped_column(String(200))
    at: Mapped[datetime] = mapped_column(AwareDateTime)


class BrokerAsked(Base, _InsertOnly):
    """A broker a trader picked on step 1 whose file Scope can't read yet, or a name he typed
    that is not in the list. The admin page counts them, so the next reader is built where
    traders ask. No trader id and nothing of his but the broker's name: it is a count of demand,
    not part of his record, so there is nothing here for deletion to reach.

    ``tapped`` is True for an ask he made on step 2 with "Ask Scope to read", and
    False for the pick on step 1 that brought him there; the admin page counts the two apart."""

    __tablename__ = "broker_asked"
    id: Mapped[int] = mapped_column(primary_key=True)
    broker_key: Mapped[str | None] = mapped_column(String(32))
    name: Mapped[str | None] = mapped_column(String(40))
    asked_at: Mapped[datetime] = mapped_column(AwareDateTime)
    tapped: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())


class UnknownHeader(Base):
    """The column names of an uploaded file no broker's map reads, so the next map is drafted
    from them (``cli draft-map``). Only the header, normalised (lower case, punctuation as
    spaces), joined by commas: no row, no file name (a file name can carry an account id), no
    account id, no trader id. One row per header, counted, with the first and last time it was
    seen. Nothing of a trader's, so there is nothing here for deletion to reach."""

    __tablename__ = "unknown_header"
    id: Mapped[int] = mapped_column(primary_key=True)
    key: Mapped[str] = mapped_column(String(64), unique=True)
    """The sha256 of ``columns``: one row per header."""
    columns: Mapped[str] = mapped_column(Text)
    seen_count: Mapped[int] = mapped_column(Integer)
    first_seen: Mapped[datetime] = mapped_column(AwareDateTime)
    last_seen: Mapped[datetime] = mapped_column(AwareDateTime)


class ColumnMap(Base):
    """Which column of a trader's file is which, for a broker Scope has no checked reader for:
    the symbol, buy or sell, quantity, price, date and time. Scope proposes each from the
    column names; nothing is read until he has confirmed every one by tapping a column header
    (``intake.confirmed``). One row per trader, broker and layout (``key``, the sha256 of the
    file's column names, normalised), so a later file in the same layout is read with what he
    confirmed and its trades join the same record.

    ``header`` and ``columns`` are JSON: the file's column names as written, and each field's
    column. ``pending`` is the upload waiting on his confirmation (its files' ids and the day he
    downloaded them), emptied once read. His own record, so deletion removes it with him."""

    __tablename__ = "column_map"
    __table_args__ = (UniqueConstraint("trader_id", "key", "broker_key"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    trader_id: Mapped[int] = mapped_column(ForeignKey("trader.id"))
    key: Mapped[str] = mapped_column(String(64))
    broker_key: Mapped[str] = mapped_column(String(32))
    broker_name: Mapped[str] = mapped_column(String(40))
    header: Mapped[str] = mapped_column(Text)
    columns: Mapped[str] = mapped_column(Text)
    pending: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(AwareDateTime)
    confirmed_at: Mapped[datetime | None] = mapped_column(AwareDateTime)


class VisitCount(Base):
    """How many times the door, the sample's home or the login screen was served to someone
    signed out, a day at a time. One row a day and step, and a number: no address,
    no cookie, no user agent, no id and no trader. A count with nothing about a person beside it
    is not a record of a person, so there is nothing here for deletion to reach. Pages served, so
    a visitor who opens the door twice counts twice, and the team's own visits are in it. The
    day is the India day the page was served."""

    __tablename__ = "visit_count"
    day: Mapped[date] = mapped_column(Date, primary_key=True)
    step: Mapped[str] = mapped_column(String(16), primary_key=True)
    n: Mapped[int] = mapped_column(Integer, default=0, server_default="0")


class MarketToken(Base):
    """The day's Fyers token, one row (TICKET-998). It can place orders, so only its Fernet
    ciphertext is kept, under the file key; the sync is the one reader that decrypts it. A new
    login replaces the row. No trader's data: the admin who connected is ``trader:<id>``, as the
    admin trail writes it."""

    __tablename__ = "market_token"
    id: Mapped[int] = mapped_column(primary_key=True)
    ciphertext: Mapped[str] = mapped_column(Text)
    expires_at: Mapped[datetime] = mapped_column(AwareDateTime)
    connected_at: Mapped[datetime] = mapped_column(AwareDateTime)
    connected_by: Mapped[str] = mapped_column(String(100))


class MarketRenewal(Base):
    """What lets the server renew the day's Fyers token, one row: the refresh token Fyers gives
    with a sign-in (it lasts about 15 days) and the account's PIN, typed by an admin on the admin
    page. Both only as Fernet ciphertext under the file key, the cipher broker keys use. A new
    sign-in replaces the refresh token and deletes the PIN; "Connect Fyers" again or a disconnect
    deletes the row."""

    __tablename__ = "market_renewal"
    id: Mapped[int] = mapped_column(primary_key=True)
    refresh_ciphertext: Mapped[str] = mapped_column(Text)
    refresh_expires_at: Mapped[datetime] = mapped_column(AwareDateTime)
    pin_ciphertext: Mapped[str | None] = mapped_column(Text, nullable=True)
    kept_at: Mapped[datetime] = mapped_column(AwareDateTime)
    kept_by: Mapped[str] = mapped_column(String(100))


class MarketSyncRun(Base, _InsertOnly):
    """One run of ``cli market-sync`` (TICKET-998): its result, and per underlying the days it
    added and refused, as counts, dates and reasons. Never a price."""

    __tablename__ = "market_sync_run"
    id: Mapped[int] = mapped_column(primary_key=True)
    started_at: Mapped[datetime] = mapped_column(AwareDateTime)
    finished_at: Mapped[datetime | None] = mapped_column(AwareDateTime)
    result: Mapped[str] = mapped_column(String(32))
    summary: Mapped[str] = mapped_column(Text)


class UnderlyingClose(Base):
    """An index's official close on one day, as plain text. The market sync keeps
    them off the web app; an upload reads them to settle an option held to expiry, and fetches
    nothing. It names an underlying and a day, never a trader."""

    __tablename__ = "underlying_close"
    __table_args__ = (UniqueConstraint("underlying", "day"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    underlying: Mapped[str] = mapped_column(String(40))
    day: Mapped[str] = mapped_column(String(10))
    close: Mapped[str] = mapped_column(String(32))
    source: Mapped[str] = mapped_column(Text)
    fetched_on: Mapped[str] = mapped_column(String(10))


class MarketDayRequest(Base):
    """A stock's trading day that a trader's trades need and the store lacks (TICKET-998). The
    sync fetches it; one Fyers won't serve is given up after three tries, with the reason. It names
    a stock and a day, never a trader, so a deletion leaves it: it holds nothing of his."""

    __tablename__ = "market_day_request"
    __table_args__ = (UniqueConstraint("underlying", "trading_day"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    underlying: Mapped[str] = mapped_column(String(40))
    trading_day: Mapped[str] = mapped_column(String(10))
    requested_at: Mapped[datetime] = mapped_column(AwareDateTime)
    status: Mapped[str] = mapped_column(String(16))
    tries: Mapped[int] = mapped_column(Integer, default=0)
    reason: Mapped[str | None] = mapped_column(Text)
    updated_at: Mapped[datetime | None] = mapped_column(AwareDateTime)


class BarFigureJob(Base):
    """One import's bar figures, to be worked out off the web app (TICKET-999). The upload adds it
    as pending, a cheap insert; ``cli bar-figures`` works it out, leaves it waiting while a day it
    needs isn't in, and marks it done. ``provenance`` names the code and every day file read."""

    __tablename__ = "bar_figure_job"
    id: Mapped[int] = mapped_column(primary_key=True)
    import_id: Mapped[int] = mapped_column(ForeignKey("import.id"), unique=True)
    trader_id: Mapped[int] = mapped_column(ForeignKey("trader.id"))
    state: Mapped[str] = mapped_column(String(16))
    waiting_days: Mapped[int] = mapped_column(Integer, default=0)
    requested_at: Mapped[datetime] = mapped_column(AwareDateTime)
    updated_at: Mapped[datetime | None] = mapped_column(AwareDateTime)
    provenance: Mapped[str | None] = mapped_column(Text)


class BarTradeFigure(Base):
    """One trade's bar figures (TICKET-999), in underlying points in its direction, or the reason
    it has none. Points are Decimal text; ``path`` is the 30 minutes after he clicked, as JSON."""

    __tablename__ = "bar_trade_figure"
    id: Mapped[int] = mapped_column(primary_key=True)
    import_id: Mapped[int] = mapped_column(ForeignKey("import.id"))
    trip_id: Mapped[str] = mapped_column(String(64))
    underlying: Mapped[str | None] = mapped_column(String(40))
    reason: Mapped[str | None] = mapped_column(Text)
    way: Mapped[str | None] = mapped_column(String(32))
    against: Mapped[str | None] = mapped_column(String(32))
    took: Mapped[str | None] = mapped_column(String(32))
    path: Mapped[str | None] = mapped_column(Text)
    short: Mapped[bool] = mapped_column(Boolean, default=False)
    after_exit: Mapped[str | None] = mapped_column(Text)
    """The 30 minutes after the exit, as JSON, the exit's close as zero."""
    prior_minute: Mapped[str | None] = mapped_column(Text)
    """The minute before entry and the moves after it, as signs or reasons, as JSON (TICKET-899)."""
    left_on_table: Mapped[str | None] = mapped_column(String(32))
    """Post-exit excursion: rupees before charges, Decimal text, or None with ``left_reason``."""
    left_reason: Mapped[str | None] = mapped_column(Text)
    """Why there is no post-exit excursion figure: no minute bars of the instrument's own."""


class BarDayRange(Base):
    """How far the market moved on a day he traded, for the Market row: the session's highest high
    less
    its lowest low, in points, as Decimal text, read from that one day file, with its sha256."""

    __tablename__ = "bar_day_range"
    id: Mapped[int] = mapped_column(primary_key=True)
    import_id: Mapped[int] = mapped_column(ForeignKey("import.id"))
    underlying: Mapped[str] = mapped_column(String(40))
    day: Mapped[str] = mapped_column(String(10))
    range_points: Mapped[str] = mapped_column(String(32))
    sha256: Mapped[str] = mapped_column(String(64))


class BarPathSummary(Base):
    """An import's after-you-clicked paths for one underlying, beside random moments (TICKET-999):
    medians, his middle half, the random middle 95%, and up to 200 of his paths, as JSON."""

    __tablename__ = "bar_path_summary"
    id: Mapped[int] = mapped_column(primary_key=True)
    import_id: Mapped[int] = mapped_column(ForeignKey("import.id"))
    underlying: Mapped[str] = mapped_column(String(40))
    measured: Mapped[int] = mapped_column(Integer)
    randoms: Mapped[int] = mapped_column(Integer)
    his_median: Mapped[str] = mapped_column(Text)
    his_q25: Mapped[str] = mapped_column(Text)
    his_q75: Mapped[str] = mapped_column(Text)
    random_median: Mapped[str] = mapped_column(Text)
    random_lo: Mapped[str] = mapped_column(Text)
    random_hi: Mapped[str] = mapped_column(Text)
    faint: Mapped[str] = mapped_column(Text)


def _index_every_foreign_key() -> None:
    """An index on every foreign-key column that no index or unique constraint leads with.

    Removing a row makes the database look for rows still pointing at it. Without an index on
    the pointing column that is a pass over the whole table for each row removed, so deleting
    one account's trades read every other account's trade charges once per trade, and "Delete
    everything" held the write lock long enough to fail. Here rather than on each
    column so that a table added later is indexed the same way; its migration creates them.
    """
    for table in Base.metadata.tables.values():
        leading = {next(iter(ix.columns)).name for ix in table.indexes}
        leading |= {
            next(iter(c.columns)).name
            for c in table.constraints
            if isinstance(c, UniqueConstraint) and c.columns
        }
        leading |= {col.name for col in table.columns if col.unique}
        for col in table.columns:
            if col.foreign_keys and col.name not in leading:
                Index(f"ix_{table.name}_{col.name}", col)


_index_every_foreign_key()

INSERT_ONLY_TABLES = frozenset(
    mapper.class_.__tablename__
    for mapper in Base.registry.mappers
    if issubclass(mapper.class_, _InsertOnly)
)


def install_insert_only_guard(session_class: type) -> None:
    """Refuse any UPDATE against an insert-only table, ORM or Core.

    A ``before_update`` mapper hook would miss ``session.execute(update(...))``, which
    is how a bulk correction would most likely be written, so the guard sits on the
    session's execute path where every statement passes.
    """

    @event.listens_for(session_class, "do_orm_execute")
    def _refuse_update(state: Any) -> None:
        if not state.is_update:
            return
        name = getattr(getattr(state.statement, "table", None), "name", None)
        if name in INSERT_ONLY_TABLES:
            raise InsertOnlyViolation(
                f"{name} is insert-only: write a new row that supersedes this "
                "one (design section 3)"
            )

    @event.listens_for(session_class, "before_flush")
    def _refuse_dirty(session: Any, _ctx: Any, _instances: Any) -> None:
        for obj in session.dirty:
            if isinstance(obj, _InsertOnly) and session.is_modified(obj):
                raise InsertOnlyViolation(
                    f"{type(obj).__tablename__} is insert-only: write a new row that "
                    "supersedes this one (design section 3)"
                )
