"""TICKET-1425: Your process and "since your last upload" read the earlier reading as the heroes do.

After a second upload is read again (a brokerage figure on the import check, a confirmed
duplicate, "read again"), the import just before the current one is that same upload. 1424 gave
the heroes and Home ``persist.reading_before_upload``, which passes over every reading of the
same file. Your process took the import just before ("was" compared the upload with itself), and
"since your last upload" stopped at the same file and dropped the period. Both now read the one
helper.

Gate 1, by made-up records: the contract fixture (tests/fixtures/mirror_contract/main.json, made
up), 40 same-day WIDGETOIL option trades. Counted by hand from the JSON, "Your worst trades":
n = max(3, ceil(losses / 10)) worst losses, summed.

    reading 1, the small file: t03 -400, t08 -2,000, t09 -2,000, t35 +500, t36 -1,000
        4 losses -> n = max(3, ceil(0.4)) = 3: t08 + t09 + t36 = 2,000 + 2,000 + 1,000 = 5,000
    reading 2, the full file: all 40, 32 of them losses, the worst six each -2,000
        32 losses -> n = max(3, ceil(3.2)) = 4: 4 x 2,000 = 8,000
    reading 3: reading 2's file read again: the same upload, also 8,000

So the line reads "₹8,000, was ₹5,000.", never "₹8,000, was ₹8,000.".

Gate 2, by the upload route: a small file of three days, then a full file of those three and six
more, then his brokerage on the second upload's import check, which reads that file again. The
days the full upload brought are the six; each has two trades, so the period holds 12 trades.
"""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from html import unescape
from math import ceil
from pathlib import Path

import pytest
from sqlalchemy import select

from services.production.api import report_filter as RF
from services.production.api import routes_mirror
from services.production.ctr.intake import persist
from services.production.db import models as m
from services.production.db.session import make_session
from tests.helpers.form_token import token_for
from tests.helpers.upload import upload, upload_client

SMALL = {"t03", "t08", "t09", "t35", "t36"}
NEW_DAYS = ("2026-11-05", "2026-11-06", "2026-11-09", "2026-11-10", "2026-11-11", "2026-11-12")


def text(html: str) -> str:
    said = re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", " ", html))).strip()
    return re.sub(r" ([,.:;)])", r"\1", said)


def worst_line(client) -> str:
    said = text(client.get("/process").text)
    at = said.index("Your ", said.index("worst"))
    return said[said.rindex("Your", 0, at + 1) : said.index(".", said.index("made", at)) + 40]


def _cols(row) -> dict:
    return {c.name: getattr(row, c.name) for c in row.__table__.columns if c.name != "id"}


def reading(engine, mark: str | None, kept: set[str] | None) -> int:
    """A new reading of the made-up record, keeping only `kept` (None: every trade). `mark` names
    a new file; None reads the latest reading's own file again."""
    with make_session(engine) as sess:
        first = sess.scalars(select(m.Import).order_by(m.Import.id)).first()
        latest = sess.scalars(select(m.Import).order_by(m.Import.id.desc())).first()
        if mark is None:
            raw_id = latest.raw_file_id
        else:
            raw = sess.get(m.RawFile, first.raw_file_id)
            new_raw = m.RawFile(**{**_cols(raw), "sha256": mark * 64})
            sess.add(new_raw)
            sess.flush()
            raw_id = new_raw.id
        again = m.Import(**{**_cols(first), "raw_file_id": raw_id, "created_at": datetime.now(UTC)})
        sess.add(again)
        sess.flush()
        for t in sess.scalars(select(m.Trip).where(m.Trip.import_id == first.id)).all():
            if kept is None or t.trip_id in kept:
                sess.add(m.Trip(**{**_cols(t), "import_id": again.id}))
        sess.commit()
        return again.id


def test_the_hand_count_of_the_worst_trades_holds():
    trips = json.loads(Path("tests/fixtures/mirror_contract/main.json").read_text("utf-8"))
    losses = sorted(float(t["net"]) for t in trips if float(t["net"]) < 0)
    small = sorted(float(t["net"]) for t in trips if t["trip_id"] in SMALL and float(t["net"]) < 0)
    assert (len(small), max(3, ceil(len(small) / 10)), -sum(small[:3])) == (4, 3, 5000)
    assert (len(losses), max(3, ceil(len(losses) / 10)), -sum(losses[:4])) == (32, 4, 8000)


# ---------- 1. Your process: "was" is the upload before, past the full file read again ----------


def test_process_was_compares_the_full_upload_with_the_small_one(client, engine):
    reading(engine, "a", SMALL)
    reading(engine, "b", None)
    reading(engine, None, None)  # the full file read again: a brokerage figure, a duplicate
    line = worst_line(client)
    assert "₹8,000, was ₹5,000." in line, line
    assert "was ₹8,000" not in line, line


def test_process_was_with_no_reading_again(client, engine):
    reading(engine, "a", SMALL)
    reading(engine, "b", None)
    assert "₹8,000, was ₹5,000." in worst_line(client)


# ---------- 2. "since your last upload": the days the full upload brought ----------

HEAD = "Date,Time,Name,Buy/Sell,Order,Exchange,Segment,Quantity/Lot,Trade Price,Trade Value,Status"
CONTRACT = "WIDGETOIL 17 DEC 6950 CALL"


def _trade(day: str, hh: str, buy: int, sell: int) -> list[str]:
    return [
        f"{day},{hh}:00:00,{CONTRACT},BUY,INTRADAY,MCX,Commodity,100,{buy}.00,{buy * 100}.00,Traded",
        f"{day},{hh}:20:00,{CONTRACT},SELL,INTRADAY,MCX,Commodity,100,{sell}.00,{sell * 100}.00,"
        "Traded",
    ]


def _file(days) -> bytes:
    """Each small-file day loses 500 at 12:00, each later day 2,000 at 19:00; each wins 100 at
    10:00 (100 units a trade, before charges)."""
    rows = []
    for day in days:
        loss = _trade(day, "12", 50, 45) if day in SMALL_DAYS else _trade(day, "19", 60, 40)
        rows += loss + _trade(day, "10", 50, 51)
    return ("\n".join([HEAD, *rows]) + "\n").encode()


SMALL_DAYS = ("2026-11-02", "2026-11-03", "2026-11-04")


@pytest.fixture()
def uploader(engine):
    return upload_client(engine)


def brokerage(client, engine) -> None:
    """His brokerage on the latest upload's import check: that file read again."""
    with make_session(engine) as sess:
        latest = sess.scalars(select(m.Import.id).order_by(m.Import.id.desc())).first()
    posted = client.post(
        f"/imports/{latest}/brokerage",
        data={"broker": "dhan", "per_order": "20", "csrf_token": token_for(client)},
        follow_redirects=False,
    )
    assert posted.status_code == 303, posted.text


def new_days(engine) -> set[str] | None:
    with make_session(engine) as sess:
        latest = sess.scalars(select(m.Import).order_by(m.Import.id.desc())).first()
        return routes_mirror._new_days(sess, latest)


def test_since_your_last_upload_names_the_days_the_full_upload_brought(uploader, engine):
    assert upload(uploader, content=_file(SMALL_DAYS), name="small.csv").status_code == 303
    second = upload(uploader, content=_file(SMALL_DAYS + NEW_DAYS), name="full.csv")
    assert second.status_code == 303
    brokerage(uploader, engine)
    with make_session(engine) as sess:
        assert len(sess.scalars(select(m.Import)).all()) == 3  # the brokerage read it again
    assert new_days(engine) == set(NEW_DAYS)
    assert RF.SINCE_WORDS in text(uploader.get("/mirror").text)
    uploader.cookies.set(RF.COOKIE, RF.ReportFilter(RF.SINCE).encode())
    said = text(uploader.get("/mirror").text)
    assert "Showing your trades since your last upload." in said
    assert "Your last upload added no new days" not in said
    assert "12 trades" in said  # six new days, two trades each


def test_process_was_after_two_uploads_and_a_brokerage_figure(uploader, engine):
    """The same walk on Your process: each trade carries worked-out charges, so this pins that
    the worst line's "was" is the small upload's, not the full one's own figure again."""
    assert upload(uploader, content=_file(SMALL_DAYS), name="small.csv").status_code == 303
    second = upload(uploader, content=_file(SMALL_DAYS + NEW_DAYS), name="full.csv")
    assert second.status_code == 303
    brokerage(uploader, engine)
    found = re.search(r"₹([\d,]+), was ₹([\d,]+)\.", worst_line(uploader))
    assert found, worst_line(uploader)
    today, was = (int(g.replace(",", "")) for g in found.groups())
    # worst three, n = max(3, ceil(losses / 10)): the small file's 3 losses of 500 = 1,500; the
    # full file's 9 losses -> n = 3, its 2,000 losses: 6,000. Each before charges, which add a
    # little to a loss, never 500 a trade, so "was" sits in 1,500..1,999 and today at 6,000 up.
    assert 1500 <= was < 2000 and today >= 6000, (today, was)


# ---------- 3. one helper for the heroes, Home, Your process and the new-days period ----------


def test_process_and_new_days_read_the_one_helper(uploader, engine, monkeypatch):
    asked = []
    real = persist.reading_before_upload

    def spy(sess, imp):
        asked.append(imp.id)
        return real(sess, imp)

    monkeypatch.setattr(persist, "reading_before_upload", spy)
    assert upload(uploader, content=_file(SMALL_DAYS), name="small.csv").status_code == 303
    assert upload(uploader, content=_file(SMALL_DAYS + NEW_DAYS), name="full.csv").status_code
    asked.clear()
    uploader.get("/process")
    assert asked, "Your process did not read persist.reading_before_upload"
    asked.clear()
    assert new_days(engine) == set(NEW_DAYS)
    assert asked, "_new_days did not read persist.reading_before_upload"


# ---------- 4. one file read again, no upload before it: no "was", no new-days period ----------


def test_one_file_read_again_shows_no_was_on_process(client, engine):
    reading(engine, None, None)
    reading(engine, None, None)
    assert ", was " not in text(client.get("/process").text)


def test_one_file_read_again_has_no_new_days_period(uploader, engine):
    assert upload(uploader, content=_file(SMALL_DAYS), name="small.csv").status_code == 303
    brokerage(uploader, engine)
    with make_session(engine) as sess:
        assert len(sess.scalars(select(m.Import)).all()) == 2
    assert new_days(engine) is None
    assert RF.SINCE_WORDS not in text(uploader.get("/mirror").text)
    uploader.cookies.set(RF.COOKIE, RF.ReportFilter(RF.SINCE).encode())
    said = text(uploader.get("/mirror").text)
    assert "There is no upload before this one, so this shows everything." in said
    assert "Your last upload added no new days" not in said
