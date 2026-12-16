"""TICKET-1146: a challenge keeps the exchange it was started on.

Its days are the trading days of the exchange most of his trades are on, in the sessions he trades
there. That used to be worked out again every time a page was drawn, so a later upload with a
different majority re-dated the challenge's past days against another calendar. Now the exchange and
its sessions are written on the challenge row when it starts, every count reads them from there,
and a challenge started before this change is filled once by a data migration. Every trade and date
here is made up; the expected days and counts are worked by hand in the comments, from the
exchanges' own circulars in the closures file and not from the page.
"""

from __future__ import annotations

import importlib
import json
import re
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

import sqlalchemy as sa
from fastapi.testclient import TestClient
from sqlalchemy import select

from services.production.api import formatting
from services.production.api.app import create_app
from services.production.db import models as m
from services.production.db.session import make_engine, make_session, run_migrations
from services.shared.market import closures
from services.shared.schemas import scope_v1 as s
from tests.helpers.upload import CSRF, sign_up

IST = ZoneInfo("Asia/Kolkata")
SHAPE = {"NSE": ("WIDGET", "EQ", 1), "MCX": ("WIDGETOIL", "OPT", 100)}  # symbol, segment, one lot


def at(day: str, hhmm: str) -> datetime:
    return datetime.fromisoformat(f"{day}T{hhmm}:00").replace(tzinfo=IST)


def add_import(engine, rows: list[tuple[str, str, str]]) -> None:
    """One more upload of made-up trades, (day, India time, exchange) each; the newest is current."""
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader)).one()
        number = len(sess.scalars(select(m.Import.id)).all()) + 1
        raw = m.RawFile(
            trader_id=trader.id,
            sha256=f"{number:064x}",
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
            code_version="x",
            outcome=s.ImportOutcome.ACCEPTED_PARTIAL_FIELDS,
            rows_in=len(rows),
            rows_parsed=len(rows),
            rows_excluded=0,
            fees_available=False,
            version_no=1,
            trips_reconstructed=len(rows),
            density_default_unit="day",
            created_at=datetime.now(UTC),
        )
        sess.add(imp)
        sess.flush()
        for i, (day, hhmm, exchange) in enumerate(rows):
            symbol, segment, lot = SHAPE[exchange]
            sess.add(
                m.Trip(
                    import_id=imp.id,
                    trip_id=f"t{imp.id}-{i}",
                    trading_day=day,
                    exchange=exchange,
                    symbol=symbol,
                    segment=segment,
                    direction="LONG",
                    entry_ts=at(day, hhmm),
                    exit_ts=at(day, hhmm),
                    quantity=lot,
                    entry_price=Decimal(100),
                    exit_price=Decimal(100),
                    gross=Decimal(0),
                    fees=Decimal(0),
                    net=Decimal(0),
                    fees_available=False,
                    risk_unit_source=s.RiskUnitSourceV1.PREMIUM_PAID,
                )
            )
        sess.commit()


def token(client, path="/challenge"):
    found = CSRF.search(client.get(path).text)
    assert found, f"no form on {path}"
    return found.group(1)


def main_of(page: str) -> str:
    return re.search(r"<main.*?</main>", page, re.DOTALL).group(0)


def words(page: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", main_of(page)))


# Friday 20 Nov 2026 is the last day of his first file: three NSE trades by day and one MCX
# trade in the evening, so NSE is the exchange most of his trades are on, in its one session.
FIRST_FILE = [("2026-11-20", "10:00", "NSE")] * 3 + [("2026-11-20", "19:00", "MCX")]
# His next file replaces it as the current one and has more MCX than NSE: three MCX evening trades
# (two on Tuesday 24 Nov) and one NSE trade. MCX is now the majority, in the evening session.
SECOND_FILE = [
    ("2026-11-23", "19:00", "MCX"),
    ("2026-11-24", "19:00", "MCX"),
    ("2026-11-24", "20:00", "MCX"),
    ("2026-11-23", "10:00", "NSE"),
]

# Ten trading days from Monday 23 Nov, on NSE's calendar. Tuesday 24 Nov is shut on NSE (Prakash
# Gurpurb, in the closures file) though MCX's evening session is open that day, so:
#   23 Nov, 25, 26, 27, 30 Nov, 1, 2, 3, 4, 7 Dec     (24 Nov is not one of them)
# On MCX's evening calendar the same ten would be 23, 24, 25, 26, 27, 30 Nov, 1, 2, 3, 4 Dec.
NSE_DAYS = [
    "2026-11-23",
    "2026-11-25",
    "2026-11-26",
    "2026-11-27",
    "2026-11-30",
    "2026-12-01",
    "2026-12-02",
    "2026-12-03",
    "2026-12-04",
    "2026-12-07",
]
SHUT_ON_NSE = "2026-11-24"


def start_nse_challenge(client, engine, monkeypatch):
    add_import(engine, FIRST_FILE)
    rc = importlib.import_module("services.production.api.routes_challenge")
    monkeypatch.setattr(rc, "trader_today", lambda: date(2026, 11, 20))
    client.post(
        "/rules/set",
        data={
            "factor": "most_trades",
            "value": "2",
            "csrf_token": token(client, "/rules/set?factor=most_trades"),
        },
    )
    with make_session(engine) as sess:
        ids = list(sess.scalars(select(m.RuleDeclaration.id)))
    got = client.post(
        "/challenge/start",
        data={"length": "10", "rule": [str(i) for i in ids], "csrf_token": token(client)},
        follow_redirects=False,
    )
    assert got.status_code == 303, got.text


def a_client(engine):
    return sign_up(TestClient(create_app()), engine, "C-7", "exchange")


def only_challenge(engine) -> m.Challenge:
    with make_session(engine) as sess:
        return sess.scalars(select(m.Challenge)).one()


# ---------- gate 1: it is stored when the challenge starts ----------


def test_starting_a_challenge_stores_its_main_exchange_and_sessions(engine, monkeypatch):
    assert hasattr(m.Challenge, "main_exchange") and hasattr(m.Challenge, "main_sessions"), (
        "the challenge row holds no main_exchange and main_sessions"
    )
    client = a_client(engine)
    start_nse_challenge(client, engine, monkeypatch)
    row = only_challenge(engine)
    assert row.start_day == "2026-11-23"
    assert (row.main_exchange, row.main_sessions) == ("NSE", "day")


# ---------- gates 2 and 4: a later upload with another majority moves nothing ----------


def listed_days(page: str) -> list[str]:
    return [d for d in NSE_DAYS + [SHUT_ON_NSE, "2026-12-08"] if formatting.day(d) in words(page)]


def test_a_later_upload_that_changes_the_majority_leaves_the_days_and_counts_alone(
    engine, monkeypatch
):
    client = a_client(engine)
    start_nse_challenge(client, engine, monkeypatch)
    before = words(client.get("/challenge").text)
    assert listed_days(client.get("/challenge").text) == NSE_DAYS and "Day 0 of 10" in before

    add_import(engine, SECOND_FILE)  # MCX is now most of his trades
    page = client.get("/challenge").text
    # His file now runs to Tuesday 24 Nov. Of the challenge's days only Monday 23 Nov is in it, so
    # it is day 1 of 10, however many MCX trades he has. The 23rd has two trades, and the rule is
    # at most 2 in a day: kept on 1 of 1 days. The 24th is not one of its days, so it is not shown.
    assert listed_days(page) == NSE_DAYS, listed_days(page)
    assert formatting.day(SHUT_ON_NSE) not in words(page)
    assert "Day 1 of 10" in words(page) and "Day 2 of 10" not in words(page)
    assert "At most 2 trades in a day: kept on 1 of 1 days." in words(page)
    assert only_challenge(engine).main_exchange == "NSE"
    # The trades behind the count: the two on the 23rd, none of the two on the 24th.
    listing = client.get("/challenge/trades")
    assert main_of(listing.text).count('<article class="trade') == 2
    # Home draws its count from the same days.
    assert "Day 2 of 10" not in words(client.get("/").text)


def test_stopping_after_a_later_upload_counts_the_days_it_started_with(engine, monkeypatch):
    client = a_client(engine)
    start_nse_challenge(client, engine, monkeypatch)
    add_import(engine, SECOND_FILE)
    client.post("/challenge/stop", data={"csrf_token": token(client)})
    row = only_challenge(engine)
    assert row.ended_how == "stopped"
    assert "1 of 10" in row.card_line and "2 of 10" not in row.card_line, row.card_line


# ---------- the negative space: the public card never names the exchange ----------


def test_the_public_card_does_not_name_his_exchange(engine, monkeypatch):
    client = a_client(engine)
    start_nse_challenge(client, engine, monkeypatch)
    client.post("/challenge/stop", data={"csrf_token": token(client)})
    client.post("/challenge/share", data={"csrf_token": token(client)})
    link = only_challenge(engine).share_token
    page = TestClient(create_app()).get(f"/c/{link}")
    assert page.status_code == 200
    for name in ("NSE", "MCX", "BSE", "main_exchange", "main_sessions"):
        assert name not in page.text, name


# ---------- gate 3: a challenge started before this change is filled once, by the migration ----------

MIGRATION = Path("migrations/versions/0024_challenge_exchange.py")


def _filled(table: sa.Table, **given) -> dict:
    """A row for ``table`` with a made-up value in every column that must have one."""
    out = dict(given)
    for column in table.columns:
        if column.name in out or column.nullable or column.primary_key:
            continue
        kind = column.type
        out[column.name] = (
            False
            if isinstance(kind, sa.Boolean)
            else 0
            if isinstance(kind, sa.Integer)
            else datetime(2026, 1, 1, tzinfo=UTC)
            if isinstance(kind, sa.DateTime)
            else "x"
        )
    return out


def _old_challenge_database(tmp_path, histories: dict[str, list[list[tuple[str, str, str]]]]):
    """A database as 0023 left it, one trader and one challenge per history. A history is its
    uploads, oldest first, each a list of (day, India time, exchange); the last one with any
    trade is his current file."""
    engine = make_engine(f"sqlite:///{(tmp_path / 'old.db').as_posix()}")
    run_migrations(engine, "0023")
    meta = sa.MetaData()
    meta.reflect(bind=engine, only=["trader", "raw_file", "import", "trip", "challenge"])
    t = meta.tables
    with engine.begin() as conn:
        for who, uploads in histories.items():
            trader = conn.execute(
                sa.insert(t["trader"]).values(
                    **_filled(t["trader"], login_id=who, display_name=who)
                )
            ).inserted_primary_key[0]
            for n, rows in enumerate(uploads):
                raw = conn.execute(
                    sa.insert(t["raw_file"]).values(
                        **_filled(
                            t["raw_file"],
                            trader_id=trader,
                            sha256=f"{who}{n}".encode().hex().ljust(64, "0"),
                        )
                    )
                ).inserted_primary_key[0]
                imp = conn.execute(
                    sa.insert(t["import"]).values(
                        **_filled(t["import"], trader_id=trader, raw_file_id=raw)
                    )
                ).inserted_primary_key[0]
                for i, (day, hhmm, exchange) in enumerate(rows):
                    conn.execute(
                        sa.insert(t["trip"]).values(
                            **_filled(
                                t["trip"],
                                import_id=imp,
                                trip_id=f"{who}-{n}-{i}",
                                trading_day=day,
                                exchange=exchange,
                                entry_ts=at(day, hhmm).astimezone(UTC).replace(tzinfo=None),
                            )
                        )
                    )
            conn.execute(
                sa.insert(t["challenge"]).values(
                    **_filled(
                        t["challenge"],
                        trader_id=trader,
                        rule_ids=json.dumps([1]),
                        length=10,
                        start_day="2026-11-23",
                    )
                )
            )
    return engine


# What the rule gives for each made-up history, worked by hand from "the exchange most of his trades
# are on; a tie to the name first in the alphabet; no trades, or none on an exchange with a calendar,
# NSE; and the sessions he traded there" over his current file, the newest upload that has trades:
HISTORIES = {
    "nse_heavy": [[("2026-11-18", "10:00", "NSE")] * 2 + [("2026-11-18", "19:00", "MCX")]],
    # NSE 2, MCX 1 -> NSE, whole day
    "mcx_both": [
        [("2026-11-18", "19:00", "MCX")] * 2
        + [("2026-11-18", "10:00", "MCX"), ("2026-11-18", "10:00", "NSE")]
    ],
    # MCX 3, NSE 1 -> MCX; trades at 19:00 (evening) and 10:00 (morning) -> both
    "tie": [[("2026-11-18", "10:00", "NSE"), ("2026-11-18", "19:00", "MCX")]],
    # one each -> MCX, first in the alphabet; its one trade is in the evening
    "later_file": [[("2026-11-17", "10:00", "NSE")] * 3, [("2026-11-18", "10:00", "MCX")] * 2, []],
    # the newest upload with trades is the second: MCX, morning; the empty third is skipped
    "no_trades": [],
    # no file at all -> NSE, whole day
    "no_calendar": [[("2026-11-18", "10:00", "XYZ")] * 2],
    # an exchange with no calendar does not count -> NSE, whole day
}
EXPECTED = {
    "nse_heavy": ("NSE", {"day"}),
    "mcx_both": ("MCX", {"evening", "morning"}),
    "tie": ("MCX", {"evening"}),
    "later_file": ("MCX", {"morning"}),
    "no_trades": ("NSE", {"day"}),
    "no_calendar": ("NSE", {"day"}),
}


def test_the_migration_fills_an_old_challenge_as_the_rule_gives_today(tmp_path):
    assert MIGRATION.exists(), "no migrations/versions/0024_challenge_exchange.py"
    engine = _old_challenge_database(tmp_path, HISTORIES)
    run_migrations(engine, "head")
    with engine.connect() as conn:
        stored = {
            login: (ex, set(sessions.split(",")))
            for login, ex, sessions in conn.execute(
                sa.text(
                    "select trader.login_id, challenge.main_exchange, challenge.main_sessions "
                    "from challenge join trader on trader.id = challenge.trader_id"
                )
            )
        }
        for login, uploads in HISTORIES.items():
            current = next((u for u in reversed(uploads) if u), [])
            live = closures.main_exchange([(x, at(d, hhmm)) for d, hhmm, x in current])
            assert stored[login] == (live[0], set(live[1])) == EXPECTED[login], (
                login,
                stored[login],
                live,
            )
    # And a column that must hold a value now does: nothing is left to fill on a later read.
    nulls = sa.text(
        "select count(*) from challenge where main_exchange is null or main_sessions is null"
    )
    with engine.connect() as conn:
        assert conn.execute(nulls).scalar() == 0
    engine.dispose()


def test_the_migration_does_not_import_the_live_code():
    assert MIGRATION.exists(), "no migrations/versions/0024_challenge_exchange.py"
    text = MIGRATION.read_text(encoding="utf-8")
    assert "services" not in re.sub(r'^"""[\s\S]*?"""', "", text, count=1), (
        "0024 must carry the rule as a frozen snapshot, not import live code"
    )
