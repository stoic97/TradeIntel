"""The admin command line. Creates accounts, imports a file, prints a review.

Two rules it keeps, both from the design's sealing section:

**It reads no trade data.** ``import`` prints counts, outcomes and reasons -- never a
rupee figure, never a row's contents. Debugging happens on fixtures and
development-data accounts, not by reading a partner's history from a terminal.

**Every action is logged.** Creating a trader, resetting a password and marking an
account as development data each write an ``admin_action`` row (thesis 19.1).

Usage:

    python -m services.production.api.cli init-db
    python -m services.production.api.cli create-trader --login-id rikk --name "Rikk"
    python -m services.production.api.cli classify --login-id rikk --development-data
    python -m services.production.api.cli import --login-id rikk --file path/to/export.csv
    python -m services.production.api.cli review --import-id 1
    python -m services.production.api.cli reseed-uat --file /etc/scope/staging-uat.env
    python -m services.production.api.cli market-sync
    python -m services.production.api.cli broker-sync
    python -m services.production.api.cli draft-map 3 --out draft_filemap.yaml

``market-sync`` (TICKET-998) is the timer's job, not a person's: it adds each finished session
to the market data and fetches the stock days traders need, then exits. It prints counts, dates
and reasons only. With no usable Fyers login it says "needs login", touches nothing, and exits 0.

``broker-sync`` is a timer's job too (``deploy/scope-broker-sync.timer``): after each trading day
it fetches every live broker connection with Sync now's run (``broker_sync``). On a weekend or
a holiday NSE's calendar knows, it says so and fetches nothing; on a weekday the calendar has no
data for, it says so and syncs anyway.
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import or_, select

from services.production.accounts.file_store import FileStore
from services.production.api import request_log, version
from services.production.ctr.intake import persist
from services.production.ctr.intake import pipeline as pl
from services.production.db import models as m
from services.production.db.session import make_engine, make_session, run_migrations
from services.production.journal import generate as gen

log = logging.getLogger(__name__)

DEFAULT_DB = os.environ.get("SCOPE_DB", "sqlite:///scope.db")


def store_root() -> Path:
    """Where raw files live, read when it is wanted rather than at import.

    This was a module constant. In a one-shot CLI process that is the same
    thing; anywhere the environment changes after import it silently keeps the
    first value, which is how the admin-import test passed on its own and failed
    in the suite.
    """
    return Path(os.environ.get("SCOPE_FILES", "./_files"))


def file_store() -> FileStore:
    root = store_root()
    root.mkdir(parents=True, exist_ok=True)
    return FileStore(root, os.environ["SCOPE_FILE_KEY"])


def code_version() -> str:
    """The tag or commit this import ran on. 'dirty' when the tree has uncommitted changes."""
    return version.describe(Path(__file__).resolve().parent, dirty=True)


def _log(sess, actor: str, action: str, target: str | None) -> None:
    sess.add(m.AdminAction(actor=actor, action=action, target=target, at=datetime.now(UTC)))


def _trader(sess, login_id: str) -> m.Trader:
    trader = sess.scalars(select(m.Trader).where(m.Trader.login_id == login_id)).first()
    if trader is None:
        raise SystemExit(f"no trader with login id {login_id!r}")
    return trader


def cmd_init_db(args: argparse.Namespace) -> None:
    engine = make_engine(args.db)
    run_migrations(engine)
    print(f"schema up to date: {args.db}")


def cmd_create_trader(args: argparse.Namespace) -> None:
    engine = make_engine(args.db)
    run_migrations(engine)
    with make_session(engine) as sess:
        trader = m.Trader(
            display_name=args.name,
            login_id=args.login_id,
            password_hash="(not set: phase 2)",
            created_at=datetime.now(UTC),
            development_data=args.development_data,
        )
        sess.add(trader)
        sess.flush()
        _log(sess, os.environ.get("USER", "admin"), "create_trader", args.login_id)
        sess.commit()
        flag = " (development data)" if args.development_data else ""
        print(f"trader {trader.id}: {args.login_id}{flag}")


def cmd_classify(args: argparse.Namespace) -> None:
    """Classify an existing account's history as development data, or as real.

    ``create-trader`` could set this at creation and nothing could change it
    afterwards, which is the wrong way round: an account is created through an
    sign-up, where nobody is asked this, and the classification is a decision made
    about a partner's history after talking to him.

    It is not a cosmetic flag. A development-data account may be shown the
    unreviewed consent text, and PRD decision 21 says that partner receives an
    addendum telling him his history was used to build the product. Printing the
    reminder is the closest this command can come to making that happen.
    """
    engine = make_engine(args.db)
    run_migrations(engine)
    with make_session(engine) as sess:
        trader = _trader(sess, args.login_id)
        trader_id = trader.id
        before = trader.development_data
        trader.development_data = args.development_data
        action = "classify_development_data" if args.development_data else "classify_real"
        _log(sess, os.environ.get("USER", "admin"), action, args.login_id)
        sess.commit()
    log.info(
        "classify trader=%s development_data=%s changed=%s",
        trader_id,
        args.development_data,
        before != args.development_data,
    )

    if before == args.development_data:
        print(f"{args.login_id}: unchanged")
        return
    if args.development_data:
        print(f"{args.login_id}: development data")
        print("  send the addendum: his history was used to build the product (PRD decision 21)")
    else:
        print(f"{args.login_id}: a real account")
        print("  he can no longer be shown unreviewed consent text")


def cmd_delete_trader(args: argparse.Namespace) -> None:
    """Delete a trader and everything derived from him, on his request.

    The page is how a trader does it himself. This is for the request that arrives
    as a message, which at stage 0 is how most of them will: the runbook says to
    record who asked and when, and this writes the same record the page writes.

    It prints what came out by table and by file count. It prints no trade.
    """
    from services.production.accounts import deletion

    engine = make_engine(args.db)
    run_migrations(engine)
    store = file_store()
    with make_session(engine) as sess:
        trader = _trader(sess, args.login_id)
        if not args.yes:
            raise SystemExit(
                f"this deletes {args.login_id} and everything derived from him, and "
                "it cannot be undone. Add --yes when you mean it."
            )
        trader_id = trader.id
        _log(sess, os.environ.get("USER", "admin"), "delete_trader", args.login_id)
        record = deletion.delete_trader(sess, store, trader=trader)
        removed = record.what_removed
        sess.commit()
    log.info("deletion trader=%s outcome=deleted", trader_id)
    print(f"deleted {args.login_id}")
    print(f"  removed   {removed}")
    print("  retained  the consent record and this deletion record")
    print("  backups   roll off within 30 days; check them per the runbook")


def import_file(
    sess,
    trader: m.Trader,
    path: Path,
    *,
    source_account: str = "A",
    export_date: str | None = None,
    production: bool = False,
) -> m.Import:
    """Read one file into a trader's record, as the admin import does, and commit it.

    The one path for ``import`` and for the staging re-seed: the file goes
    through the encrypted store, is planned, written and has its Journals made.
    """
    content = path.read_bytes()
    text = pl.text_of(content)
    # Through the same encrypted store the upload route uses. This wrote the
    # file in plaintext until 21 Oct 2026, which meant an admin-imported
    # tradebook sat unencrypted on the disk and survived the trader's own
    # deletion -- the deletion record said "files_deleted: 0" and that is how
    # it was found. ADR-007 says raw files are encrypted at rest; this is the
    # path that was not.
    store = file_store()
    kept = store.put(content)
    digest = kept.sha256

    existing = persist.existing_days(sess, trader=trader, source_account=source_account)
    plan = pl.plan_import(
        text,
        context=pl.ImportContext(
            trader_id=str(trader.id),
            source_account=source_account,
            code_version=code_version(),
            existing_days=existing,
            export_date=export_date,
            export_date_source="admin" if export_date else None,
            charges=persist.charges_input(sess, trader),
            closes=persist.closes_for(sess, pl.closes_needed(text)),
        ),
        production=production,
    )
    imp = persist.write_plan(
        sess,
        trader=trader,
        plan=plan,
        raw_sha256=digest,
        original_name=path.name,
        stored_path=str(kept.path),
        size=kept.size,
        source_account=source_account,
    )
    sess.commit()
    gen.for_import(sess, trader=trader)
    sess.commit()
    return imp


def cmd_import(args: argparse.Namespace) -> None:
    engine = make_engine(args.db)
    run_migrations(engine)

    with make_session(engine) as sess:
        trader = _trader(sess, args.login_id)
        imp = import_file(
            sess,
            trader,
            Path(args.file),
            source_account=args.source_account,
            export_date=args.export_date,
            production=args.production,
        )
        print(f"import {imp.id}: {imp.outcome.value}")
        _print_review(sess, imp)


def cmd_reseed_uat(args: argparse.Namespace) -> None:
    """Print how many staging test accounts were re-seeded, and nothing that names one."""
    from services.production.api import uat_reseed

    try:
        engine = make_engine(args.db)
        run_migrations(engine)
        result = uat_reseed.reseed(engine, Path(args.file))
    except Exception as exc:  # noqa: BLE001 - the refresh goes on without test accounts
        print(uat_reseed.NONE)
        print(f"the re-seed failed ({type(exc).__name__})")
        return
    for line in result.lines():
        print(line)


def cmd_wrong_reports(args: argparse.Namespace) -> None:
    """What traders said is wrong, for whoever checks reconstruction (TICKET-825).

    v1 has no email (ADR-007), so this is the route: Wrong answers, and any answer
    with a note. Reading a trader's words is logged, as the other admin actions are.
    """
    engine = make_engine(args.db)
    with make_session(engine) as sess:
        found = sess.execute(
            select(m.ReportFeedback, m.Trader.login_id)
            .join(m.Trader, m.Trader.id == m.ReportFeedback.trader_id)
            .where(or_(m.ReportFeedback.answer == "wrong", m.ReportFeedback.note.is_not(None)))
            .order_by(m.ReportFeedback.id)
        ).all()
        for row, login_id in found:
            about = row.trading_day or "whole report"
            note = " ".join((row.note or "(no note)").split())
            print(
                f"{row.answered_at:%Y-%m-%d}  {login_id}  import {row.import_id}  "
                f"{about}  {row.answer}  {note}"
            )
        _log(sess, os.environ.get("USER", "admin"), "wrong_reports", None)
        sess.commit()


def cmd_review(args: argparse.Namespace) -> None:
    engine = make_engine(args.db)
    with make_session(engine) as sess:
        imp = sess.get(m.Import, args.import_id)
        if imp is None:
            raise SystemExit(f"no import {args.import_id}")
        _print_review(sess, imp)


def _print_review(sess, imp: m.Import) -> None:
    """Counts, outcomes and reasons. No trade data (design section 5, sealing)."""
    print(f"  outcome        {imp.outcome.value}")
    if imp.rejection_text:
        print(f"  rejection      {imp.rejection_text}")
        return
    print(
        f"  rows           {imp.rows_in} in, {imp.rows_parsed} parsed, {imp.rows_excluded} excluded"
    )
    print(f"  trips          {imp.trips_reconstructed} reconstructed, {imp.trips_refused} refused")
    print(f"  fees           {'present' if imp.fees_available else 'absent (figures are gross)'}")
    print(f"  journal unit   {imp.density_default_unit} (density default)")
    partial = imp.partial_fields or "[]"
    if "instrument profile" in partial:
        print("  profiles       MISSING for some instruments - see partial_fields")
    print(
        f"  versions       code {imp.code_version}, adapter {imp.adapter_id} "
        f"{imp.adapter_version}, profiles {imp.profile_versions}"
    )
    print(f"  digest         {imp.snapshot_digest}")

    flagged = sess.scalars(
        select(m.ImportRow).where(m.ImportRow.import_id == imp.id, m.ImportRow.flag.is_not(None))
    ).all()
    if flagged:
        groups = {r.dup_group for r in flagged}
        print(f"  duplicates     {len(flagged)} rows in {len(groups)} groups, flagged not dropped")
        print("                 trip counts include them until the trader confirms")

    days = sess.scalars(
        select(m.TradingDayVersion).where(m.TradingDayVersion.import_id == imp.id)
    ).all()
    for day in days:
        shrank = "  <- SHRANK" if day.day_shrank else ""
        print(
            f"  {day.trading_day}     {day.rows_before} -> {day.rows_after} "
            f"({day.diff.value}){shrank}"
        )


def cmd_market_sync(args: argparse.Namespace) -> None:
    import time

    from services.production.market import fyers, renewal, sync, token
    from services.production.prices import layer
    from services.shared.market import fyers_history as fh

    engine = make_engine(args.db)
    now = datetime.now(UTC)
    with make_session(engine) as sess:
        app = fyers.from_env()
        file_key = os.environ["SCOPE_FILE_KEY"]
        login = token.read(sess, file_key, now=now) if app else None
        if app is not None and login is None:
            login, failed = renewal.renew(sess, app, file_key, now=now)
            sess.commit()
            if failed:
                print(f"market-sync: renewing the Fyers login failed: {failed}")
            elif login:
                print("market-sync: renewed the day's Fyers login from the refresh token")
        if app is None or login is None:
            sync.needs_login(sess, now=now)
            sess.commit()
            print("market-sync: needs login" + ("" if app else " (no Fyers keys on this server)"))
            return
        client = fyers.Paced(
            fyers.history_client(app, login), clock=time.monotonic, sleep=time.sleep
        )
        today = datetime.now(fh.IST).date()
        report = sync.run(sess, client, root=layer.market_dir(), today=today, now=now)
        sess.commit()
        closes = sync.keep_closes(sess, client, today=today)
        sess.commit()
        missing = sync.closes_missing(sess, today=today)
    for underlying, kept in closes.items():
        print(f"  {underlying} closes: {kept if isinstance(kept, str) else f'{kept} days kept'}")
        without = missing[underlying]
        print(
            f"  {underlying} closes: "
            + (
                f"trading days with no close: {len(without)}, first {without[0]}"
                if without
                else f"every trading day held from {sync.CLOSES_FROM} "
                f"to {sync.closes_checked_to(underlying, today)}"
            )
        )
    for underlying, line in report.items():
        if underlying == "stocks":
            print(
                f"  stock days: {line['fetched']} fetched, {line['waiting']} waiting, "
                f"{line['gave up']} given up"
            )
            continue
        said = (
            line.get("broker")
            or line.get("note")
            or f"{line['added']} days added, last {line.get('last')}"
        )
        print(f"  {underlying}: {said}")
        for day, why in line["refused"]:
            print(f"    refused {day}: {why}")


def cmd_broker_sync(args: argparse.Namespace) -> None:
    """Fetch every live broker connection after the close (broker_sync). Logs outcomes and counts
    only, never a key, a token or an account."""
    import dataclasses
    from datetime import date
    from types import SimpleNamespace
    from zoneinfo import ZoneInfo

    from services.production.api import broker_sync
    from services.production.api.settings import Settings

    today = (
        date.fromisoformat(args.today)
        if args.today
        else datetime.now(ZoneInfo("Asia/Kolkata")).date()
    )
    day = broker_sync.trading_day(today)
    if day == broker_sync.CLOSED:
        print(f"broker-sync: {today.isoformat()} is not a trading day; nothing fetched")
        return
    if day == broker_sync.UNKNOWN:
        print(f"broker-sync: calendar has no data for {today.isoformat()}; syncing anyway")
    settings = dataclasses.replace(Settings.from_env(), database_url=args.db)
    engine = make_engine(args.db)
    state = SimpleNamespace(settings=settings, code_version=code_version(), engine=engine)
    with make_session(engine) as sess:
        outcomes = broker_sync.run(
            sess,
            SimpleNamespace(app=SimpleNamespace(state=state)),
            today=today,
            login_ids=frozenset(args.login_id) if args.login_id else None,
        )
    print(f"broker-sync: {today.isoformat()}: {len(outcomes)} connections")


def cmd_bar_figures(args: argparse.Namespace) -> None:
    """Work out pending imports' bar figures (TICKET-999). The timer runs it after market-sync.
    Each import is committed before the next, so the write lock is let go between them, and a
    run stops at --max-imports or --max-seconds, leaving the rest for the next run. Prints
    counts only."""
    from services.production.market import bar_figures

    engine = make_engine(args.db)
    with make_session(engine) as sess:
        counts = bar_figures.run(
            sess,
            now=datetime.now(UTC),
            code_version=code_version(),
            max_imports=args.max_imports,
            max_seconds=args.max_seconds,
        )
    done, waiting = counts.get(bar_figures.DONE, 0), counts.get(bar_figures.WAITING, 0)
    left = counts.get(bar_figures.LEFT, 0)
    print(
        f"bar-figures: {done} imports done, {waiting} waiting for days, "
        f"{left} left for the next run"
    )


DRAFT_NOTE = """\
# A draft map, made from the column names of an upload no map reads (cli draft-map), by the
# synonym table in ctr/adapters/draft_map.py: nothing else of the file was kept or read. Not
# verified, and not complete: fill in the broker, the words, the formats and the decoder, make a
# made-up fixture in this shape with its golden, and verify it (docs/runbooks/adding-a-broker.md).
"""


def cmd_draft_map(args: argparse.Namespace) -> None:
    """Write a draft map from a stored unknown header. Reads the header's names, nothing else."""
    import yaml

    from services.production.ctr.adapters import draft_map

    engine = make_engine(args.db)
    with make_session(engine) as sess:
        row = sess.get(m.UnknownHeader, args.header_id)
        if row is None:
            raise SystemExit(f"no unknown header with id {args.header_id}")
        made = draft_map.draft(tuple(row.columns.split(",")))
    out = Path(args.out or f"draft_{args.header_id}_filemap.yaml")
    out.write_text(
        DRAFT_NOTE + yaml.safe_dump(made, sort_keys=False, allow_unicode=True), encoding="utf-8"
    )
    print(f"draft map: {out} (verified: false)")
    for pick in made["picks"]:
        print(f"  {pick['field']}: {pick['column']} (score {pick['score']})")
    if made["missing"]:
        print(f"  not found: {', '.join(made['missing'])}")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="scope", description=__doc__)
    parser.add_argument("--db", default=DEFAULT_DB)
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("init-db").set_defaults(func=cmd_init_db)

    create = sub.add_parser("create-trader")
    create.add_argument("--login-id", required=True)
    create.add_argument("--name", required=True)
    create.add_argument("--development-data", action="store_true")
    create.set_defaults(func=cmd_create_trader)

    imp = sub.add_parser("import")
    imp.add_argument("--login-id", required=True)
    imp.add_argument("--file", required=True)
    imp.add_argument("--source-account", default="A")
    imp.add_argument("--export-date")
    imp.add_argument(
        "--production", action="store_true", help="refuse an unverified broker file map (TD-024)"
    )
    imp.set_defaults(func=cmd_import)

    reseed = sub.add_parser("reseed-uat", help="re-create the staging test accounts and uploads")
    reseed.add_argument("--file", required=True, help="the root-only seed file")
    reseed.set_defaults(func=cmd_reseed_uat)

    delete = sub.add_parser("delete-trader")
    delete.add_argument("--login-id", required=True)
    delete.add_argument("--yes", action="store_true", help="required: this cannot be undone")
    delete.set_defaults(func=cmd_delete_trader)

    classify = sub.add_parser("classify")
    classify.add_argument("--login-id", required=True)
    how = classify.add_mutually_exclusive_group(required=True)
    how.add_argument("--development-data", dest="development_data", action="store_true")
    how.add_argument("--real", dest="development_data", action="store_false")
    classify.set_defaults(func=cmd_classify)

    review = sub.add_parser("review")
    review.add_argument("--import-id", type=int, required=True)
    review.set_defaults(func=cmd_review)

    sub.add_parser("wrong-reports").set_defaults(func=cmd_wrong_reports)

    sub.add_parser("market-sync").set_defaults(func=cmd_market_sync)
    figures = sub.add_parser("bar-figures", help="work out pending imports' bar figures")
    figures.add_argument("--max-imports", type=int, help="take at most this many imports")
    figures.add_argument(
        "--max-seconds", type=float, help="start no import once this many seconds have passed"
    )
    figures.set_defaults(func=cmd_bar_figures)

    syncing = sub.add_parser("broker-sync", help="fetch every live broker connection")
    syncing.add_argument("--today", help="the India date to run for (YYYY-MM-DD); default today")
    syncing.add_argument(
        "--login-id", action="append", help="only this trader (repeatable): staging's check"
    )
    syncing.set_defaults(func=cmd_broker_sync)

    drafting = sub.add_parser("draft-map", help="draft a broker's map from an unknown header")
    drafting.add_argument("header_id", type=int)
    drafting.add_argument("--out", help="where to write it; draft_<id>_filemap.yaml by default")
    drafting.set_defaults(func=cmd_draft_map)

    args = parser.parse_args(argv)
    request_log.configure_logging()
    args.func(args)


if __name__ == "__main__":
    main(sys.argv[1:])
