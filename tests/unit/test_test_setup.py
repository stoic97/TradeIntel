"""The test setup's shortcuts must not change what is being tested [TICKET-886].

Each shortcut has a way of going quietly wrong: a copied database that is missing tables, or
production's password settings weakening with nobody noticing, because tests no longer use them.
"""

from __future__ import annotations

import asyncio
import re
import sqlite3
import threading
from datetime import timedelta
from pathlib import Path

import pytest
from argon2 import PasswordHasher
from fastapi.testclient import TestClient
from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.routing import Route
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

from services.production.accounts import auth
from services.production.accounts.file_store import FileStore
from services.production.api.app import create_app
from services.production.db.session import make_engine, run_migrations
from tests import conftest
from tests.helpers import worlds
from tests.helpers.consent import consent_app_env, consent_signed_in
from tests.helpers.form_token import token_for
from tests.helpers.upload import DUPES, sign_up, upload, upload_client, upload_engine


def schema_of(path: Path) -> list[tuple]:
    connection = sqlite3.connect(path)
    try:
        return sorted(
            connection.execute("select type, name, sql from sqlite_master").fetchall(), key=str
        )
    finally:
        connection.close()


def test_production_keeps_argon2_at_its_full_strength():
    defaults = PasswordHasher()
    real = conftest.REAL_HASHER
    assert (real.time_cost, real.memory_cost, real.parallelism) == (
        defaults.time_cost,
        defaults.memory_cost,
        defaults.parallelism,
    )
    assert real.verify(real.hash("a-long-enough-password"), "a-long-enough-password")


def test_only_the_test_process_uses_cheap_hashing():
    assert auth._hasher is not conftest.REAL_HASHER
    assert auth._hasher.time_cost < conftest.REAL_HASHER.time_cost


def test_a_copied_database_is_exactly_what_the_real_migrations_build(tmp_path):
    copied, migrated = tmp_path / "copied.db", tmp_path / "migrated.db"
    engine = make_engine(f"sqlite:///{copied.as_posix()}")
    run_migrations(engine)
    engine.dispose()
    conftest.real_upgrade_for_test(migrated)
    assert schema_of(copied) == schema_of(migrated)
    assert len(schema_of(copied)) > 20


def test_a_copied_database_takes_writes_and_keeps_foreign_keys_on(tmp_path):
    path = tmp_path / "copied.db"
    engine = make_engine(f"sqlite:///{path.as_posix()}")
    run_migrations(engine)
    with engine.connect() as connection:
        assert connection.exec_driver_sql("PRAGMA foreign_keys").scalar() == 1
        assert connection.exec_driver_sql("PRAGMA journal_mode").scalar() == "wal"
        assert connection.exec_driver_sql("select count(*) from trader").scalar() == 0
        assert connection.exec_driver_sql("select count(*) from alembic_version").scalar() == 1


def test_running_migrations_again_changes_nothing(tmp_path):
    path = tmp_path / "again.db"
    engine = make_engine(f"sqlite:///{path.as_posix()}")
    run_migrations(engine)
    before = schema_of(path)
    run_migrations(engine)
    engine.dispose()
    assert schema_of(path) == before


def test_each_test_starts_with_its_own_database(tmp_path, monkeypatch):
    one, two = tmp_path / "one.db", tmp_path / "two.db"
    first = make_engine(f"sqlite:///{one.as_posix()}")
    run_migrations(first)
    with first.begin() as connection:
        connection.exec_driver_sql("create table only_in_one (x integer)")
    second = make_engine(f"sqlite:///{two.as_posix()}")
    run_migrations(second)
    with second.connect() as connection:
        found = connection.exec_driver_sql(
            "select count(*) from sqlite_master where name = 'only_in_one'"
        ).scalar()
    assert found == 0


# Seeded records [TICKET-1121]: a copy of a record must be what a trader's requests build.

CLOCK_COLUMNS = ("at",)  # and every column ending in _at: the time a row was written


def rows_of(path: Path, files: Path | None = None) -> dict[str, list[tuple]]:
    """Every table's rows, clock columns aside, and the salted password hash aside. A stored
    file's path is read relative to files: each database names its own store."""
    connection = sqlite3.connect(path)
    try:
        tables = [
            row[0]
            for row in connection.execute(
                "select name from sqlite_master where type = 'table' and name not like 'sqlite_%'"
            )
        ]
        found = {}
        for table in sorted(tables):
            columns = [
                row[1]
                for row in connection.execute(f'pragma table_info("{table}")')
                if row[1] not in CLOCK_COLUMNS
                and not row[1].endswith("_at")
                and row[1] != "password_hash"
            ]
            listed = ", ".join(f'"{c}"' for c in columns)
            rows = connection.execute(f'select {listed} from "{table}"').fetchall()
            if files is not None:
                rows = [
                    tuple(
                        v.replace(str(files), "<files>") if isinstance(v, str) else v for v in row
                    )
                    for row in rows
                ]
            found[table] = sorted(rows, key=repr)
        return found
    finally:
        connection.close()


def stored_files(root: Path) -> dict[str, bytes]:
    """Stored files by name, opened: Fernet's ciphertext differs every time it is written."""
    store = FileStore(root, conftest.TEST_FILE_KEY)
    return {path.name: store.get(path.name.removesuffix(".enc")) for path in root.glob("*.enc")}


def build_by_requests(name: str, database: Path, files: Path, monkeypatch) -> None:
    """The old way, as the fixtures did it before TICKET-1121: sign up by requests here."""
    monkeypatch.setenv("SCOPE_DB", f"sqlite:///{database.as_posix()}")
    monkeypatch.setenv("SCOPE_FILES", str(files))
    engine = make_engine(f"sqlite:///{database.as_posix()}")
    run_migrations(engine)
    client = TestClient(create_app())
    sign_up(client, engine, "U-1", "rikk")
    if name == worlds.SMALL_FILE:
        assert upload(client, DUPES / "clean.csv").status_code == 303
    client.app.state.engine.dispose()
    engine.dispose()
    conftest._settle(database)


@pytest.mark.parametrize("name", [worlds.TRADER, worlds.SMALL_FILE])
def test_a_copied_record_is_what_a_traders_requests_build(name, tmp_path, monkeypatch):
    old, copied = tmp_path / "old", tmp_path / "copied"
    build_by_requests(name, old / "scope.db", old / "files", monkeypatch)
    worlds.copy_record(name, copied / "scope.db", copied / "files")
    old_rows = rows_of(old / "scope.db", old / "files")
    copied_rows = rows_of(copied / "scope.db", copied / "files")
    assert sorted(old_rows) == sorted(copied_rows)
    for table in old_rows:
        assert copied_rows[table] == old_rows[table], table
    assert copied_rows["trader"] and copied_rows["consent_event"]
    assert bool(copied_rows["import"]) == (name == worlds.SMALL_FILE)
    assert stored_files(copied / "files") == stored_files(old / "files")
    connection = sqlite3.connect(copied / "scope.db")
    try:
        paths = [row[0] for row in connection.execute("select stored_path from raw_file")]
    finally:
        connection.close()
    assert all(path.startswith(str(copied / "files")) for path in paths)
    assert bool(stored_files(copied / "files")) == (name == worlds.SMALL_FILE)


def test_a_copied_record_keeps_the_trader_s_password(tmp_path):
    worlds.copy_record(worlds.TRADER, tmp_path / "scope.db", tmp_path / "files")
    connection = sqlite3.connect(tmp_path / "scope.db")
    try:
        stored = connection.execute("select password_hash from trader").fetchone()[0]
    finally:
        connection.close()
    assert auth.verify_password(stored, "a-long-enough-password")


@pytest.mark.parametrize("name", [worlds.TRADER, worlds.SMALL_FILE])
def test_a_copy_s_cookie_is_signed_in(name):
    engine = upload_engine()
    client = worlds.client_from(name, engine)
    assert client is not None
    page = client.get("/account", follow_redirects=False)
    assert page.status_code == 200
    assert "rikk" in page.text
    client.cookies.clear()
    assert client.get("/account", follow_redirects=False).status_code == 303


def test_a_write_to_one_copy_is_seen_by_no_other(tmp_path):
    built = worlds.record(worlds.TRADER)
    before = built.database.read_bytes()
    one, two = tmp_path / "one", tmp_path / "two"
    worlds.copy_record(worlds.TRADER, one / "scope.db", one / "files")
    worlds.copy_record(worlds.TRADER, two / "scope.db", two / "files")
    connection = sqlite3.connect(one / "scope.db")
    try:
        connection.execute("update trader set display_name = 'only in one'")
        connection.commit()
    finally:
        connection.close()
    (one / "files" / "only-in-one.enc").write_bytes(b"x")
    assert rows_of(two / "scope.db")["trader"] != rows_of(one / "scope.db")["trader"]
    assert not (two / "files" / "only-in-one.enc").exists()
    assert not (built.files / "only-in-one.enc").exists()
    assert built.database.read_bytes() == before


def test_the_default_client_is_the_record_signed_up_consented_and_empty():
    engine = upload_engine()
    client = upload_client(engine)
    with engine.connect() as connection:
        assert connection.exec_driver_sql("select login_id from trader").scalars().all() == ["rikk"]
        assert connection.exec_driver_sql("select count(*) from consent_event").scalar() >= 1
        assert connection.exec_driver_sql('select count(*) from "import"').scalar() == 0
    assert client.get("/upload", follow_redirects=False).status_code == 200
    assert worlds.record(worlds.TRADER).database.exists()


def test_a_database_with_rows_already_takes_the_real_path():
    engine = upload_engine()
    sign_up(TestClient(create_app()), engine, "U-2", "someone-else")
    client = upload_client(engine)
    with engine.connect() as connection:
        names = connection.exec_driver_sql("select login_id from trader").scalars().all()
    assert sorted(names) == ["rikk", "someone-else"]
    assert client.get("/account", follow_redirects=False).status_code == 200


def test_a_changed_setting_takes_the_real_path(monkeypatch):
    monkeypatch.setenv("ADMIN_LOGIN_IDS", "rikk")
    assert worlds.client_from(worlds.TRADER, upload_engine()) is None


def test_a_record_is_built_again_on_a_new_day(monkeypatch):
    first = worlds.record(worlds.TRADER)
    monkeypatch.setattr(worlds, "today", lambda: first.day + timedelta(days=1))
    later = worlds.record(worlds.TRADER)
    assert later.day == first.day + timedelta(days=1)
    assert later.database != first.database
    monkeypatch.undo()
    assert worlds.record(worlds.TRADER).day == first.day


# ---------- TICKET-1123: no disk sync in tests, temp folders on memory, removed as tests pass ----------


def test_a_test_database_does_not_wait_for_the_disk(tmp_path):
    """Speed only: a test's database is thrown away when the test ends, so a commit need not
    wait for the disk. Set by the test setup, never by the app."""
    engine = make_engine(f"sqlite:///{(tmp_path / 'sync.db').as_posix()}")
    with engine.connect() as connection:
        assert connection.exec_driver_sql("PRAGMA synchronous").scalar() == 0
    engine.dispose()


def test_production_keeps_its_disk_sync(tmp_path):
    """The same engine built in a process that never imports the test setup keeps SQLite's
    default, so production's commits still reach the disk."""
    import subprocess
    import sys

    code = (
        "from services.production.db.session import make_engine;"
        f"e = make_engine('sqlite:///{(tmp_path / 'prod.db').as_posix()}');"
        "c = e.connect(); print(c.exec_driver_sql('PRAGMA synchronous').scalar())"
    )
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert int(out.stdout.strip()) != 0
    assert "synchronous" not in Path("services/production/db/session.py").read_text(
        encoding="utf-8"
    )


def test_a_passed_tests_temp_folder_is_removed_and_a_failed_ones_is_kept():
    import tomllib

    options = tomllib.loads(Path("pyproject.toml").read_text(encoding="utf-8"))["tool"]["pytest"][
        "ini_options"
    ]
    assert options.get("tmp_path_retention_policy") == "failed"


def test_ci_puts_the_tests_temp_folder_in_memory():
    workflow = Path(".github/workflows/ci.yml").read_text(encoding="utf-8")
    step = workflow[workflow.index("- name: Tests") : workflow.index("research-fits:")]
    assert "TMPDIR: /dev/shm" in step


# ---------- TICKET-1125: the Mirror's contract record, built once per worker ----------


def build_the_contract_history_by_hand(database: Path, files: Path, refused: int, monkeypatch):
    """The old way, as tests/unit/mirror/conftest.py built it before TICKET-1125: the rows
    typed in here, one trader and one import and the 40 trips of the contract fixture, then the
    login by requests. Kept as its own text, not read from worlds, so that a copy is compared
    with something the copy's code did not write."""
    import json
    from datetime import UTC, datetime
    from decimal import Decimal

    from services.production.accounts.consent import CURRENT as CONSENT_TEXT
    from services.production.db import models as m
    from services.production.db.session import make_session
    from services.shared.schemas import scope_v1 as s_enums

    monkeypatch.setenv("SCOPE_DB", f"sqlite:///{database.as_posix()}")
    monkeypatch.setenv("SCOPE_FILES", str(files))
    engine = make_engine(f"sqlite:///{database.as_posix()}")
    run_migrations(engine)
    with make_session(engine) as sess:
        trader = m.Trader(
            display_name="Fixture",
            login_id="fx",
            password_hash=auth.hash_password("a-long-enough-password"),
            created_at=datetime.now(UTC),
            development_data=True,
        )
        sess.add(trader)
        sess.flush()
        raw = m.RawFile(
            trader_id=trader.id,
            sha256="f" * 64,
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
            outcome=s_enums.ImportOutcome.ACCEPTED_PARTIAL_FIELDS,
            rows_in=40,
            rows_parsed=40,
            rows_excluded=0,
            fees_available=False,
            version_no=1,
            trips_reconstructed=40,
            trips_refused=refused,
            density_default_unit="day",
            created_at=datetime.now(UTC),
        )
        sess.add(imp)
        sess.flush()
        for t in json.loads(Path("tests/fixtures/mirror_contract/main.json").read_text()):
            sess.add(
                m.Trip(
                    import_id=imp.id,
                    trip_id=t["trip_id"],
                    trading_day=t["trading_day"],
                    exchange=t["exchange"],
                    symbol=t["symbol"],
                    segment="OPT",
                    direction="LONG",
                    entry_ts=datetime.fromisoformat(t["entry_ts"]),
                    exit_ts=datetime.fromisoformat(t["exit_ts"]),
                    quantity=t["quantity"],
                    entry_price=Decimal(100),
                    exit_price=Decimal(100),
                    gross=Decimal(t["gross"]),
                    fees=Decimal(t["fees"]),
                    net=Decimal(t["net"]),
                    fees_available=False,
                    risk_unit_source=s_enums.RiskUnitSourceV1(t["risk_unit_source"]),
                )
            )
        sess.add(
            m.ConsentEvent(
                trader_id=trader.id,
                purpose=s_enums.ConsentPurpose.DIAGNOSIS,
                scope="v1",
                terms_version=CONSENT_TEXT.version,
                granted=True,
                at=datetime.now(UTC),
                method="web",
                wording_shown="x" * 100,
            )
        )
        sess.commit()
    client = TestClient(create_app())
    csrf = token_for(client)
    client.post(
        "/login",
        data={"login_id": "fx", "password": "a-long-enough-password", "csrf_token": csrf},
        follow_redirects=False,
    )
    client.app.state.engine.dispose()
    engine.dispose()
    conftest._settle(database)


@pytest.mark.parametrize("refused", [0, 3])
def test_a_copied_mirror_record_is_what_the_old_way_builds(refused, tmp_path, monkeypatch):
    mirror_contract = getattr(worlds, "mirror_contract", None)
    assert mirror_contract is not None, "worlds has no Mirror contract record"
    old, copied = tmp_path / "old", tmp_path / "copied"
    build_the_contract_history_by_hand(old / "scope.db", old / "files", refused, monkeypatch)
    name = mirror_contract(refused)
    worlds.copy_record(name, copied / "scope.db", copied / "files")
    old_rows = rows_of(old / "scope.db", old / "files")
    copied_rows = rows_of(copied / "scope.db", copied / "files")
    assert sorted(old_rows) == sorted(copied_rows)
    for table in old_rows:
        assert copied_rows[table] == old_rows[table], table
    assert len(copied_rows["trip"]) == 40
    assert [row for row in copied_rows["import"]] == [row for row in old_rows["import"]]
    connection = sqlite3.connect(copied / "scope.db")
    try:
        assert connection.execute("select trips_refused from import").fetchall() == [(refused,)]
        stored = connection.execute("select password_hash from trader").fetchone()[0]
        paths = [row[0] for row in connection.execute("select stored_path from raw_file")]
    finally:
        connection.close()
    assert auth.verify_password(stored, "a-long-enough-password")
    assert stored_files(copied / "files") == stored_files(old / "files") == {}
    assert paths == ["/tmp/f"]  # the old way names a path outside any store; a copy keeps it


def test_a_refused_count_gets_a_record_of_its_own():
    mirror_contract = getattr(worlds, "mirror_contract", None)
    assert mirror_contract is not None, "worlds has no Mirror contract record"
    assert mirror_contract(0) != mirror_contract(3)
    assert mirror_contract(3) == mirror_contract(3)
    assert worlds.record(mirror_contract(0)).database != worlds.record(mirror_contract(3)).database


# ---------- TICKET-1125: the admin tests' traders, built once per worker ----------


def build_the_admin_way_by_hand(name: str, database: Path, files: Path, monkeypatch) -> None:
    """The old way, as the admin tests did it before TICKET-1125: ADMIN_LOGIN_IDS set, the app
    made, then the traders added or signed up inside the test."""
    from tests.helpers.admin_page import ADMIN, add_trader

    monkeypatch.setenv("SCOPE_DB", f"sqlite:///{database.as_posix()}")
    monkeypatch.setenv("SCOPE_FILES", str(files))
    monkeypatch.setenv("ADMIN_LOGIN_IDS", ADMIN)
    app = create_app()
    engine = app.state.engine
    if name == "admin_boss":
        add_trader(engine, ADMIN)
    elif name == "admin_phone":
        add_trader(engine, "first", name="First Madeup")
        add_trader(engine, "second", name="Second Madeup")
        add_trader(engine, ADMIN)
    else:
        sign_up(TestClient(app), engine, "D-1", "visitor")
    engine.dispose()
    conftest._settle(database)
    monkeypatch.delenv("ADMIN_LOGIN_IDS")


ADMIN_RECORDS = ["admin_boss", "admin_phone", "admin_visitor"]


@pytest.mark.parametrize("name", ADMIN_RECORDS)
def test_a_copied_admin_record_is_what_the_old_way_builds(name, tmp_path, monkeypatch):
    assert getattr(worlds, "copy_into", None) is not None, "worlds has no admin records"
    old, copied = tmp_path / "old", tmp_path / "copied"
    build_the_admin_way_by_hand(name, old / "scope.db", old / "files", monkeypatch)
    worlds.copy_record(name, copied / "scope.db", copied / "files")
    old_rows = rows_of(old / "scope.db", old / "files")
    copied_rows = rows_of(copied / "scope.db", copied / "files")
    assert sorted(old_rows) == sorted(copied_rows)
    for table in old_rows:
        assert copied_rows[table] == old_rows[table], table
    assert (
        len(copied_rows["trader"]) == {"admin_boss": 1, "admin_phone": 3, "admin_visitor": 1}[name]
    )
    assert bool(copied_rows["consent_event"]) == (name == "admin_visitor")
    assert stored_files(copied / "files") == stored_files(old / "files")
    connection = sqlite3.connect(copied / "scope.db")
    try:
        hashes = [row[0] for row in connection.execute("select password_hash from trader")]
    finally:
        connection.close()
    if name == "admin_visitor":
        assert auth.verify_password(hashes[0], "a-long-enough-password")
    else:
        assert hashes == ["not-a-real-hash"] * len(hashes)


def _admin_app(monkeypatch, tmp_path, admins: str):
    from tests.helpers.admin_page import admin_page_app

    monkeypatch.setenv("SCOPE_DB", f"sqlite:///{(tmp_path / 'scope.db').as_posix()}")
    monkeypatch.setenv("SCOPE_FILES", str(tmp_path / "files"))
    app = admin_page_app(monkeypatch)
    monkeypatch.setenv("ADMIN_LOGIN_IDS", admins)
    return app


def test_the_admin_list_is_set_per_test_and_not_kept_in_the_record(tmp_path, monkeypatch):
    """A copy made while ADMIN_LOGIN_IDS names the admin is read by an app made with another
    list: the account is there, and is no admin."""
    from tests.helpers.admin_page import ADMIN, signed_in

    copy_into = getattr(worlds, "copy_into", None)
    assert copy_into is not None, "worlds has no admin records"
    app = _admin_app(monkeypatch, tmp_path, ADMIN)
    assert copy_into(worlds.ADMIN_BOSS, app.state.engine) is not None
    assert signed_in(app, 1).get("/admin").status_code == 200
    monkeypatch.setenv("ADMIN_LOGIN_IDS", "someone-else")
    from services.production.api.app import create_app as make_app

    other = make_app()
    assert signed_in(other, 1).get("/admin").status_code == 404


def test_a_database_with_rows_already_takes_the_old_way_for_admin(tmp_path, monkeypatch):
    from tests.helpers.admin_page import ADMIN, add_trader

    copy_into = getattr(worlds, "copy_into", None)
    assert copy_into is not None, "worlds has no admin records"
    app = _admin_app(monkeypatch, tmp_path, ADMIN)
    add_trader(app.state.engine, "someone")
    assert copy_into(worlds.ADMIN_BOSS, app.state.engine) is None


def test_a_changed_setting_takes_the_old_way_for_admin(tmp_path, monkeypatch):
    from tests.helpers.admin_page import ADMIN

    copy_into = getattr(worlds, "copy_into", None)
    assert copy_into is not None, "worlds has no admin records"
    app = _admin_app(monkeypatch, tmp_path, ADMIN)
    monkeypatch.setenv("SCOPE_PRODUCTION", "1")
    assert copy_into(worlds.ADMIN_BOSS, app.state.engine) is None


def test_the_admin_list_alone_does_not_move_a_client_from_the_real_path(monkeypatch):
    """1121's client_from still treats ADMIN_LOGIN_IDS as a changed setting."""
    monkeypatch.setenv("ADMIN_LOGIN_IDS", "rikk")
    assert worlds.client_from(worlds.TRADER, upload_engine()) is None


# ---------- TICKET-1124: the form token computed, through whatever wraps the app ----------

RENDERED = re.compile(r'name="csrf_token"\s+value="([^"]+)"')


def test_the_computed_token_reaches_the_app_through_middleware_wrapped_round_it():
    """test_rate_limits.py puts uvicorn's proxy handling in front of the app, as the box does:
    the client's app is then the middleware, and the settings are on the app inside it."""
    app = create_app()
    wrapped = TestClient(ProxyHeadersMiddleware(app, trusted_hosts="127.0.0.1"))
    assert RENDERED.search(wrapped.get("/signup").text).group(1) == token_for(wrapped)
    sign_up(wrapped, app.state.engine, "U-1", "rikk")
    assert RENDERED.search(wrapped.get("/account").text).group(1) == token_for(wrapped)


def test_a_client_with_no_app_holding_settings_is_refused_by_name():
    async def bare(scope, receive, send):  # an ASGI callable: no .state, wraps nothing
        raise AssertionError("never called")

    with pytest.raises(TypeError, match="no app with .state"):
        token_for(TestClient(bare))


# ---------- TICKET-1124: one event loop per worker, and the sign-up helpers post and stop ----------
#
# Here, not in test_faster_requests.py: these build a bare app or call the sign-up helpers
# themselves, and this is the file that builds both ways (test_tests_use_shared_records.py).


async def _where(_request):
    return JSONResponse({"loop": id(asyncio.get_running_loop()), "thread": threading.get_ident()})


def _probe() -> Starlette:
    return Starlette(routes=[Route("/where", _where)])


def _requests_sent(client: TestClient) -> list[tuple[str, str]]:
    sent: list[tuple[str, str]] = []
    client.event_hooks["request"].append(lambda r: sent.append((r.method, r.url.path)))
    return sent


def test_every_client_without_a_with_block_runs_on_one_event_loop():
    first, second = TestClient(_probe()), TestClient(_probe())
    seen = {
        (r["loop"], r["thread"])
        for r in (c.get("/where").json() for c in (first, second, first, second))
    }
    assert len(seen) == 1, f"{len(seen)} event loops for four requests: one per request again"


def test_starlette_still_has_the_hook_the_shared_loop_relies_on():
    """If this fails after a Starlette upgrade, TestClient no longer reads a class-level portal:
    tests/conftest.py's one_event_loop sets a value nothing uses, and every request opens a
    thread and a loop of its own again. Find the new hook before upgrading."""
    assert "portal" in vars(TestClient), "TestClient has no class attribute `portal` any more"
    with TestClient(_probe())._portal_factory() as portal:
        assert portal is TestClient.portal, "TestClient._portal_factory ignores the shared portal"


def test_sign_up_posts_three_forms_and_fetches_no_page():
    engine = upload_engine()
    client = TestClient(create_app())
    sent = _requests_sent(client)
    sign_up(client, engine, "U-1", "rikk")
    assert sent == [("POST", "/signup"), ("POST", "/login"), ("POST", "/consent")]
    assert client.get("/upload", follow_redirects=False).status_code == 200, "not signed in"


def test_the_consent_helper_posts_two_forms_and_fetches_no_page(tmp_path, monkeypatch):
    sent: list[tuple[str, str]] = []
    real_init = TestClient.__init__

    def counted(self, *args, **kwargs):
        real_init(self, *args, **kwargs)
        self.event_hooks["request"].append(lambda r: sent.append((r.method, r.url.path)))

    monkeypatch.setattr(TestClient, "__init__", counted)
    client, _engine = consent_signed_in(consent_app_env(tmp_path, monkeypatch))
    assert sent == [("POST", "/signup"), ("POST", "/login")]
    assert client.get("/consent", follow_redirects=False).status_code == 200, "not signed in"
