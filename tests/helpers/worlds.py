"""Seeded records for tests [TICKET-1121]: built once per worker, copied per test.

A record is a named state of the site -- a trader signed up and consented, say -- built by
the same requests a trader makes, in a database and file store of its own. Each test that
asks for it gets its own copy of the database, the stored files and the session cookie, so
no test sees another's writes, and none pays again for the six requests and three
redirects of signing up.

Why a copy is the real thing, and what keeps it so:

* The session is a signed cookie, not a row (auth.seal_session). Made once, it is valid on
  every copy while the secret key and the trader's password hash are the same, and the
  copy carries the hash.
* TEST_FILE_KEY is made per process, so the stored files are copied within a worker only;
  the records themselves are per process too.
* The WAL is folded into the main file before copying (conftest._settle), or a copy would
  be missing rows.
* Rows carry the time they were built, so a record is rebuilt when the date changes.
* The in-memory limits live on the app, which stays one per test: a copy gets a new app.

Like the migration template of TICKET-886 this is test-only, and test_test_setup.py pins
that a copy matches what the old way builds, table by table.
"""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from functools import partial
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.engine import Engine

from services.production.accounts import auth
from services.production.accounts.consent import CURRENT as CONSENT_TEXT
from services.production.api import app as app_module
from services.production.api import limits
from services.production.api.app import create_app
from services.production.db import models as m
from services.production.db.session import make_engine, make_session, run_migrations
from services.shared.schemas import scope_v1 as s_enums
from tests import conftest
from tests.helpers.admin_page import ADMIN, add_trader
from tests.helpers.form_token import token_for
from tests.helpers.upload import DUPES, sign_up, upload

LOGIN_ID = "rikk"
TRADER = "trader"
SMALL_FILE = "small_file"


def _signed_up(client: TestClient, engine: Engine) -> None:
    """The default trader: signed up, consented, nothing uploaded."""
    sign_up(client, engine, "U-1", LOGIN_ID)


def _small_file(client: TestClient, engine: Engine) -> None:
    """The default trader, with the small clean file uploaded."""
    _signed_up(client, engine)
    upload(client, DUPES / "clean.csv")


RECORDS: dict[str, Callable[[TestClient, Engine], None]] = {
    TRADER: _signed_up,
    SMALL_FILE: _small_file,
}


MIRROR_CONTRACT = "mirror_contract"
CONTRACT_FIXTURE = Path("tests/fixtures/mirror_contract/main.json")
CONTRACT_LOGIN_ID = "fx"
CONTRACT_PASSWORD = "a-long-enough-password"


def insert_contract_history(engine: Engine, refused: int = 0) -> None:
    """The Mirror's trader and history, written straight into the database: one trader who
    has consented, one import, and the 40 trips of the contract fixture (TICKET-1125). refused
    is the import's count of trips set aside. The fixture defines the record, not an upload."""
    with make_session(engine) as sess:
        trader = m.Trader(
            display_name="Fixture",
            login_id=CONTRACT_LOGIN_ID,
            password_hash=auth.hash_password(CONTRACT_PASSWORD),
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
        for t in json.loads(CONTRACT_FIXTURE.read_text()):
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


def log_in_contract_trader(client: TestClient) -> TestClient:
    """Sign the contract record's trader in by the login form, as a trader does."""
    csrf = token_for(client)
    client.post(
        "/login",
        data={"login_id": CONTRACT_LOGIN_ID, "password": CONTRACT_PASSWORD, "csrf_token": csrf},
        follow_redirects=False,
    )
    return client


def _contract(client: TestClient, engine: Engine, refused: int) -> None:
    insert_contract_history(engine, refused)
    log_in_contract_trader(client)


def mirror_contract(refused: int = 0) -> str:
    """The name of the Mirror's contract record whose import set aside `refused` trips, made
    known to RECORDS on first ask. A module that sets TRIPS_REFUSED gets a record of its own."""
    name = MIRROR_CONTRACT if refused == 0 else f"{MIRROR_CONTRACT}_refused_{refused}"
    RECORDS.setdefault(name, partial(_contract, refused=refused))
    return name


@dataclass(frozen=True)
class Record:
    name: str
    day: date
    database: Path
    files: Path
    cookies: tuple[tuple[str, str, str, str], ...]  # (name, value, domain, path)


_records: dict[str, Record] = {}
_root: Path | None = None


def today() -> date:
    return datetime.now(UTC).date()


def _default_environment(patch: pytest.MonkeyPatch, database: Path, files: Path) -> None:
    """What scope_environment sets for a test, with nothing a test file adds on top."""
    patch.setenv("SCOPE_SECRET_KEY", conftest.TEST_SECRET_KEY)
    patch.setenv("SCOPE_FILE_KEY", conftest.TEST_FILE_KEY)
    patch.setenv("SCOPE_DB", f"sqlite:///{database.as_posix()}")
    patch.setenv("SCOPE_FILES", str(files))
    patch.delenv("SCOPE_PRODUCTION", raising=False)
    patch.delenv("ADMIN_LOGIN_IDS", raising=False)
    patch.setattr(auth, "_hasher", conftest.CHEAP_HASHER)
    patch.setattr(app_module, "code_version", conftest._cached_code_version)
    patch.setattr(
        limits.shutil,
        "disk_usage",
        lambda _path: shutil._ntuple_diskusage(total=100, used=50, free=50),
    )


def build_the_old_way(name: str, database: Path, files: Path) -> tuple:
    """Build a record by a trader's requests into database and files; return its cookies."""
    with pytest.MonkeyPatch.context() as patch:
        _default_environment(patch, database, files)
        engine = make_engine(f"sqlite:///{database.as_posix()}")
        run_migrations(engine)
        client = TestClient(create_app())
        RECORDS[name](client, engine)
        cookies = tuple((c.name, c.value, c.domain, c.path) for c in client.cookies.jar)
        client.app.state.engine.dispose()
        engine.dispose()
    conftest._settle(database)
    return cookies


def record(name: str) -> Record:
    """The named record for this worker, built on first use and again on a new day."""
    global _root
    found = _records.get(name)
    if found is not None and found.day == today():
        return found
    if _root is None:
        _root = Path(tempfile.mkdtemp(prefix="scope-worlds-"))
    day = today()
    home = _root / f"{name}-{day.isoformat()}"
    shutil.rmtree(home, ignore_errors=True)
    database, files = home / "scope.db", home / "files"
    files.mkdir(parents=True)
    cookies = build_the_old_way(name, database, files)
    _records[name] = Record(name, day, database, files, cookies)
    return _records[name]


def copy_record(name: str, database: Path, files: Path) -> Record:
    """Put a copy of the named record at database and files, replacing what is there."""
    built = record(name)
    for side in (database, Path(f"{database}-wal"), Path(f"{database}-shm")):
        side.unlink(missing_ok=True)
    database.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(built.database, database)
    shutil.copytree(built.files, files, dirs_exist_ok=True)
    _point_at(database, str(built.files), str(files))
    return built


def _point_at(database: Path, old_root: str, new_root: str) -> None:
    """A stored file's row names its full path (raw_file.path): point the copy's rows at the
    copy's own files, where the old way would have stored them, never at the record's."""
    connection = sqlite3.connect(database)
    try:
        tables = [
            row[0]
            for row in connection.execute(
                "select name from sqlite_master where type = 'table' and name not like 'sqlite_%'"
            )
        ]
        for table in tables:
            for column in connection.execute(f'pragma table_info("{table}")').fetchall():
                if not column[2].upper().startswith(("TEXT", "VARCHAR")):
                    continue
                connection.execute(
                    f'update "{table}" set "{column[1]}" = ? || substr("{column[1]}", ?) '
                    f'where substr("{column[1]}", 1, ?) = ?',
                    (new_root, len(old_root) + 1, len(old_root), old_root),
                )
        connection.commit()
    finally:
        connection.close()


def signed_in(client: TestClient, built: Record) -> TestClient:
    """Give a client the record's session cookie."""
    client.cookies.clear()
    for cookie_name, value, domain, path in built.cookies:
        client.cookies.set(cookie_name, value, domain=domain, path=path)
    return client


def _database_of(engine: Engine) -> Path | None:
    url = os.environ.get("SCOPE_DB", "")
    path = engine.url.database
    if engine.url.get_backend_name() != "sqlite" or not path or path == ":memory:":
        return None
    if url != f"sqlite:///{path}":
        return None  # not the database the app will read
    return Path(path)


def _is_default_environment(allowed: tuple[str, ...] = ()) -> bool:
    """The settings a test starts with. `allowed` names variables a test may set where the record
    is read before the app starts: ADMIN_LOGIN_IDS, which the app reads when it is made."""
    return (
        os.environ.get("SCOPE_SECRET_KEY") == conftest.TEST_SECRET_KEY
        and os.environ.get("SCOPE_FILE_KEY") == conftest.TEST_FILE_KEY
        and "SCOPE_PRODUCTION" not in os.environ
        and ("ADMIN_LOGIN_IDS" in allowed or "ADMIN_LOGIN_IDS" not in os.environ)
        and auth._hasher is conftest.CHEAP_HASHER
    )


def _is_empty(engine: Engine, files: Path) -> bool:
    """Migrated and holding no rows, and no stored files: what a fresh test starts from."""
    if files.exists() and any(files.iterdir()):
        return False
    with engine.connect() as connection:
        tables = [
            row[0]
            for row in connection.exec_driver_sql(
                "select name from sqlite_master where type = 'table' "
                "and name not like 'sqlite_%' and name != 'alembic_version'"
            )
        ]
        if not tables:
            return False
        return all(
            connection.exec_driver_sql(f'select count(*) from "{table}"').scalar() == 0
            for table in tables
        )


def client_from(name: str, engine: Engine) -> TestClient | None:
    """A new app on a copy of the named record, signed in; None where a copy would not be
    what the old way builds (another database, a changed setting, rows already there)."""
    database = _database_of(engine)
    files = Path(os.environ.get("SCOPE_FILES", ""))
    if database is None or not os.environ.get("SCOPE_FILES") or not _is_default_environment():
        return None
    if not _is_empty(engine, files):
        return None
    engine.dispose()
    built = copy_record(name, database, files)
    return signed_in(TestClient(create_app()), built)


# ---------- TICKET-1125: the admin tests' traders, built once per worker ----------

ADMIN_BOSS = "admin_boss"
ADMIN_PHONE = "admin_phone"
ADMIN_VISITOR = "admin_visitor"


def _admin_boss(client: TestClient, engine: Engine) -> None:
    """The admin's own account and nothing else: what admin_client adds to an empty database."""
    add_trader(engine, ADMIN)


def _admin_phone(client: TestClient, engine: Engine) -> None:
    """Two traders, then the admin, in the order test_admin_phone adds them."""
    add_trader(engine, "first", name="First Madeup")
    add_trader(engine, "second", name="Second Madeup")
    add_trader(engine, ADMIN)


def _admin_visitor(client: TestClient, engine: Engine) -> None:
    """The visitor test_admin_health signs up by requests."""
    sign_up(client, engine, "D-1", "visitor")


RECORDS[ADMIN_BOSS] = _admin_boss
RECORDS[ADMIN_PHONE] = _admin_phone
RECORDS[ADMIN_VISITOR] = _admin_visitor


def copy_into(name: str, engine: Engine) -> Record | None:
    """Put a copy of the named record into the database the app already has, for an admin test:
    ADMIN_LOGIN_IDS is set per test and the app reads it when it is made, so it may be set here
    and nothing else may differ. None where a copy would not be what the old way builds (another
    setting, a database with rows in it); the caller then builds the old way."""
    database = _database_of(engine)
    if database is None or not os.environ.get("SCOPE_FILES"):
        return None
    files = Path(os.environ["SCOPE_FILES"])
    if not _is_default_environment(allowed=("ADMIN_LOGIN_IDS",)) or not _is_empty(engine, files):
        return None
    engine.dispose()
    return copy_record(name, database, files)


# ---------- TICKET-1126: the records and clients the files merged after the guard built ----------

DEMO = "demo"
TWO_TRADERS = "two_traders"
PASSWORD = "a-long-enough-password"  # what upload.sign_up gives every trader


def _demo(client: TestClient, engine: Engine, follow: bool) -> None:
    """The default trader with the demo file uploaded; `follow` reads the page it lands on."""
    _signed_up(client, engine)
    client.post(
        "/upload/demo",
        data={"csrf_token": token_for(client)},
        follow_redirects=follow,
    )


def demo(follow: bool = False) -> str:
    """The name of the demo-file record, made known to RECORDS on first ask: posted without
    following its redirect, or (follow=True) with the review page it lands on read once."""
    name = DEMO if not follow else f"{DEMO}_read"
    RECORDS.setdefault(name, partial(_demo, follow=follow))
    return name


def log_in(app, login_id: str) -> TestClient:
    """A new client on the same app, signed in as login_id by the login form."""
    client = TestClient(app)
    csrf = token_for(client)
    client.post(
        "/login",
        data={"login_id": login_id, "password": PASSWORD, "csrf_token": csrf},
        follow_redirects=False,
    )
    return client


def _two_traders(client: TestClient, engine: Engine) -> None:
    """rikk, then "other", both signed up and consented, in that order; the client is rikk's."""
    _signed_up(client, engine)
    sign_up(client, engine, "U-2", "other")
    client.cookies.clear()
    client.cookies.update(log_in(client.app, LOGIN_ID).cookies)


RECORDS[TWO_TRADERS] = _two_traders


def client_of(name: str, engine: Engine) -> TestClient:
    """A copy of the named record where one can be taken (client_from); elsewhere the record
    is built in place by its own requests, as the test did before."""
    copied = client_from(name, engine)
    if copied is not None:
        return copied
    client = TestClient(create_app())
    RECORDS[name](client, engine)
    return client


def quiet(client: TestClient) -> TestClient:
    """The same signed-in client, but a server error comes back as a 500, as a trader gets it."""
    calm = TestClient(client.app, raise_server_exceptions=False)
    calm.cookies.update(client.cookies)
    return calm


def signed_out() -> TestClient:
    """A visitor with no session, on an app of its own."""
    return TestClient(create_app())
