"""The admin tests take their traders from records built once per worker [TICKET-1125].

admin_client, test_admin_phone's page, test_admin_market's admin and test_admin_health's visitor
used to add or sign up their traders inside every test. Where the database is still empty they now
take a copy of worlds' record; anywhere else, they add the traders as before.
"""

from __future__ import annotations

import sqlite3

import pytest

from tests.helpers import worlds
from tests.helpers.admin_page import ADMIN, add_trader, admin_client, admin_page_app


@pytest.fixture()
def app(monkeypatch):
    return admin_page_app(monkeypatch)


def _rows(database, table: str) -> list[tuple]:
    connection = sqlite3.connect(database)
    try:
        return connection.execute(f"select id, login_id from {table} order by id").fetchall()
    finally:
        connection.close()


def _no_copies(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("took a copy where the old way was due")

    monkeypatch.setattr(worlds, "copy_record", refuse)


def test_the_admin_client_comes_from_a_copy_of_the_record(app, monkeypatch):
    """Signed in is not enough: the old way signs in too. The record was built, a copy of it was
    put where the app reads, and what the app reads is the record's rows."""
    name = getattr(worlds, "ADMIN_BOSS", None)
    assert name is not None, "worlds has no admin records"
    copied = []
    real = worlds.copy_record

    def spy(record_name, database, files):
        copied.append((record_name, database))
        return real(record_name, database, files)

    monkeypatch.setattr(worlds, "copy_record", spy)
    client = admin_client(app, app.state.engine)
    assert client.get("/admin").status_code == 200
    assert [record_name for record_name, _ in copied] == [name]
    built = worlds.record(name)
    assert built.database.exists()
    destination = copied[0][1]
    assert destination != built.database
    assert _rows(destination, "trader") == _rows(built.database, "trader")
    assert _rows(destination, "trader") == [(1, ADMIN)]


def test_the_admin_client_adds_the_account_where_other_traders_are_already_there(app, monkeypatch):
    assert getattr(worlds, "ADMIN_BOSS", None) is not None, "worlds has no admin records"
    add_trader(app.state.engine, "someone")
    _no_copies(monkeypatch)
    client = admin_client(app, app.state.engine)
    assert client.get("/admin").status_code == 200
    with app.state.engine.connect() as connection:
        names = (
            connection.exec_driver_sql("select login_id from trader order by id").scalars().all()
        )
    assert names == ["someone", ADMIN]
