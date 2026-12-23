"""TICKET-1424: "was" is the reading before this upload, past any reading of the same file again.

Gate 1. After a second upload that changes the costliest hour's subject, the card prints
"was {earlier hour}, {earlier figure}", including when the earlier reading was under the minimum.

Found on production: after the second upload the card printed no "was". A second upload is
often read again before he opens the clock: a brokerage figure on the import check, a confirmed
duplicate, "read again". Each of those writes a new reading of the same file, and the hero took
the reading just before the current one as "earlier". That was the same upload, so it said
nothing. The earlier reading is the last one of another file.

The record is the contract fixture (tests/fixtures/mirror_contract/main.json, made up): 40
same-day WIDGETOIL option trades, 1 to 10 Sep 2026. Counted by hand from the JSON, by the hour
each was opened (IST):

    reading 1, the small file: t03 t08 t09 t35 t36, three days (01, 02 and 09 Sep)
        11:00  t03 -400, t08 -2,000, t09 -2,000 (11:30), t35 +500  ->  4 trades, -3,900
        12:00  t36 -1,000                                          ->  1 trade,  -1,000
        costliest: 11:00, -3,900, across 4 trades: under five, so "(too few trades)"
    reading 2, the full file: all 40
        10:00  21 trades, -13,250 (as test_hero_was_and_the_rest counts them)
        costliest: 10:00, -13,250
    reading 3: reading 2's file read again, all 40: the same upload

So the clock reads "−₹13,250 was 11:00 in WIDGETOIL options, −₹3,900".
"""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime, timedelta, timezone
from html import unescape
from pathlib import Path

import pytest
from sqlalchemy import select

from services.production.db import models as m
from services.production.db.session import make_session
from tests.helpers.form_token import token_for
from tests.helpers.upload import upload, upload_client

IST = timezone(timedelta(hours=5, minutes=30))
SMALL = {"t03", "t08", "t09", "t35", "t36"}


def text(html: str) -> str:
    said = re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", " ", html))).strip()
    return re.sub(r" ([,.:;)])", r"\1", said).replace("( ", "(")


def remembered(client, hero: str) -> list[str]:
    html = client.get(f"/scope/hero/{hero}").text
    at = html.index('data-hero-part="remember"')
    part = html[html.rindex("<", 0, at) :]
    return [
        text(li) for li in re.findall(r"<li class=\"hero-remember__item\">.*?</li>", part, re.S)
    ]


def costliest_hour(client) -> str:
    got = [i for i in remembered(client, "clock") if i.startswith("Your costliest hour")]
    assert len(got) == 1, got
    return got[0]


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


def test_the_hand_count_of_the_small_file_holds():
    trips = json.loads(Path("tests/fixtures/mirror_contract/main.json").read_text("utf-8"))
    small = [t for t in trips if t["trip_id"] in SMALL]
    hour = lambda t: datetime.fromisoformat(t["entry_ts"].replace("Z", "+00:00")).astimezone(IST)  # noqa: E731
    assert sorted({t["trading_day"] for t in small}) == ["2026-09-01", "2026-09-02", "2026-09-09"]
    assert {t["trip_id"] for t in small if hour(t).hour == 11} == {"t03", "t08", "t09", "t35"}
    assert sum(float(t["net"]) for t in small if hour(t).hour == 11) == -3900
    assert [t["trip_id"] for t in small if hour(t).hour == 12] == ["t36"]


def test_was_names_the_earlier_hour_past_a_reading_of_the_same_file(client, engine):
    reading(engine, "a", SMALL)
    reading(engine, "b", None)
    reading(engine, None, None)  # the full file read again: a brokerage figure, a duplicate
    hour = costliest_hour(client)
    assert re.search(r"−₹13,250\s+was 11:00 in WIDGETOIL options, −₹3,900", hour), hour


def test_was_names_the_earlier_hour_with_no_reading_again(client, engine):
    reading(engine, "a", SMALL)
    reading(engine, "b", None)
    hour = costliest_hour(client)
    assert re.search(r"−₹13,250\s+was 11:00 in WIDGETOIL options, −₹3,900", hour), hour


def test_the_earlier_reading_under_the_minimum_said_too_few(client, engine):
    """The earlier figure is the one the small file's own card printed, marked too few there."""
    reading(engine, "a", SMALL)
    hour = costliest_hour(client)
    assert re.search(r"^Your costliest hour −₹3,900\s", hour), hour
    assert "11:00 in WIDGETOIL options, across 4 trades (too few trades)" in hour, hour


def test_one_file_read_again_and_again_says_no_was(client, engine):
    reading(engine, None, None)
    reading(engine, None, None)
    assert all("was" not in i.split() for i in remembered(client, "clock"))


# ---------- the route a trader takes: two uploads, then his brokerage on the import check ----------

HEAD = "Date,Time,Name,Buy/Sell,Order,Exchange,Segment,Quantity/Lot,Trade Price,Trade Value,Status"
CONTRACT = "WIDGETOIL 17 DEC 6950 CALL"


def _trade(day: str, hh: str, buy: int, sell: int) -> list[str]:
    return [
        f"{day},{hh}:00:00,{CONTRACT},BUY,INTRADAY,MCX,Commodity,100,{buy}.00,{buy * 100}.00,Traded",
        f"{day},{hh}:20:00,{CONTRACT},SELL,INTRADAY,MCX,Commodity,100,{sell}.00,{sell * 100}.00,"
        "Traded",
    ]


def _file(rows: list[str]) -> bytes:
    return ("\n".join([HEAD, *rows]) + "\n").encode()


@pytest.fixture()
def uploader(engine):
    return upload_client(engine)


def test_two_uploads_and_a_brokerage_figure_keep_the_was(uploader, engine):
    """Three days losing at 12:00, then a file that adds six days losing more at 19:00; then his
    brokerage on the second upload's import check, which reads that file again. The rupees
    carry worked-out charges, so this walk pins the hours; the figures are pinned above."""
    small = []
    for day in ("2026-11-02", "2026-11-03", "2026-11-04"):
        small += _trade(day, "12", 50, 45) + _trade(day, "10", 50, 51)
    full = list(small)
    for day in ("2026-11-05", "2026-11-06", "2026-11-09", "2026-11-10", "2026-11-11", "2026-11-12"):
        full += _trade(day, "19", 60, 40) + _trade(day, "10", 50, 51)
    assert upload(uploader, content=_file(small), name="small.csv").status_code == 303
    second = upload(uploader, content=_file(full), name="full.csv")
    check = second.headers["location"]
    posted = uploader.post(
        f"{check}/brokerage",
        data={"broker": "dhan", "per_order": "20", "csrf_token": token_for(uploader)},
        follow_redirects=False,
    )
    assert posted.status_code == 303, posted.text
    with make_session(engine) as sess:
        assert len(sess.scalars(select(m.Import)).all()) == 3  # the brokerage read it again
    hour = costliest_hour(uploader)
    assert hour.startswith("Your costliest hour −₹"), hour
    assert re.search(r"was 12:00 in WIDGETOIL options, −₹[\d,]+ 19:00 in WIDGETOIL options", hour)
