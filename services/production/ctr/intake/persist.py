"""Write an ``ImportPlan`` into the schema. Decides nothing.

Every judgement was made in ``pipeline.plan_import``; this module turns the plan into
rows. Keeping the split sharp is what lets the reproducibility test compare one
digest, and it means a bug is either in the decision or in the writing, never
somewhere between.

Three rules it enforces while writing:

**A rejected file still leaves a record.** He uploaded the wrong file; he must be
able to open the import and see that he did, with the sentence he was shown.

**Day versions accumulate.** A superseded version keeps its row and gains a
``superseded_by``; exactly one version of a day is current. The history is how an
earlier Journal stays explicable after a re-export (PRD 5.4, 7.2).

**Nothing is updated.** Seventeen of nineteen tables refuse an UPDATE, so
superseding is itself an insert followed by the one permitted write -- setting
``superseded_by`` on the row being replaced, which the guard allows because
``trading_day_version`` records history by appending, not by editing content.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import cast

from sqlalchemy import select
from sqlalchemy.orm import Session

from services.production.accounts import risk_budget as rb
from services.production.charges import declared
from services.production.ctr.adapters import table
from services.production.ctr.intake.pipeline import ChargesInput, ImportPlan
from services.production.ctr.intake.row_reason import which
from services.production.ctr.reconstruct import HELD_BEFORE_FILE, HELD_UNSETTLED
from services.production.db import models as m
from services.shared.positions import Position
from services.shared.schemas import scope_v1 as s
from services.shared.schemas.ctr_v1 import RiskUnitSource as CtrRiskSource
from services.shared.schemas.ctr_v1 import RoundTrip

logger = logging.getLogger(__name__)


def existing_days(sess: Session, *, trader: m.Trader, source_account: str) -> dict[str, int]:
    """The current version of each trading day for one source account."""
    rows = sess.scalars(
        select(m.TradingDayVersion).where(
            m.TradingDayVersion.trader_id == trader.id,
            m.TradingDayVersion.source_account == source_account,
            m.TradingDayVersion.superseded_by.is_(None),
        )
    ).all()
    return {r.trading_day: r.rows_after for r in rows}


def _risk_unit_for(
    trip: RoundTrip | Position,
    trading_day: str,
    declarations: list[m.RiskBudgetDeclaration],
) -> tuple[s.RiskUnitSourceV1, Decimal | None, int | None]:
    """PRD 5.5's hierarchy: declared budget, then a recorded stop, then premium or structure.

    A leg of a position is written with the position's figure, so each leg's row says
    what the whole position is measured against (Annex H section 6).

    Only the first two may ever be a denominator on a v1 screen. The premium is the
    most an option could have lost rather than what was at risk, so it is recorded
    and never divided by; the Mirror says so in section 6.6.

    What this writes is what was knowable when the file was read. A budget declared
    afterwards -- which is where the PRD's flow puts the question -- is applied when
    the figure is read, by the same two functions from ``risk_budget``, so the two
    paths cannot drift apart.
    """
    declaration = rb.in_force(declarations, trading_day)
    amount = rb.rupees(declaration)
    if amount is not None and declaration is not None:
        return s.RiskUnitSourceV1.DECLARED_BUDGET, amount, declaration.id

    source = trip.risk_unit_source.value
    if source == CtrRiskSource.RECORDED_STOP.value and trip.risk_unit:
        return s.RiskUnitSourceV1.DEFINED_STOP, trip.risk_unit, None
    if source == "UNCAPPED":
        return s.RiskUnitSourceV1.UNCAPPED, None, None
    if source == "STRUCTURE_MAX_LOSS":
        return s.RiskUnitSourceV1.STRUCTURE_MAX_LOSS, trip.risk_unit, None
    if trip.risk_unit is not None:
        return s.RiskUnitSourceV1.PREMIUM_PAID, trip.risk_unit, None
    return s.RiskUnitSourceV1.UNAVAILABLE, None, None


def _next_version(sess: Session, trader: m.Trader, source_account: str) -> tuple[int, int | None]:
    """The next version of this source account's export, and the import it supersedes.

    Per source account, as day versions are (``existing_days``): a version of one
    account's file says nothing about another's. It is what keeps the demo (TICKET-842)
    out of a real upload's history, since imports are insert-only and a real import
    pointing at a demo one would pin the demo in place.
    """
    previous = sess.scalars(
        select(m.Import)
        .where(m.Import.trader_id == trader.id, m.Import.source_account == source_account)
        .order_by(m.Import.id.desc())
    ).first()
    if previous is None:
        return 1, None
    return previous.version_no + 1, previous.id


def record_file(
    sess: Session, *, trader: m.Trader, sha256: str, original_name: str, stored_path: str, size: int
) -> m.RawFile:
    """One uploaded file's row: what he sent, under the name he sent it, and when."""
    raw = m.RawFile(
        trader_id=trader.id,
        sha256=sha256,
        original_name=original_name,
        size=size,
        stored_path=stored_path,
        uploaded_at=datetime.now(UTC),
    )
    sess.add(raw)
    sess.flush()
    return raw


def write_plan(
    sess: Session,
    *,
    trader: m.Trader,
    plan: ImportPlan,
    raw_sha256: str,
    original_name: str,
    stored_path: str,
    size: int,
    source_account: str = "A",
    also_reads: tuple[m.RawFile, ...] = (),
) -> m.Import:
    """Record the file, write the plan and return the import row it produced.

    ``also_reads`` are the record's files this upload was read together with
    (``pipeline.files_kept``); the new file is the last of them.
    """
    raw = record_file(
        sess,
        trader=trader,
        sha256=raw_sha256,
        original_name=original_name,
        stored_path=stored_path,
        size=size,
    )
    return write_reading(
        sess,
        trader=trader,
        plan=plan,
        raw=raw,
        source_account=source_account,
        reads=(*also_reads, raw) if also_reads else (),
    )


def confirmed_groups(sess: Session, imp: m.Import) -> set[str]:
    """The duplicate groups the trader confirmed on this import."""
    return set(
        sess.scalars(
            select(m.ImportRow.dup_group).where(
                m.ImportRow.import_id == imp.id,
                m.ImportRow.flag == s.RowFlag.TRADER_CONFIRMED_DUPLICATE,
            )
        )
    )


def still_suspected(sess: Session, imp: m.Import) -> set[str]:
    """The duplicate groups on this import he has not yet confirmed."""
    return set(
        sess.scalars(
            select(m.ImportRow.dup_group).where(
                m.ImportRow.import_id == imp.id,
                m.ImportRow.flag == s.RowFlag.SUSPECTED_DUPLICATE,
            )
        )
    )


@dataclass(frozen=True)
class SetAside:
    """Every row of an import not read as a trade, counted by kind. Every set-aside row is
    exactly one of the three, so the kinds add up to the total."""

    unread: int = 0
    """Rows we could not read."""
    own_lines: int = 0
    """The broker's own lines: a note, a charges line, an offsetting entry."""
    repeats: int = 0
    """Rows that repeat a trade already in the file: confirmed duplicates, fill-id repeats."""

    @property
    def total(self) -> int:
        return self.unread + self.own_lines + self.repeats


def count_set_aside(rows: Iterable[m.ImportRow]) -> SetAside:
    """The one count said as "Rows set aside", wherever it is said: the import check, the
    "What we could not read" page and its card."""
    unread = own_lines = excluded = 0
    for r in rows:
        if r.status == "REJECTED":
            unread += 1
        elif r.status == "EXCLUDED":
            excluded += 1
            own_lines += r.reason == table.NOT_A_TRADE
    return SetAside(unread=unread, own_lines=own_lines, repeats=excluded - own_lines)


def excluded_by_kind(excluded):
    """The excluded rows, each a ``(row_no, reason)``, split as ``count_set_aside`` counts them:
    the broker's own lines, then the rows that repeat a trade already in the file."""
    own = [row for row in excluded if row[1] == table.NOT_A_TRADE]
    return own, [row for row in excluded if row[1] != table.NOT_A_TRADE]


def set_aside(sess: Session, imp: m.Import) -> SetAside:
    """``count_set_aside`` over this import's stored rows."""
    return count_set_aside(
        sess.scalars(
            select(m.ImportRow).where(
                m.ImportRow.import_id == imp.id,
                m.ImportRow.status.in_(("EXCLUDED", "REJECTED")),
            )
        )
    )


def earlier_reading(sess: Session, imp: m.Import) -> m.Import | None:
    """The import with trades that came before this one in the same source account."""
    return sess.scalars(
        select(m.Import)
        .join(m.Trip, m.Trip.import_id == m.Import.id)
        .where(
            m.Import.trader_id == imp.trader_id,
            m.Import.source_account == imp.source_account,
            m.Import.id < imp.id,
        )
        .order_by(m.Import.id.desc())
        .limit(1)
    ).first()


class FileRowMissing(LookupError):
    """A reading lists a file whose row is not there, so what it read can't be said in full.

    Never skipped: a new reading made without that file would lose its trades. The file's name
    went with the row, so the message names it by the row's number.
    """


def files_read(sess: Session, imp: m.Import) -> list[m.RawFile]:
    """Every file this reading read, oldest first: its own, or all it was read together with.

    ``reads_files`` has no foreign key, so each id is checked: raises ``FileRowMissing``.
    """
    found = []
    for file_id in json.loads(imp.reads_files) if imp.reads_files else [imp.raw_file_id]:
        raw = sess.get(m.RawFile, file_id)
        if raw is None:
            raise FileRowMissing(f"import {imp.id} lists file row {file_id}, which is not there")
        found.append(raw)
    return found


def current_reading(sess: Session, trader: m.Trader, source_account: str) -> m.Import | None:
    """The latest reading of this source account that has trades: what an upload adds to."""
    return sess.scalars(
        select(m.Import)
        .join(m.Trip, m.Trip.import_id == m.Import.id)
        .where(m.Import.trader_id == trader.id, m.Import.source_account == source_account)
        .order_by(m.Import.id.desc())
        .limit(1)
    ).first()


def same_file(sess: Session, one: m.Import, other: m.Import) -> bool:
    """Whether two imports read the same bytes. Older confirmations each wrote a ``RawFile``."""
    return [f.sha256 for f in files_read(sess, one)] == [f.sha256 for f in files_read(sess, other)]


def reading_before_upload(sess: Session, imp: m.Import) -> m.Import | None:
    """The reading before this upload: the latest earlier one, in the same source account, of
    files other than this one's. A reading of the same files (read again, a duplicate confirmed,
    a brokerage figure) is this upload read again, so it is passed over. None with no other."""
    before = earlier_reading(sess, imp)
    while before is not None and same_file(sess, imp, before):
        before = earlier_reading(sess, before)
    return before


def reads_same_file_as_before(sess: Session, imp: m.Import) -> bool:
    """Whether the import before this one read the same bytes: no new file came with it."""
    earlier = earlier_reading(sess, imp)
    return earlier is not None and same_file(sess, imp, earlier)


def set_aside_more(sess: Session, imp: m.Import) -> bool:
    """Whether this import read the file behind the one before it, with more confirmed."""
    earlier = earlier_reading(sess, imp)
    return (
        earlier is not None
        and same_file(sess, imp, earlier)
        and bool(confirmed_groups(sess, imp) - confirmed_groups(sess, earlier))
    )


def read_with_newer_code(sess: Session, imp: m.Import) -> bool:
    """Whether this import read the file behind the one before it, with code that moved."""
    earlier = earlier_reading(sess, imp)
    return (
        earlier is not None
        and same_file(sess, imp, earlier)
        and (earlier.reconstruction_version, earlier.adapter_version)
        != (imp.reconstruction_version, imp.adapter_version)
    )


def _write_charges(sess: Session, imp: m.Import, plan: ImportPlan, rows: list[m.Trip]) -> None:
    """Each trip's charges source, and its components where they were calculated (TICKET-995).

    What the import worked out and used to throw away. A plan from before charges were worked
    out carries no sources, and writes nothing: its import reads as it always did. A trip the
    pricing step could not price keeps why in its row's ``component``, as that step said it."""
    if len(plan.trip_fees_source) != len(rows):
        return
    sess.flush()
    parts = plan.trip_fees_components or ((),) * len(rows)
    whys = plan.trip_not_priced_why or (None,) * len(rows)
    for row, source, components, why in zip(rows, plan.trip_fees_source, parts, whys, strict=True):
        if components:
            for component, amount in components:
                sess.add(
                    m.TripCharge(
                        import_id=imp.id,
                        trip_row_id=row.id,
                        source=source,
                        component=component,
                        amount=amount,
                    )
                )
        else:
            sess.add(
                m.TripCharge(
                    import_id=imp.id,
                    trip_row_id=row.id,
                    source=source,
                    component=why if source == "not_priced" else None,
                    amount=None,
                )
            )


def write_reading(
    sess: Session,
    *,
    trader: m.Trader,
    plan: ImportPlan,
    raw: m.RawFile,
    source_account: str,
    reads: tuple[m.RawFile, ...] | list[m.RawFile] = (),
) -> m.Import:
    """Write the plan as a new version, reading ``raw``. Nothing earlier is touched.

    ``reads`` names every file the plan was read from when there was more than one.
    """
    now = datetime.now(UTC)

    version_no, supersedes = _next_version(sess, trader, source_account)

    imp = m.Import(
        trader_id=trader.id,
        raw_file_id=raw.id,
        reads_files=json.dumps([f.id for f in reads]) if len(reads) > 1 else None,
        source_account=source_account,
        export_date=plan.export_date,
        export_date_source=plan.export_date_source,
        adapter_id=plan.adapter_id or "",
        adapter_version=plan.adapter_version or "",
        filemap_version=plan.filemap_version or "",
        profile_versions=json.dumps(plan.profile_versions, sort_keys=True),
        code_version=plan.code_version,
        reconstruction_version=plan.reconstruction_version,
        snapshot_digest=plan.digest(),
        outcome=plan.outcome,
        rejection_text=plan.rejection_text,
        rows_in=plan.rows_in,
        rows_parsed=plan.rows_parsed,
        rows_excluded=plan.rows_excluded,
        fees_available=plan.fees_available,
        partial_fields=json.dumps(list(plan.missing_fields)),
        # Trades as the record reads them: a spread's legs are one (TICKET-788).
        trips_reconstructed=len(plan.positions),
        trips_refused=len(plan.skipped),
        density_default_unit=plan.density_default_unit,
        version_no=version_no,
        supersedes_import_id=supersedes,
        created_at=now,
    )
    sess.add(imp)
    sess.flush()
    # Its bar figures are worked out off the web app (TICKET-999): one pending row, nothing read.
    sess.add(
        m.BarFigureJob(
            import_id=imp.id, trader_id=trader.id, state="pending", waiting_days=0, requested_at=now
        )
    )

    for row in plan.rows:
        if row.status == "REJECTED":
            # Which signed line, never the adapter's sentence: that can hold values from his file
            # and stays in import_row only.
            logger.info("import %s row %s not read: %s", imp.id, row.row_no, which(row.reason))
        sess.add(
            m.ImportRow(
                import_id=imp.id,
                row_no=row.row_no,
                raw_text=row.raw_text,
                status=row.status,
                reason=row.reason,
                flag=row.flag,
                dup_group=row.dup_group,
                fill_id=row.fill_id,
            )
        )

    declarations = list(
        sess.scalars(
            select(m.RiskBudgetDeclaration)
            .where(m.RiskBudgetDeclaration.trader_id == trader.id)
            .order_by(m.RiskBudgetDeclaration.effective_from)
        ).all()
    )

    position_of = {id(leg): pos for pos in plan.positions for leg in pos.legs}
    seen_trip_ids: dict[str, int] = {}
    written: list[m.Trip] = []
    # One rule decides a trip's trading day, and the plan has applied it (pipeline._trading_day).
    # A plan whose days don't line up with its trips is refused, never re-derived here.
    if len(plan.trip_trading_days) != len(plan.trips):
        raise ValueError(
            f"the plan has {len(plan.trips)} trips but {len(plan.trip_trading_days)} trading days"
        )
    for trip, trading_day in zip(plan.trips, plan.trip_trading_days, strict=True):
        occurrence = seen_trip_ids.get(trip.trip_id, 0) + 1
        seen_trip_ids[trip.trip_id] = occurrence
        position = position_of.get(id(trip))
        multi_leg = position is not None and len(position.legs) > 1
        trip_row = m.Trip(
            import_id=imp.id,
            trip_id=trip.trip_id,
            occurrence=occurrence,
            # multi_leg is only true when position is not None
            position_id=cast(Position, position).position_id if multi_leg else None,
            option_type=trip.option_type.value if trip.option_type else None,
            strike=trip.strike,
            held_to_expiry=trip.held_to_expiry,
            uncapped=(position or trip).risk_unit_source.value == "UNCAPPED",
            trading_day=trading_day,
            exchange=trip.exchange,
            symbol=trip.symbol,
            segment=trip.segment.value,
            direction=trip.direction.value,
            entry_ts=trip.entry_ts,
            exit_ts=trip.exit_ts,
            quantity=trip.quantity,
            entry_price=trip.entry_price,
            exit_price=trip.exit_price,
            gross=trip.gross_pnl,
            fees=trip.fees,
            net=trip.net_pnl,
            fees_available=plan.fees_available,
            ctr_risk_source=trip.risk_unit_source.value,
            **dict(
                zip(
                    ("risk_unit_source", "risk_unit_value", "risk_budget_ref"),
                    _risk_unit_for(
                        cast(Position, position) if multi_leg else trip, trading_day, declarations
                    ),
                    strict=True,
                )
            ),
        )
        sess.add(trip_row)
        written.append(trip_row)
    _write_charges(sess, imp, plan, written)

    for reason in plan.skipped:
        sess.add(m.SkippedTrip(import_id=imp.id, reason=reason))
    for _ in range(plan.open_positions):
        sess.add(m.OpenPosition(import_id=imp.id, description="open at end of upload"))
    # Kept beside the open ones, in its own words, so it is counted and never read as open.
    for _ in range(plan.held_unsettled):
        sess.add(m.OpenPosition(import_id=imp.id, description=HELD_UNSETTLED))
    # And shares sold from a holding from before the file: counted in their own words, never open.
    for _ in range(plan.held_before):
        sess.add(m.OpenPosition(import_id=imp.id, description=HELD_BEFORE_FILE))

    for diff in plan.day_diffs:
        previous = sess.scalars(
            select(m.TradingDayVersion).where(
                m.TradingDayVersion.trader_id == trader.id,
                m.TradingDayVersion.source_account == source_account,
                m.TradingDayVersion.trading_day == diff.trading_day,
                m.TradingDayVersion.superseded_by.is_(None),
            )
        ).first()
        new_version = m.TradingDayVersion(
            trader_id=trader.id,
            source_account=source_account,
            trading_day=diff.trading_day,
            import_id=imp.id,
            rows_before=diff.rows_before,
            rows_after=diff.rows_after,
            diff=diff.diff,
            day_shrank=diff.day_shrank,
        )
        sess.add(new_version)
        sess.flush()
        if previous is not None:
            # The one permitted write to a history table: closing the previous
            # version by naming its successor. The row's content is untouched.
            sess.connection().exec_driver_sql(
                "update trading_day_version set superseded_by = ? where id = ?",
                (new_version.id, previous.id),
            )

    sess.flush()
    return imp


def closes_for(
    sess: Session, needed: Iterable[tuple[str, date]]
) -> dict[tuple[str, date], Decimal]:
    """The stored closes that could settle an option a file held to expiry.

    Read from what the market sync kept; an upload never fetches one. A close not stored is
    simply absent, and the option is then held to expiry with its settlement not known yet.
    """
    wanted = {(u, d.isoformat()) for u, d in needed}
    if not wanted:
        return {}
    rows = sess.execute(
        select(m.UnderlyingClose.underlying, m.UnderlyingClose.day, m.UnderlyingClose.close).where(
            m.UnderlyingClose.underlying.in_(sorted({u for u, _ in wanted})),
            m.UnderlyingClose.day.in_(sorted({d for _, d in wanted})),
        )
    ).all()
    return {(u, date.fromisoformat(d)): Decimal(c) for u, d, c in rows if (u, d) in wanted}


def _kept_as(sess: Session, imp: m.Import, description: str) -> int:
    return len(
        sess.scalars(
            select(m.OpenPosition.id).where(
                m.OpenPosition.import_id == imp.id, m.OpenPosition.description == description
            )
        ).all()
    )


def held_unsettled(sess: Session, imp: m.Import) -> int:
    """How many options this reading held to expiry with their settlement not known yet."""
    return _kept_as(sess, imp, HELD_UNSETTLED)


def held_before_file(sess: Session, imp: m.Import) -> int:
    """How many shares this reading found sold with no buy before them: held before the file."""
    return _kept_as(sess, imp, HELD_BEFORE_FILE)


def charges_input(sess: Session, trader: m.Trader) -> ChargesInput:
    """What a reading needs of him to work out charges: his latest brokerage figure per broker.
    A broker he has no figure for is priced at its published plan."""
    got = declared.figures(sess, trader)
    return ChargesInput(
        # declared.figures keeps only the brokers whose per_order is not None
        own_by_broker={b: cast(Decimal, d.per_order) for b, d in got.items()},
        own_declared_at={b: d.declared_at.isoformat() for b, d in got.items()},
    )
