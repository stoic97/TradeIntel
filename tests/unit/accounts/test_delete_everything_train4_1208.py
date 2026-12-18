"""TICKET-1208: "Delete everything" for an account holding what train 4 adds.

Synthetic rows only, through the real routes: an upload, a brokerage figure saved and then
cleared (each a new reading of the same file), a day limit, a per-trade number, the Journals
opened, the challenge page opened. Then the trader ticks the box and deletes.

What went wrong on staging: no foreign-key column had an index, so removing each of his trades
made SQLite look through every other account's trade charges for one that still pointed at it.
On a database holding other accounts that took long enough, with the write lock held, for a
second press of the button to fail with "database is locked": a plain Internal Server Error,
while the first press went on to remove the account.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

import pytest
from sqlalchemy import inspect, select, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from services.production.accounts import deletion
from services.production.accounts.file_store import FileStore
from services.production.db import models as m
from services.production.db.session import make_session
from tests.helpers import worlds
from tests.helpers.form_token import token_for
from tests.helpers.upload import upload, upload_client, upload_engine

DHAN_ROWS = [
    "Date,Time,Name,Buy/Sell,Order,Exchange,Segment,Quantity/Lot,Trade Price,Trade Value,Status",
    "2024-10-01,10:00:00,WIDGETOIL 17 OCT 6950 CALL,BUY,INTRADAY,MCX,Commodity,100,52.00,5200.00,Traded",
    "2024-10-01,10:30:00,WIDGETOIL 17 OCT 6950 CALL,SELL,INTRADAY,MCX,Commodity,100,57.00,5700.00,Traded",
    "2024-10-02,11:00:00,WIDGETOIL 17 OCT 6950 CALL,BUY,INTRADAY,MCX,Commodity,100,50.00,5000.00,Traded",
    "2024-10-02,11:20:00,WIDGETOIL 17 OCT 6950 CALL,SELL,INTRADAY,MCX,Commodity,100,48.00,4800.00,Traded",
    "",
]
DHAN_FILE = "\n".join(DHAN_ROWS)

KEPT = {"deletion_record", "deletion_consent_kept"}
"""The two kept rows the pages promise (TICKET-1209): that he asked and it was done, and that
he consented (its version and when, tied to the deletion record by its id)."""


@pytest.fixture()
def engine():
    return upload_engine()


@pytest.fixture()
def client(engine):
    return upload_client(engine)


@pytest.fixture()
def two_traders(engine):
    """rikk's client, with a second trader, "other", signed up and consented beside him."""
    return worlds.client_of(worlds.TWO_TRADERS, engine)


@pytest.fixture()
def store():
    return FileStore(Path(os.environ["SCOPE_FILES"]), os.environ["SCOPE_FILE_KEY"])


def _csrf(client, path: str) -> str:
    return token_for(client)


def _trader_id(engine, login_id: str) -> int:
    with make_session(engine) as sess:
        return sess.scalars(select(m.Trader.id).where(m.Trader.login_id == login_id)).one()


def _newest_import(engine, trader_id: int) -> int:
    with make_session(engine) as sess:
        return max(sess.scalars(select(m.Import.id).where(m.Import.trader_id == trader_id)))


def train_four_account(client, engine, login_id: str) -> int:
    """His account as the UAT tester's was: five readings of one file, brokerage
    declarations, a day limit, a per-trade number, Journals and the challenge opened."""
    trader_id = _trader_id(engine, login_id)
    response = upload(client, content=DHAN_FILE.encode(), name="tradebook.csv")
    assert response.status_code in (302, 303), response.text[:300]
    for figure in ("15", "", "15", ""):
        imp = _newest_import(engine, trader_id)
        r = client.post(
            f"/imports/{imp}/brokerage",
            data={
                "csrf_token": _csrf(client, f"/imports/{imp}/charges"),
                "broker": "dhan",
                "per_order": figure,
            },
            follow_redirects=False,
        )
        assert r.status_code == 303, r.text[:300]
    r = client.post(
        "/budget/day-limit",
        data={"csrf_token": _csrf(client, "/budget"), "value": "5000"},
        follow_redirects=False,
    )
    assert r.status_code == 303, r.text[:300]
    r = client.post(
        "/budget",
        data={
            "csrf_token": _csrf(client, "/budget"),
            "value": "5000",
            "unit": "INR",
            "effective_from": "2024-05-07",
        },
        follow_redirects=False,
    )
    assert r.status_code == 303, r.text[:300]
    for journal_id in dict.fromkeys(
        re.findall(r'href="/journals/(\d+)"', client.get("/journals").text)
    ):
        client.get(f"/journals/{journal_id}")
    client.get("/challenge")
    client.get(f"/imports/{_newest_import(engine, trader_id)}")
    with make_session(engine) as sess:
        mine = m.Import.trader_id == trader_id
        assert len(list(sess.scalars(select(m.Import.id).where(mine)))) == 5
        assert list(
            sess.scalars(
                select(m.BrokerageDeclaration.id).where(
                    m.BrokerageDeclaration.trader_id == trader_id
                )
            )
        )
        assert list(
            sess.scalars(
                select(m.DayLimitDeclaration.id).where(m.DayLimitDeclaration.trader_id == trader_id)
            )
        )
    return trader_id


def delete_everything(client):
    return client.post(
        "/account/delete",
        data={"csrf_token": _csrf(client, "/account/delete"), "understood": "yes"},
        follow_redirects=False,
    )


def _his_rows(engine, trader_id: int) -> dict[str, int]:
    """Every row in the migrated database that is his, table by table.

    Read from the schema, not from deletion.py: a table that holds a trader id, or points at
    a row that does, however many steps away, is counted. A table added later is counted the
    day it is added.
    """
    insp = inspect(engine)
    tables = [t for t in insp.get_table_names() if t != "alembic_version"]
    fks = {t: insp.get_foreign_keys(t) for t in tables}
    ids: dict[str, set[int]] = {}
    with engine.connect() as conn:
        ids["trader"] = set(
            conn.execute(text("select id from trader where id = :t"), {"t": trader_id}).scalars()
        )
        for t in tables:  # trader_id with no foreign key (the deletion record's) counts too
            cols = {c["name"] for c in insp.get_columns(t)}
            if t != "trader" and "trader_id" in cols:
                ids.setdefault(t, set()).update(
                    conn.execute(
                        text(f'select id from "{t}" where trader_id = :t'), {"t": trader_id}
                    ).scalars()
                )
        changed = True
        while changed:
            changed = False
            for t in tables:
                for fk in fks[t]:
                    parents = ids.get(fk["referred_table"])
                    if not parents:
                        continue
                    col = fk["constrained_columns"][0]
                    found = set(
                        conn.execute(
                            text(
                                f'select id from "{t}" where "{col}" in ({",".join(map(str, parents))})'
                            )
                        ).scalars()
                    )
                    if not found <= ids.get(t, set()):
                        ids.setdefault(t, set()).update(found)
                        changed = True
    return {t: len(v) for t, v in ids.items() if v}


# ---- gate 1: it succeeds and lands on the deleted page


def test_a_train_four_account_is_deleted_and_lands_on_the_deleted_page(client, engine):
    train_four_account(client, engine, "rikk")
    response = delete_everything(client)
    assert response.status_code == 200, response.text[:500]
    assert '<h1 class="title">Deleted</h1>' in response.text


# ---- gate 2: nothing of his is left but the two kept rows the pages promise


def test_nothing_of_his_is_left_in_any_table_but_the_two_kept_records(two_traders, engine, store):
    client = two_traders
    trader_id = train_four_account(client, engine, "rikk")
    other = worlds.log_in(client.app, "other")
    other_id = train_four_account(other, engine, "other")
    before = _his_rows(engine, trader_id)
    assert {
        "import",
        "trip",
        "trip_charge",
        "brokerage_declaration",
        "day_limit_declaration",
        "risk_budget_declaration",
    } <= set(before)

    assert delete_everything(client).status_code == 200

    assert set(_his_rows(engine, trader_id)) == KEPT
    assert _his_rows(engine, trader_id)["deletion_record"] == 1
    with engine.connect() as conn:
        assert list(conn.execute(text("PRAGMA foreign_key_check"))) == []
    with make_session(engine) as sess:
        assert deletion.nothing_remains(sess, store, trader_id) == []
    assert _his_rows(engine, other_id)["trip_charge"] > 0  # the other account is untouched


def test_every_foreign_key_column_is_indexed(engine):
    """Removing a row makes the database look for rows still pointing at it. Without an index
    on the pointing column that is a pass over the whole table for every row removed: every
    other account's trade charges, once per trade of his. That is what made "Delete
    everything" slow enough on staging to fail. A new table with a foreign key fails here."""
    insp = inspect(engine)
    missing = []
    for table in insp.get_table_names():
        leading = {ix["column_names"][0] for ix in insp.get_indexes(table)} | {
            u["column_names"][0] for u in insp.get_unique_constraints(table)
        }
        for fk in insp.get_foreign_keys(table):
            if fk["constrained_columns"][0] not in leading:
                missing.append(f"{table}.{fk['constrained_columns'][0]}")
    assert missing == []


def test_every_table_that_can_hold_his_rows_is_named_by_deletion(engine):
    """Read from the migrated schema: a table pointing at the trader, or at any table that
    does, however many steps away. deletion.py must name each, or it is a place nobody
    checks. The two kept tables are not reached from the trader: the deletion record has no
    foreign key, and the kept consent row points only at the deletion record."""
    insp = inspect(engine)
    tables = [t for t in insp.get_table_names() if t != "alembic_version"]
    reached, changed = {"trader"}, True
    while changed:
        changed = False
        for t in tables:
            if t not in reached and any(
                fk["referred_table"] in reached for fk in insp.get_foreign_keys(t)
            ):
                reached.add(t)
                changed = True
    by_table = {
        mapper.class_.__tablename__: mapper.class_.__name__ for mapper in m.Base.registry.mappers
    }
    source = Path("services/production/accounts/deletion.py").read_text()
    unnamed = sorted(t for t in reached if t not in by_table or f"m.{by_table[t]}" not in source)
    assert unnamed == []


# ---- gate 3: all or nothing, and he is told which


def _all_rows(engine) -> dict[str, int]:
    insp = inspect(engine)
    with engine.connect() as conn:
        return {
            t: conn.execute(text(f'select count(*) from "{t}"')).scalar()
            for t in insp.get_table_names()
        }


def _his_files(engine, trader_id: int) -> list[str]:
    with make_session(engine) as sess:
        return list(sess.scalars(select(m.RawFile.sha256).where(m.RawFile.trader_id == trader_id)))


def _assert_nothing_deleted_and_he_is_told(response, engine, store, rows, digests):
    assert response.status_code == 503, response.text[:300]
    body = " ".join(response.text.split())
    assert "Nothing was deleted." in body
    assert _all_rows(engine) == rows
    assert digests and all(store.exists(d) for d in digests)


def test_a_step_that_fails_deletes_nothing_and_he_is_told(client, engine, store, monkeypatch):
    trader_id = train_four_account(client, engine, "rikk")
    rows, digests = _all_rows(engine), _his_files(engine, trader_id)
    real = deletion._delete_where

    def locked_at_the_trips(sess, model, where, removed):
        if model is m.Trip:
            raise OperationalError("DELETE FROM trip", {}, Exception("database is locked"))
        return real(sess, model, where, removed)

    monkeypatch.setattr(deletion, "_delete_where", locked_at_the_trips)
    response = delete_everything(client)
    _assert_nothing_deleted_and_he_is_told(response, engine, store, rows, digests)
    assert client.get("/account").status_code == 200  # still signed in, still his account


def test_a_commit_that_fails_leaves_his_file_on_disk(client, engine, store, monkeypatch):
    """The stored file goes only once the rows have gone. Before this it went first, so a
    commit that failed left his rows pointing at a file that was no longer there."""
    trader_id = train_four_account(client, engine, "rikk")
    rows, digests = _all_rows(engine), _his_files(engine, trader_id)

    def locked(self):
        raise OperationalError("COMMIT", {}, Exception("database is locked"))

    monkeypatch.setattr(Session, "commit", locked)
    response = delete_everything(client)
    monkeypatch.undo()
    _assert_nothing_deleted_and_he_is_told(response, engine, store, rows, digests)
