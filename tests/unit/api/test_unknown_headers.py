"""TICKET-1287 gate 5: an upload no map reads keeps its column names, and nothing else.

Scope stores the normalised header of a file it can't read: no row, no file name (a file name
can carry an account id), no account id. It counts the file and keeps the first and last day
it was seen, and the admin page lists it. Gate 6's draft map is made from that stored header.

Every name, code and figure here is made up.
"""

from __future__ import annotations

from datetime import UTC, datetime

import yaml
from fastapi.testclient import TestClient
from sqlalchemy import inspect, select

from services.production.api import cli
from services.production.db import models as m
from services.production.db.session import make_session
from tests.helpers.admin_page import admin_client, admin_page_app
from tests.helpers.upload import sign_up, upload

ACCOUNT = "ZQ4417"
NAME = f"{ACCOUNT}_tradebook_made_up.csv"
UNKNOWN = (
    f"Client ID,{ACCOUNT}\n"
    "Report,Trades\n"
    "Trade Date,Order Execution Time,Trading Symbol,Buy/Sell,Traded Qty,Trade Price\n"
    "2026-11-02,2026-11-02 09:31:00,WIDGETCO,BUY,7,431.55\n"
    "2026-11-02,2026-11-02 10:02:09,WIDGETCO,SELL,7,436.10\n"
).encode()
STORED = "trade date,order execution time,trading symbol,buy sell,traded qty,trade price"


def kept(engine) -> list[m.UnknownHeader]:
    assert "unknown_header" in inspect(engine).get_table_names(), "no unknown_header table"
    with make_session(engine) as sess:
        return list(sess.scalars(select(m.UnknownHeader).order_by(m.UnknownHeader.id)))


def every_value(engine) -> str:
    with make_session(engine) as sess:
        rows = sess.execute(select(m.UnknownHeader.__table__)).all()
    return " ".join(str(v) for row in rows for v in row)


def site(monkeypatch):
    app = admin_page_app(monkeypatch)
    engine = app.state.engine
    trader = sign_up(TestClient(app), engine, "U-9", "unknownfile")
    return app, engine, trader


def test_an_unknown_upload_stores_its_normalised_header_only(monkeypatch):
    app, engine, trader = site(monkeypatch)
    upload(trader, content=UNKNOWN, name=NAME)
    (row,) = kept(engine)
    assert row.columns == STORED
    assert row.seen_count == 1
    stored = every_value(engine)
    for never in (ACCOUNT, NAME, "WIDGETCO", "431.55", "09:31", "Client ID", "tradebook_made_up"):
        assert never not in stored, never


def test_it_is_counted_with_its_first_and_last_day(monkeypatch):
    app, engine, trader = site(monkeypatch)
    upload(trader, content=UNKNOWN, name=NAME)
    upload(trader, content=UNKNOWN.replace(b"431.55", b"431.60"), name="another.csv")
    (row,) = kept(engine)
    assert row.seen_count == 2
    assert row.first_seen <= row.last_seen <= datetime.now(UTC)


def test_a_file_a_map_reads_stores_nothing(monkeypatch):
    from scripts import make_zerodha_fixture as zfix

    app, engine, trader = site(monkeypatch)
    upload(trader, content=zfix.build_csv(), name="zerodha.csv")
    assert kept(engine) == []


def test_the_admin_page_lists_it(monkeypatch):
    app, engine, trader = site(monkeypatch)
    upload(trader, content=UNKNOWN, name=NAME)
    page = admin_client(app, engine).get("/admin").text
    assert "Files no map reads" in page
    assert STORED.replace(",", ", ") in page
    assert ACCOUNT not in page.split("Files no map reads", 1)[1].split("</ol>", 1)[0]


def test_cli_draft_map_writes_an_unverified_draft_from_the_stored_header(monkeypatch, tmp_path):
    app, engine, trader = site(monkeypatch)
    upload(trader, content=UNKNOWN, name=NAME)
    (row,) = kept(engine)
    out = tmp_path / "draft_filemap.yaml"
    cli.main(["--db", str(engine.url), "draft-map", str(row.id), "--out", str(out)])
    draft = yaml.safe_load(out.read_text(encoding="utf-8"))
    assert draft["verified"] is False
    picked = {p["field"]: p["column"] for p in draft["picks"]}
    assert picked["timestamp"] == "order execution time"
    assert picked["side"] == "buy sell"
    assert picked["quantity"] == "traded qty"
    assert picked["price"] == "trade price"
    assert picked["symbol"] == "trading symbol"
