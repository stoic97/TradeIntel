"""TICKET-1408: the bar-figure job lets go of the database between imports.

On production (SQLite in WAL mode, one writer at a time) ``cli bar-figures`` opened one session,
worked out every pending import and committed once at the end, so it held the write lock for
minutes and a request that wrote (the row ``/admin`` adds on a visit) failed with "database is
locked" and answered 500. Here: the job commits after each import and a second connection writes
between them (gate 1); one run does a bounded amount of work and leaves the rest pending (gate 2);
a request that meets a write lock held longer than SQLite's old five-second wait still renders
(gate 3); and an import worked out while its underlying had no series is worked out again once the
series is in (gate 4). Every trade and every bar here is made up.
"""

from __future__ import annotations

import os
import sqlite3
import threading
import time as clock
from datetime import UTC, date, datetime, time, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.exc import OperationalError

from services.production.api import cli
from services.production.db import models as m
from services.production.db.session import make_engine, make_session, run_migrations
from services.production.market import bar_figures as BF
from services.production.prices import layer as L
from services.shared.schemas import scope_v1 as s
from tests.helpers.admin_page import add_import, admin_client, admin_page_app
from tests.helpers.bar_days import P, day_rows, seed

IST = timezone(timedelta(hours=5, minutes=30))
MON = date(2026, 3, 2)
NOW = datetime(2026, 3, 20, 5, 0, tzinfo=UTC)
OLD_WAIT_SECONDS = 5  # sqlite3.connect's default timeout, the wait every request had before
QUICK = 0.2  # the second writer's own wait: long enough for a free lock, far short of a held one


@pytest.fixture()
def engine():
    e = make_engine(os.environ["SCOPE_DB"])
    run_migrations(e)
    return e


def db_path(engine) -> str:
    return str(engine.url.database)


def pending_imports(engine, n: int, *, nifty_trip: bool = False) -> list[int]:
    """``n`` imports for one made-up trader, each with its pending job; returns the import ids.
    With ``nifty_trip`` each import holds one bought NIFTY call, entered 09:20:30, out 09:40."""
    with make_session(engine) as sess:
        trader = m.Trader(display_name="Lock", login_id="lock", password_hash="x", created_at=NOW)
        sess.add(trader)
        sess.flush()
        ids = []
        for i in range(n):
            imp = add_import(sess, trader.id, at=NOW + timedelta(minutes=i), trips=int(nifty_trip))
            if nifty_trip:
                sess.add(
                    m.Trip(
                        import_id=imp.id,
                        trip_id=f"n{i}",
                        trading_day=MON.isoformat(),
                        exchange="NSE",
                        symbol="NIFTY",
                        segment="OPT",
                        direction="LONG",
                        option_type="CE",
                        strike=Decimal(22000),
                        entry_ts=datetime(2026, 3, 2, 9, 20, 30, tzinfo=IST).astimezone(UTC),
                        exit_ts=datetime(2026, 3, 2, 9, 40, tzinfo=IST).astimezone(UTC),
                        quantity=1,
                        entry_price=Decimal(100),
                        exit_price=Decimal(105),
                        gross=Decimal(5),
                        fees=Decimal(0),
                        net=Decimal(5),
                        fees_available=False,
                        risk_unit_source=s.RiskUnitSourceV1.PREMIUM_PAID,
                    )
                )
            sess.add(
                m.BarFigureJob(
                    import_id=imp.id, trader_id=trader.id, state=BF.PENDING, requested_at=NOW
                )
            )
            ids.append(imp.id)
        sess.commit()
        return ids


def states(engine) -> list[str]:
    with make_session(engine) as sess:
        return list(sess.scalars(select(m.BarFigureJob.state).order_by(m.BarFigureJob.id)))


# ---------- gate 1: a commit after each import ----------


def test_the_job_commits_each_import_and_a_second_session_writes_between_them(
    engine, tmp_path, monkeypatch, capsys
):
    pending_imports(engine, 3)
    monkeypatch.setenv("SCOPE_MARKET_DIR", str(tmp_path / "market"))
    real_work = BF.work
    seen: list[tuple[int, str]] = []

    def work_then_note(sess, job, *args, **kwargs):
        # before each import after the first: another connection, with a short wait of its own,
        # writes a row and reads what the job has stored so far
        if seen:
            other = sqlite3.connect(db_path(engine), timeout=QUICK)
            try:
                other.execute(
                    "INSERT INTO admin_action (actor, action, target, at) VALUES (?, ?, ?, ?)",
                    ("test", "between_imports", str(job.id), NOW.isoformat()),
                )
                other.commit()
                done = other.execute(
                    "SELECT count(*) FROM bar_figure_job WHERE state = ?", (BF.DONE,)
                ).fetchone()[0]
                seen.append((job.id, f"wrote, {done} done"))
            except sqlite3.OperationalError as exc:
                seen.append((job.id, f"refused: {exc}"))
            finally:
                other.close()
        else:
            seen.append((job.id, "first"))
        return real_work(sess, job, *args, **kwargs)

    monkeypatch.setattr(BF, "work", work_then_note)
    cli.main(["--db", os.environ["SCOPE_DB"], "bar-figures"])
    assert seen == [(1, "first"), (2, "wrote, 1 done"), (3, "wrote, 2 done")]
    with make_session(engine) as sess:
        between = sess.scalars(
            select(m.AdminAction.target).where(m.AdminAction.action == "between_imports")
        ).all()
    assert sorted(between) == ["2", "3"]
    assert states(engine) == [BF.DONE] * 3
    assert "bar-figures: 3 imports done, 0 waiting for days, 0 left for the next run" in (
        capsys.readouterr().out
    )


# ---------- gate 2: a bounded run ----------


def test_one_run_takes_at_most_its_number_of_imports_and_leaves_the_rest_pending(
    engine, tmp_path, monkeypatch, capsys
):
    pending_imports(engine, 3)
    monkeypatch.setenv("SCOPE_MARKET_DIR", str(tmp_path / "market"))
    db = os.environ["SCOPE_DB"]
    cli.main(["--db", db, "bar-figures", "--max-imports", "2"])
    assert states(engine) == [BF.DONE, BF.DONE, BF.PENDING]
    assert "bar-figures: 2 imports done, 0 waiting for days, 1 left for the next run" in (
        capsys.readouterr().out
    )
    cli.main(["--db", db, "bar-figures", "--max-imports", "2"])
    assert states(engine) == [BF.DONE] * 3


def test_one_run_starts_no_import_once_its_seconds_are_spent(engine, tmp_path):
    pending_imports(engine, 3)
    ticks = iter([0.0, 6.0, 12.0, 18.0])  # the clock read at the start and after each import
    with make_session(engine) as sess:
        counts = BF.run(
            sess,
            L.Prices(data_dir=tmp_path),
            now=NOW,
            code_version="t",
            max_seconds=10,
            clock=lambda: next(ticks),
        )
    # 6 seconds after the first import is under 10, so a second starts; 12 after it is not
    assert counts == {BF.DONE: 2, BF.LEFT: 1}
    assert states(engine) == [BF.DONE, BF.DONE, BF.PENDING]


def test_pending_imports_go_before_waiting_ones_so_a_full_run_never_starves_them(engine, tmp_path):
    first, second, third = pending_imports(engine, 3)
    with make_session(engine) as sess:
        job = sess.scalars(select(m.BarFigureJob).where(m.BarFigureJob.import_id == first)).one()
        job.state, job.updated_at = BF.WAITING, NOW - timedelta(days=1)
        sess.commit()
    with make_session(engine) as sess:
        BF.run(sess, L.Prices(data_dir=tmp_path), now=NOW, code_version="t", max_imports=2)
    with make_session(engine) as sess:
        by_import = dict(sess.execute(select(m.BarFigureJob.import_id, m.BarFigureJob.state)).all())
    assert by_import == {first: BF.WAITING, second: BF.DONE, third: BF.DONE}


def test_the_market_unit_states_the_runs_bound_and_keeps_its_limits():
    unit = Path("deploy/scope-market.service").read_text(encoding="utf-8")
    start = next(
        line
        for line in unit.splitlines()
        if line.startswith("ExecStart=") and "bar-figures" in line
    )
    assert "--max-imports " in start and "--max-seconds " in start, start
    seconds = int(start.split("--max-seconds ")[1].split()[0])
    budget = unit.split("TimeoutStartSec=")[1].split()[0]
    assert budget == "15min" and 0 < seconds < 15 * 60 / 2  # half the unit's time, at most
    for limit in ("Nice=10", "CPUQuota=50%", "MemoryMax=200M"):
        assert f"\n{limit}\n" in unit, limit


# ---------- gate 3: a request that meets the lock waits ----------


def test_admin_still_renders_while_a_write_lock_is_held_longer_than_the_old_wait(monkeypatch):
    app = admin_page_app(monkeypatch)
    client = admin_client(app, app.state.engine)
    held = OLD_WAIT_SECONDS + 1.5
    locked, released = threading.Event(), threading.Event()

    def hold_the_lock():
        writer = sqlite3.connect(str(app.state.engine.url.database), timeout=QUICK)
        writer.execute("BEGIN IMMEDIATE")  # the write lock, as the job held it
        locked.set()
        clock.sleep(held)
        writer.rollback()
        writer.close()
        released.set()

    holder = threading.Thread(target=hold_the_lock)
    holder.start()
    assert locked.wait(5)
    started = clock.monotonic()
    try:
        got = client.get("/admin")
        status, text = got.status_code, got.text
    except OperationalError as exc:  # the test client raises what the server answers 500 for
        status, text = 500, str(exc)
    waited = clock.monotonic() - started
    holder.join()
    assert released.is_set()
    assert status == 200, text[:200]
    assert waited > OLD_WAIT_SECONDS  # it did meet the lock, and waited past the old limit
    assert "database is locked" not in text


# ---------- gate 4: a series seeded after the import ----------


def test_an_import_worked_out_with_no_series_is_worked_out_again_once_the_series_is_in(
    engine, tmp_path
):
    (imp_id,) = pending_imports(engine, 1, nifty_trip=True)
    market = tmp_path / "market"
    market.mkdir()
    with make_session(engine) as sess:
        BF.run(sess, L.Prices(data_dir=market), now=NOW, code_version="t")
    with make_session(engine) as sess:
        row = sess.scalars(
            select(m.BarTradeFigure).where(m.BarTradeFigure.import_id == imp_id)
        ).one()
        assert (row.underlying, row.reason, row.took) == ("NIFTY", BF.NO_SERIES, None)
    assert states(engine) == [BF.DONE]

    # nothing re-uploaded: the series arrives, and the next run alone fills the trade in
    over = {time(9, 40): (P, P + 21, P, P + 21)}  # the exit minute's close, 21 above the entry's
    seed(market, "NIFTY", {MON: day_rows(MON, time(9, 15), time(15, 30), P, over)})
    with make_session(engine) as sess:
        counts = BF.run(sess, L.Prices(data_dir=market), now=NOW, code_version="t")
    assert counts == {BF.DONE: 1}
    with make_session(engine) as sess:
        row = sess.scalars(
            select(m.BarTradeFigure).where(m.BarTradeFigure.import_id == imp_id)
        ).one()
    assert row.reason is None and Decimal(row.took) == Decimal(21)  # 22021 - 22000, his way


def test_an_import_whose_underlying_still_has_no_series_is_not_worked_out_again(engine, tmp_path):
    pending_imports(engine, 1, nifty_trip=True)
    market = tmp_path / "market"
    market.mkdir()
    with make_session(engine) as sess:
        BF.run(sess, L.Prices(data_dir=market), now=NOW, code_version="t")
    with make_session(engine) as sess:
        assert BF.run(sess, L.Prices(data_dir=market), now=NOW, code_version="t") == {}
