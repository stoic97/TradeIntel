"""TICKET-1331: a file sent again, when the record reads another file, becomes the record again.

The record is the most recent import with trades (loader.current_import). Before this, a file
sent a second time was refused as a duplicate and the record stayed on the other file, although
sending it is asking for it. Words: D9 request 18750, signed as rikk in 18751. The files here
are the repo's made-up fixtures.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import func, select

from services.production.api import routes_upload
from services.production.ctr.intake import persist
from services.production.db import models as m
from services.production.db.session import make_session
from services.production.mirror import loader
from tests.helpers import worlds
from tests.helpers.form_token import token_for
from tests.helpers.upload import upload, upload_engine

ZERODHA = Path("data/fixtures/zerodha_tradebook_sample.csv")
FYERS = Path("data/fixtures/fyers_tradebook_sample.csv")
Z_NAME = "tradebook-ZERODHA-FO.csv"
F_NAME = "FYERS_tradebook_sample.csv"
READS_IT_AGAIN = "Your record reads it again."
SENT_BEFORE = "You sent this file before, on "
REFUSED = "You have already uploaded this exact file:"


@pytest.fixture()
def engine():
    return upload_engine()


@pytest.fixture()
def client(engine):
    return worlds.client_of(worlds.TRADER, engine)


def _trader(sess) -> m.Trader:
    return sess.scalars(select(m.Trader).where(m.Trader.login_id == worlds.LOGIN_ID)).one()


def record_reads(engine) -> set[str]:
    with make_session(engine) as sess:
        current = loader.current_import(sess, _trader(sess))
        return {raw.original_name for raw in persist.files_read(sess, current)}


def count(engine, model) -> int:
    with make_session(engine) as sess:
        return sess.scalar(select(func.count()).select_from(model))


def test_a_file_sent_again_becomes_the_record_again(client, engine):
    upload(client, ZERODHA, name=Z_NAME)
    upload(client, FYERS, name=F_NAME)
    assert record_reads(engine) == {F_NAME}
    again = upload(client, ZERODHA, name=Z_NAME)
    assert again.status_code == 303
    assert again.headers["location"].endswith("?again=1")
    assert record_reads(engine) == {Z_NAME}
    page = client.get(again.headers["location"]).text
    assert SENT_BEFORE in page and READS_IT_AGAIN in page
    # and back the other way, so the most recent sending always wins
    upload(client, FYERS, name=F_NAME)
    assert record_reads(engine) == {F_NAME}


def test_the_file_the_record_reads_now_is_refused_as_before(client, engine):
    upload(client, ZERODHA, name=Z_NAME)
    imports = count(engine, m.Import)
    again = upload(client, ZERODHA, name=Z_NAME)
    assert again.status_code == 400
    assert REFUSED in again.text and "Nothing was added." in again.text
    assert READS_IT_AGAIN not in again.text
    assert count(engine, m.Import) == imports


def test_reading_it_again_stores_no_new_file(client, engine):
    upload(client, ZERODHA, name=Z_NAME)
    upload(client, FYERS, name=F_NAME)
    stored = count(engine, m.RawFile)
    upload(client, ZERODHA, name=Z_NAME)
    assert count(engine, m.RawFile) == stored


def test_a_stored_file_that_cannot_be_read_now_leaves_the_record_as_it_was(
    client, engine, monkeypatch
):
    upload(client, ZERODHA, name=Z_NAME)
    upload(client, FYERS, name=F_NAME)

    def cannot(*_args, **_kwargs):
        raise RuntimeError("the stored file cannot be read")

    monkeypatch.setattr(routes_upload, "_read_stored", cannot)
    again = upload(client, ZERODHA, name=Z_NAME)
    assert again.status_code == 400 and REFUSED in again.text
    assert record_reads(engine) == {F_NAME}


def test_several_files_with_a_repeat_among_them_keep_todays_refusal(client, engine):
    upload(client, ZERODHA, name=Z_NAME)
    upload(client, FYERS, name=F_NAME)
    both = client.post(
        "/upload",
        files=[
            ("file", (Z_NAME, ZERODHA.read_bytes(), "text/csv")),
            ("file", ("another.csv", b"Date,Symbol\n", "text/csv")),
        ],
        data={"csrf_token": token_for(client)},
        follow_redirects=False,
    )
    assert both.status_code == 400
    assert "Drop the others again without it." in both.text
    assert record_reads(engine) == {F_NAME}
