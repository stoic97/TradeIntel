"""TICKET-1281 gate 4: Console downloads of different years and segments, uploaded one after
another through the page, make one record with no trade twice.

Console gives one segment and at most 365 days per download, so a trader's history is
several files. The folder's signed-in trader uploads them in turn; each is read together
with the record's earlier Zerodha files, and a trade already read is excluded by its
trade id. All rows are made up.
"""

from __future__ import annotations

from sqlalchemy import select

from scripts import make_zerodha_fixture as zfix
from services.production.db import models as m
from services.production.db.session import make_session
from tests.helpers.upload import upload

DOWNLOADS = [
    ("tradebook-EQ-2025.csv", zfix.build_csv(zfix.segment_rows("EQ", "2025"))),
    ("tradebook-FO-2025.csv", zfix.build_csv(zfix.segment_rows("FO", "2025"))),
    ("tradebook-EQ-2026.xlsx", zfix.build_xlsx(zfix.segment_rows("EQ", "2026"))),
    ("tradebook-FO-2026.csv", zfix.build_csv(zfix.segment_rows("FO", "2026"))),
    ("tradebook-COM-2026.xlsx", zfix.build_xlsx(zfix.segment_rows("COM", "2026"))),
]
# Hand-counted from the fixture: 2025 shares 1 trip, 2025 F&O 1, 2026 shares 3 (INFY,
# TATASTEEL, ITC) with 6 ITC open, 2026 F&O 2, commodity 2.
TRIPS = 9


def latest(engine) -> m.Import:
    with make_session(engine) as sess:
        imp = sess.scalars(select(m.Import).order_by(m.Import.id.desc())).first()
        assert imp is not None
        return imp


def trips_of(engine, imp: m.Import) -> list[tuple]:
    with make_session(engine) as sess:
        return [
            (t.symbol, t.entry_ts, t.quantity)
            for t in sess.scalars(select(m.Trip).where(m.Trip.import_id == imp.id))
        ]


def put_all(client) -> None:
    for name, content in DOWNLOADS:
        response = upload(client, content=content, name=name)
        assert response.status_code == 303, (name, response.text[:400])


def test_five_downloads_make_one_record_of_every_trade(client, engine):
    put_all(client)
    imp = latest(engine)
    assert imp.adapter_id == "zerodha_tradebook_v1"
    trips = trips_of(engine, imp)
    assert len(trips) == TRIPS
    assert len(set(trips)) == len(trips), "a trade was counted twice"
    assert {symbol for symbol, _, _ in trips} >= {"RELIANCE", "INFY", "CRUDEOIL", "BANKNIFTY"}


def test_a_download_uploaded_again_adds_no_trade(client, engine):
    put_all(client)
    name, content = DOWNLOADS[2]
    upload(client, content=content, name=name)
    assert len(trips_of(engine, latest(engine))) == TRIPS


def test_an_overlapping_download_counts_its_repeats_once(client, engine):
    put_all(client)
    overlap = zfix.build_csv(zfix.segment_rows("EQ", "2026")[:3] + zfix.segment_rows("FO", "2026"))
    upload(client, content=overlap, name="tradebook-overlap.csv")
    imp = latest(engine)
    assert len(trips_of(engine, imp)) == TRIPS
    assert imp.rows_excluded > 0


# ---------- the upload page and the door say Zerodha, from the reader registry ----------


def test_the_registry_lists_the_brokers_it_reads_by_their_own_names():
    from services.production.api import door
    from services.production.ctr.intake import outcomes

    assert outcomes.readable_brokers()[:3] == ("Dhan", "Groww", "Zerodha")
    assert door.listed(("Dhan",)) == "Dhan"
    assert door.listed(("Dhan", "Groww")) == "Dhan and Groww"
    assert door.listed(("Dhan", "Groww", "Zerodha")) == "Dhan, Groww and Zerodha"


def test_the_upload_page_says_zerodha_works_and_how_to_download_it(client):
    page = client.get("/upload").text
    # Changed by hand for TICKET-1277: the Upstox, Angel One and Fyers readers are read too.
    assert "Works with: Dhan, Groww, Zerodha, Upstox, Angel One and Fyers (more coming)" in page
    assert "To download it from Zerodha" in page
    assert "Open Console, then Reports, then Tradebook." in page
