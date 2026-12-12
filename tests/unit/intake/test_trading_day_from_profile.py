"""A trip's stored trading_day is the instrument profile's day (TICKET-965, TD-026).

definitions_v1.md section 1: the trading day is the entry's calendar date in the
instrument's own timezone. ``pipeline.plan_import`` computes it for the day diffs;
``persist.write_plan`` must store that same day, not the stamp's own date.

The non-IST profile is built in the test (a copy of the MCX_WIDGETOIL fixture
profile with its zone changed to America/Chicago, in tmp_path). Nothing is added
to the production profiles folder.

Expected days, worked by hand BEFORE the run (data/fixtures/duplicates/clean.csv, file
times are IST, UTC+5:30; 14 Oct 2026 is before US clocks go back on 1 Nov, so
Chicago is on daylight time, UTC-5):

  trip 1 enters 14 Oct 09:20:01 IST = 03:50:01 UTC 14 Oct
         = 22:50:01 CDT on 13 Oct   -> Chicago day 2026-10-13 (the stamp's date: 14 Oct)
  trip 2 enters 14 Oct 13:40:07 IST = 08:10:07 UTC 14 Oct
         = 03:10:07 CDT on 14 Oct   -> Chicago day 2026-10-14 (the stamp's date: 14 Oct)

So the two readings differ on trip 1 only, which is the case the gate needs. The
fills on the same file fall 13 Oct (09:20 and 10:11 IST are 22:50 and 23:41 CDT) and
14 Oct (13:40 and 14:55 IST), so the day diffs are for 13 Oct and 14 Oct.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest
from sqlalchemy import select

from services.production.ctr.intake import persist
from services.production.ctr.intake import pipeline as pl
from services.production.db import models as m
from services.production.db.session import make_engine, make_session, run_migrations
from services.production.mirror import loader

DUPES = Path("data/fixtures/duplicates")
PROFILES = Path("services/production/ctr/profiles")


def _session(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path / 'scope.db'}")
    run_migrations(engine)
    return make_session(engine)


def _trader(sess) -> m.Trader:
    trader = m.Trader(
        display_name="Fixture", login_id="fx", password_hash="x", created_at=datetime.now(UTC)
    )
    sess.add(trader)
    sess.flush()
    return trader


def _plan() -> pl.ImportPlan:
    return pl.plan_import(
        (DUPES / "clean.csv").read_text(),
        context=pl.ImportContext(
            trader_id="fx",
            source_account="A",
            code_version="testsha",
            existing_days={},
            export_date="2026-10-18",
            export_date_source="trader",
        ),
    )


def _stored_days(tmp_path) -> list[str]:
    with _session(tmp_path) as sess:
        persist.write_plan(
            sess,
            trader=_trader(sess),
            plan=_plan(),
            raw_sha256="d" * 64,
            original_name="clean.csv",
            stored_path="/tmp/clean.csv",
            size=1,
        )
        sess.commit()
        rows = sess.scalars(select(m.Trip).order_by(m.Trip.entry_ts)).all()
        return [r.trading_day for r in rows]


@pytest.fixture
def chicago_profiles(tmp_path, monkeypatch):
    """The fixture instrument's profile, in a US zone, in a folder of its own."""
    folder = tmp_path / "profiles"
    folder.mkdir()
    text = (PROFILES / "MCX_WIDGETOIL.yaml").read_text(encoding="utf-8")
    assert "timezone: Asia/Kolkata" in text
    (folder / "MCX_WIDGETOIL.yaml").write_text(
        text.replace("timezone: Asia/Kolkata", "timezone: America/Chicago"), encoding="utf-8"
    )
    monkeypatch.setattr(pl, "PROFILE_DIR", folder)
    return folder


def test_a_non_ist_profile_stores_its_own_trading_day(tmp_path, chicago_profiles):
    """Gate 2: trip 1 is 22:50 on 13 Oct in Chicago, though its stamp reads 14 Oct (UTC)."""
    assert _stored_days(tmp_path) == ["2026-10-13", "2026-10-14"]


def test_the_stored_days_are_the_days_the_diffs_were_taken_on(tmp_path, chicago_profiles):
    """Gate 1: trips and diffs name the same days, as one rule decides both."""
    plan = _plan()
    assert {d.trading_day for d in plan.day_diffs} == {"2026-10-13", "2026-10-14"}
    assert set(_stored_days(tmp_path)) == {d.trading_day for d in plan.day_diffs}


def test_an_ist_profile_still_stores_the_stamps_own_date(tmp_path):
    """Nothing moves for IST: both trips enter on 14 Oct in India and in UTC."""
    assert _stored_days(tmp_path) == ["2026-10-14", "2026-10-14"]


def test_the_mirror_reads_the_stored_trading_day(tmp_path, chicago_profiles):
    """Gate 1, the Mirror: one function decides the day, and the Mirror reads what it stored.

    The loader reads its own profile folder, not the one the import used (here the shipped
    IST profile, as the fixture patches only the pipeline's), so a day it works out for
    itself comes out as the stamp's IST date, 14 Oct, where the stored trip says 13 Oct.
    A position's day is its first leg's stored day. Every Mirror trip must carry the day
    its stored trip carries, whatever the Mirror's own profile says.
    """
    with _session(tmp_path) as sess:
        trader = _trader(sess)
        persist.write_plan(
            sess,
            trader=trader,
            plan=_plan(),
            raw_sha256="d" * 64,
            original_name="clean.csv",
            stored_path="/tmp/clean.csv",
            size=1,
        )
        sess.commit()
        rows = sess.scalars(select(m.Trip).order_by(m.Trip.entry_ts, m.Trip.id)).all()
        stored: dict[str, str] = {}
        for row in rows:
            stored.setdefault(row.position_id or row.trip_id, row.trading_day)
        mirror, _ = loader.load_for(sess, trader)
    assert stored and {t.trip_id for t in mirror} == set(stored)
    assert {t.trip_id: t.trading_day for t in mirror} == stored
