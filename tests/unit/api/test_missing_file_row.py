"""TICKET-1266: a reading's list of files read never yields an empty entry.

``import.reads_files`` is a list of ``raw_file`` ids with no foreign key. No path in the app
leaves an id there without its row, so each test damages the list by hand. Skipping the file
would read the record without its trades, so whatever needs the list stops instead.
"""

from __future__ import annotations

import pytest
from sqlalchemy import func, select

from services.production.accounts import deletion
from services.production.accounts.file_store import FileStore
from services.production.api import broker_fetch
from services.production.ctr.intake import persist
from services.production.db import models as m
from services.production.db.session import make_session
from tests.helpers.upload import DUPES, the_import, upload

GONE = 999999


def _damage(engine, entry: str = str(GONE)) -> int:
    """Put an id with no row at the head of the newest reading's list; returns that import."""
    import_id = the_import(engine)
    with make_session(engine) as sess:
        own = sess.get(m.Import, import_id).raw_file_id
    with engine.begin() as conn:  # imports are insert-only to the ORM
        conn.exec_driver_sql(
            "update import set reads_files = ? where id = ?", (f"[{entry}, {own}]", import_id)
        )
    return import_id


def _stopped_by(call) -> tuple[str, str]:
    """The name and message of what ``call`` raised, or what it gave back."""
    try:
        got = call()
    except Exception as why:  # noqa: BLE001 - the test asserts which
        return type(why).__name__, str(why)
    return "nothing", repr(getattr(got, "status_code", got))


def _rows(engine) -> tuple[int, int]:
    with make_session(engine) as sess:
        return (
            sess.scalar(select(func.count()).select_from(m.Import)),
            sess.scalar(select(func.count()).select_from(m.RawFile)),
        )


@pytest.mark.parametrize("entry", [str(GONE), "null"])
def test_files_read_stops_naming_the_import_and_the_missing_row(client, engine, entry):
    upload(client, DUPES / "clean.csv")
    import_id = _damage(engine, entry)
    with make_session(engine) as sess:
        imp = sess.get(m.Import, import_id)
        stopped, said = _stopped_by(lambda: persist.files_read(sess, imp))
    assert stopped == "FileRowMissing", said
    named = "None" if entry == "null" else entry
    assert f"import {import_id} " in said and f"file row {named}," in said


def test_the_review_page_never_lists_an_empty_file(client, engine):
    upload(client, DUPES / "clean.csv")
    import_id = _damage(engine)
    stopped, said = _stopped_by(lambda: client.get(f"/imports/{import_id}"))
    assert stopped == "FileRowMissing", said


@pytest.mark.parametrize(
    "path, name",
    [("clean.csv", "tradebook.csv"), ("duplicated_block.csv", "later.csv")],
    ids=["the same file again", "a new file"],
)
def test_an_upload_stops_and_writes_nothing(client, engine, path, name):
    upload(client, DUPES / "clean.csv")
    _damage(engine)
    before = _rows(engine)
    stopped, said = _stopped_by(lambda: upload(client, DUPES / path, name=name))
    assert stopped == "FileRowMissing", said
    assert _rows(engine) == before


def test_the_connection_fetch_still_stops_with_its_own_reason(client, engine):
    upload(client, DUPES / "clean.csv")
    import_id = _damage(engine)
    with make_session(engine) as sess:
        imp = sess.get(m.Import, import_id)
        trader = sess.get(m.Trader, imp.trader_id)
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(persist, "current_reading", lambda *_: imp)
            stopped, said = _stopped_by(lambda: broker_fetch._earlier_texts(None, sess, trader))
    assert (stopped, said) == ("_RecordNotCarried", "an earlier file's row is missing")


def test_account_deletion_removes_a_record_with_a_missing_row(client, engine):
    upload(client, DUPES / "clean.csv")
    import_id = _damage(engine)
    settings = client.app.state.settings
    store = FileStore(root=settings.file_store, key=settings.file_key)
    with make_session(engine) as sess:
        trader_id = sess.get(m.Import, import_id).trader_id
        deletion.delete_trader(sess, store, trader=sess.get(m.Trader, trader_id))
        sess.commit()
        assert deletion.nothing_remains(sess, store, trader_id) == []
