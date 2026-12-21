"""TICKET-1331: a file sent again, when the record reads another file, becomes the record again.

The record is the most recent import with trades (loader.current_import). Before this, a file
sent a second time was refused as a duplicate and the record stayed on the other file, although
sending it is asking for it. He lands on Home, where an upload with nothing to review lands,
and the note under the broker chip names the file his record now reads (rikk's walkthrough
of 19 Dec). Words: D9 request 18755, which replaces 18750, signed as rikk in 18756. The files
here are the repo's made-up fixtures.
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

UPSTOX = Path("data/fixtures/upstox_trades_sample.xlsx")
DHAN = Path("data/fixtures/dhan_tradebook_sample.csv")
FYERS = Path("data/fixtures/fyers_tradebook_sample.csv")
U_NAME = "upstox_trades_sample.xlsx"
D_NAME = "TRADE_HISTORY_sample.csv"
F_NAME = "FYERS_tradebook_sample.csv"
READS_IT_AGAIN = "Your record reads it again."
# the signed words, typed here from the D9 comment, not read from the module
NOTE_FOR_UPSTOX = "You sent upstox_trades_sample.xlsx before, on "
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
    upload(client, UPSTOX, name=U_NAME)
    upload(client, FYERS, name=F_NAME)
    assert record_reads(engine) == {F_NAME}
    again = upload(client, UPSTOX, name=U_NAME)
    assert again.status_code == 303
    assert again.headers["location"].startswith("/?again=")
    assert record_reads(engine) == {U_NAME}
    home = client.get(again.headers["location"]).text
    assert NOTE_FOR_UPSTOX in home and READS_IT_AGAIN in home
    # and back the other way, so the most recent sending always wins
    upload(client, FYERS, name=F_NAME)
    assert record_reads(engine) == {F_NAME}


def test_the_file_the_record_reads_now_is_refused_as_before(client, engine):
    upload(client, UPSTOX, name=U_NAME)
    imports = count(engine, m.Import)
    again = upload(client, UPSTOX, name=U_NAME)
    assert again.status_code == 400
    assert REFUSED in again.text and "Nothing was added." in again.text
    assert READS_IT_AGAIN not in again.text
    assert count(engine, m.Import) == imports


def test_reading_it_again_stores_no_new_file(client, engine):
    upload(client, UPSTOX, name=U_NAME)
    upload(client, FYERS, name=F_NAME)
    stored = count(engine, m.RawFile)
    upload(client, UPSTOX, name=U_NAME)
    assert count(engine, m.RawFile) == stored


def test_a_stored_file_that_cannot_be_read_now_leaves_the_record_as_it_was(
    client, engine, monkeypatch
):
    upload(client, UPSTOX, name=U_NAME)
    upload(client, FYERS, name=F_NAME)

    def cannot(*_args, **_kwargs):
        raise RuntimeError("the stored file cannot be read")

    monkeypatch.setattr(routes_upload, "_read_stored", cannot)
    again = upload(client, UPSTOX, name=U_NAME)
    assert again.status_code == 400 and REFUSED in again.text
    assert record_reads(engine) == {F_NAME}


def test_several_files_with_a_repeat_among_them_keep_todays_refusal(client, engine):
    upload(client, UPSTOX, name=U_NAME)
    upload(client, FYERS, name=F_NAME)
    both = client.post(
        "/upload",
        files=[
            ("file", (U_NAME, UPSTOX.read_bytes(), "text/csv")),
            ("file", ("another.csv", b"Date,Symbol\n", "text/csv")),
        ],
        data={"csrf_token": token_for(client)},
        follow_redirects=False,
    )
    assert both.status_code == 400
    assert "Drop the others again without it." in both.text
    assert record_reads(engine) == {F_NAME}


def test_the_chip_names_the_broker_whose_record_home_shows(client, engine):
    """Before, only Dhan and Groww files had a chip: a Fyers or Upstox record said nothing about
    whose record the page showed."""
    upload(client, UPSTOX, name=U_NAME)
    upload(client, FYERS, name=F_NAME)
    # TICKET-1362: on Home the broker is the top row's line (hs-chipline), not the chip.
    assert 'class="hs-chipline' in client.get("/").text and ">Fyers<" in client.get("/").text
    again = upload(client, UPSTOX, name=U_NAME)
    assert ">Upstox<" in client.get(again.headers["location"]).text


def test_the_note_is_said_only_for_the_reading_sending_again_made(client, engine):
    """Negative space: a hand-typed ?again= on a first reading, or on another reading's id, says
    nothing; Home without it says nothing either."""
    upload(client, UPSTOX, name=U_NAME)
    with make_session(engine) as sess:
        first = loader.current_import(sess, _trader(sess)).id
    for path in (f"/?again={first}", "/?again=99999", "/?again=x", "/"):
        page = client.get(path).text
        assert READS_IT_AGAIN not in page, path


def test_sending_a_file_again_is_not_another_upload_on_the_card(client, engine):
    """Three files sent, whatever is sent again in between: the card says Upload 2 for the
    second file sent, never a count of readings."""
    upload(client, UPSTOX, name=U_NAME)
    upload(client, FYERS, name=F_NAME)
    upload(client, UPSTOX, name=U_NAME)
    upload(client, FYERS, name=F_NAME)
    # TICKET-1362: the "Your report · Upload N" line left Home with the Start here card; the
    # count it printed is read where it is kept.
    with make_session(engine) as sess:
        trader = _trader(sess)
        assert loader.upload_number(sess, trader, loader.current_import(sess, trader)) == 2


def test_a_record_home_cannot_show_still_becomes_the_record_as_its_first_sending_did(
    client, engine
):
    """The made-up Dhan file holds a crude-oil quantity that is not whole lots, so Home says the
    record can't be shown. Sending it again still makes it his record, exactly as sending it the
    first time did: never a quiet "nothing was added"."""
    first = upload(client, DHAN, name=D_NAME)
    assert record_reads(engine) == {D_NAME}
    upload(client, FYERS, name=F_NAME)
    again = upload(client, DHAN, name=D_NAME)
    assert again.status_code == first.status_code
    assert REFUSED not in again.text
    assert record_reads(engine) == {D_NAME}
