"""TICKET-1132: a real upload after reading a fact on the demo.

Opening a report page records that he read it (``fact_read``, TICKET-1037), keyed to the upload
he read. When his first real upload arrives, the demo and everything derived from it is removed
(``remove_demo``, TICKET-842). The reading records were left behind, so removing the demo's
import broke its foreign key and the upload answered 500 (found in train-3 UAT, 30 Nov 2026).

Pinned here: the path a visitor takes (demo, open a fact, upload his own file) succeeds; nothing
of the demo is left pointing at an import that is gone, in any table; and his own upload starts
unread.
"""

from __future__ import annotations

import os
import re

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from services.production import demo
from services.production.api.app import create_app
from services.production.db import models as m
from services.production.db.session import make_engine, make_session, run_migrations
from tests.helpers.upload import DUPES, sign_up

CSRF = re.compile(r'name="csrf_token"\s+value="([^"]+)"')
REAL = DUPES / "clean.csv"


@pytest.fixture()
def engine():
    e = make_engine(os.environ["SCOPE_DB"])
    run_migrations(e)
    return e


@pytest.fixture()
def client(engine):
    # Server errors come back as a 500 response, so the test reads the status rather than
    # stopping on the exception.
    return sign_up(
        TestClient(create_app(), raise_server_exceptions=False), engine, "D-9", "visitor"
    )


def token(client) -> str:
    return CSRF.search(client.get("/upload").text).group(1)


def try_the_demo(client):
    return client.post("/upload/demo", data={"csrf_token": token(client)}, follow_redirects=False)


def upload_real(client):
    return client.post(
        "/upload",
        data={"csrf_token": token(client)},
        files={"file": ("tradebook.csv", REAL.read_bytes(), "text/csv")},
        follow_redirects=False,
    )


def imports(engine) -> list[m.Import]:
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader).where(m.Trader.login_id == "visitor")).one()
        return list(sess.scalars(select(m.Import).where(m.Import.trader_id == trader.id)))


def reads(engine) -> list[m.FactRead]:
    with make_session(engine) as sess:
        return list(sess.scalars(select(m.FactRead)))


def read_a_fact_on_the_demo(client, engine) -> int:
    try_the_demo(client)
    (demo_import,) = imports(engine)
    assert demo_import.source_account == demo.ACCOUNT
    assert client.get("/mirror/fact/math").status_code == 200
    assert [r.import_id for r in reads(engine)] == [demo_import.id], "opening the fact is recorded"
    return demo_import.id


def test_a_real_upload_after_reading_a_fact_on_the_demo_succeeds(client, engine):
    read_a_fact_on_the_demo(client, engine)
    r = upload_real(client)
    assert r.status_code == 303, f"the upload answered {r.status_code}"
    (real,) = imports(engine)
    assert real.source_account != demo.ACCOUNT


def test_the_demos_reading_records_go_with_it(client, engine):
    demo_id = read_a_fact_on_the_demo(client, engine)
    upload_real(client)
    assert [r for r in reads(engine) if r.import_id == demo_id] == []


def test_his_own_upload_starts_unread(client, engine):
    read_a_fact_on_the_demo(client, engine)
    upload_real(client)
    page = client.get("/mirror/chapter/2").text
    assert re.search(r"\b0 of \d+ read\b", page), "the real upload's chapter starts unread"


def test_nothing_of_the_demo_points_at_an_import_that_is_gone(client, engine):
    """Every table with an import_id column, so a table added later is held too. The real
    upload may be given the demo's freed id, so the check is that every row points at an
    import that exists, not that no row carries the demo's number."""
    read_a_fact_on_the_demo(client, engine)
    upload_real(client)
    left = []
    with make_session(engine) as sess:
        live = set(sess.scalars(select(m.Import.id)))
        for mapper in m.Base.registry.mappers:
            model = mapper.class_
            column = getattr(model, "import_id", None)
            if column is None or model is m.Import:
                continue
            if sess.scalars(
                select(model.id).where(column.is_not(None), column.not_in(live)).limit(1)
            ).first():
                left.append(model.__tablename__)
    assert left == []
