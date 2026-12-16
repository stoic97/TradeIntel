"""The Mirror's client is a copy of a record built once per worker [TICKET-1125].

conftest.client used to insert the trader and the 40 trips of the contract fixture for every
test. It now takes a copy of worlds' record, and builds the rows itself wherever a copy would
not be what that builds: another setting, or a database that already holds rows.
"""

from __future__ import annotations

import sqlite3

from services.production.db import models as m
from services.production.db.session import make_session
from tests.helpers import worlds


def _name() -> str:
    mirror_contract = getattr(worlds, "mirror_contract", None)
    assert mirror_contract is not None, "worlds has no Mirror contract record"
    return mirror_contract(0)


def _no_copies(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("took a copy where the real path was due")

    monkeypatch.setattr(worlds, "copy_record", refuse)


def _trips(engine) -> int:
    with engine.connect() as connection:
        return connection.exec_driver_sql("select count(*) from trip").scalar()


def test_the_client_comes_from_a_copy_of_the_record(client, engine):
    assert _name() in worlds._records
    assert _trips(engine) == 40
    assert client.get("/account", follow_redirects=False).status_code == 200


def test_a_test_s_writes_never_reach_the_record(client, engine):
    with make_session(engine) as sess:
        sess.query(m.Trip).delete()
        sess.commit()
    assert _trips(engine) == 0
    connection = sqlite3.connect(worlds.record(_name()).database)
    try:
        assert connection.execute("select count(*) from trip").fetchone()[0] == 40
    finally:
        connection.close()


def test_a_changed_setting_builds_the_history_by_hand(request, engine, monkeypatch):
    monkeypatch.setenv("ADMIN_LOGIN_IDS", "fx")
    _name()
    _no_copies(monkeypatch)
    client = request.getfixturevalue("client")
    assert _trips(engine) == 40
    assert client.get("/account", follow_redirects=False).status_code == 200


def test_a_database_with_rows_already_builds_the_history_by_hand(request, engine, monkeypatch):
    _name()
    _no_copies(monkeypatch)
    with make_session(engine) as sess:
        sess.add(
            m.Trader(
                display_name="Other",
                login_id="other",
                password_hash="x",
                created_at=worlds.datetime.now(worlds.UTC),
                development_data=True,
            )
        )
        sess.commit()
    client = request.getfixturevalue("client")
    with engine.connect() as connection:
        assert connection.exec_driver_sql("select count(*) from trader").scalar() == 2
    assert _trips(engine) == 40
    assert client.get("/account", follow_redirects=False).status_code == 200
