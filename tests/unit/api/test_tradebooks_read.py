"""TICKET-1307: a public count of the tradebooks Scope has read, "{N} tradebooks read so far".

The count is the number of distinct files that an accepted reading on a real account read.
Left out: development-data accounts (the sample's invented trader among them), the admins'
own accounts, rejected files, and the files a broker connection writes for itself on a visit
(named "<broker>-connection.csv"), which are a day fetched, not a tradebook he brought. A
deleted trader's files are gone with him, so they are not counted either.

Shown rounded down to the nearest 10, and not at all below 50. The words are D9-signed on the
ticket: request comment 18620, signed in 18621.

Hand-worked fixture (written from the gate, before the code):
    real trader A: 3 accepted files                      -> 3
    real trader B: 1 accepted file read twice (2 readings, same raw file) -> 1
    real trader B: 1 rejected file                       -> 0
    real trader C: 1 accepted Groww reading of 2 files read together      -> 2
    real trader C: 2 fetched days (dhan-connection.csv, zerodha-connection.csv) -> 0
    development trader D: 4 accepted files               -> 0
    admin E: 2 accepted files                            -> 0
    total: 3 + 1 + 2 = 6
"""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime

import pytest

from services.production.api import public_count
from services.production.db import models as m
from services.production.db.session import make_session
from services.shared.schemas import scope_v1 as s
from tests.helpers.admin_page import add_import, add_trader

# The words, typed from the D9 request on TICKET-1307 (comment 18620, signed as rikk in 18621).
LINE = "{n} tradebooks read so far"

THEN = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)


@pytest.fixture(autouse=True)
def _fresh_count():
    public_count.forget()
    yield
    public_count.forget()


def _file(sess, trader_id: int, name: str, n: int) -> int:
    raw = m.RawFile(
        trader_id=trader_id,
        sha256=f"{trader_id}-{name}-{n}",
        original_name=name,
        size=1,
        stored_path="nowhere",
        uploaded_at=THEN,
    )
    sess.add(raw)
    sess.flush()
    return raw.id


def _world(engine) -> None:
    a = add_trader(engine, "count-a")
    b = add_trader(engine, "count-b")
    c = add_trader(engine, "count-c")
    d = add_trader(engine, "count-d", dev=True)
    e = add_trader(engine, "count-admin")
    with make_session(engine) as sess:
        for n in range(3):
            add_import(sess, a, raw_file_id=_file(sess, a, "tradebook.csv", n))
        once = _file(sess, b, "tradebook.csv", 0)
        add_import(sess, b, raw_file_id=once)
        add_import(sess, b, raw_file_id=once, version="newer-code")
        add_import(
            sess,
            b,
            raw_file_id=_file(sess, b, "notes.txt", 1),
            outcome=s.ImportOutcome.REJECTED,
            rejection="not a tradebook",
        )
        stocks = _file(sess, c, "stocks.xlsx", 0)
        fno = _file(sess, c, "fno.xlsx", 1)
        sess.add(
            m.Import(
                trader_id=c,
                raw_file_id=fno,
                reads_files=json.dumps([stocks, fno]),
                source_account="A",
                trips_reconstructed=0,
                adapter_id="made-up",
                adapter_version="1",
                filemap_version="1",
                code_version="test",
                outcome=s.ImportOutcome.ACCEPTED_WITH_EXCLUSIONS,
                rows_in=10,
                rows_parsed=8,
                rows_excluded=2,
                fees_available=False,
                version_no=1,
                created_at=THEN,
            )
        )
        sess.flush()
        add_import(sess, c, raw_file_id=_file(sess, c, "dhan-connection.csv", 2))
        add_import(sess, c, raw_file_id=_file(sess, c, "zerodha-connection.csv", 3))
        for n in range(4):
            add_import(sess, d, raw_file_id=_file(sess, d, "tradebook.csv", n))
        for n in range(2):
            add_import(sess, e, raw_file_id=_file(sess, e, "tradebook.csv", n))
        sess.commit()


ADMINS = frozenset({"count-admin"})


# ---------- gate 1: one number, from one place ----------


def test_the_count_is_the_hand_worked_six(engine):
    _world(engine)
    with make_session(engine) as sess:
        assert public_count.tradebooks_read(sess, ADMINS) == 6


@pytest.mark.parametrize(
    ("n", "shown"),
    [(0, None), (49, None), (50, 50), (57, 50), (60, 60), (1234, 1230)],
)
def test_shown_rounds_down_to_ten_and_hides_below_fifty(n, shown):
    assert public_count.shown(n) == shown


def test_the_count_is_kept_for_an_hour_and_not_recounted_on_a_refresh(engine, monkeypatch):
    calls = []

    def counted(sess, admins):
        calls.append(1)
        return 70

    monkeypatch.setattr(public_count, "tradebooks_read", counted)
    t = [1000.0]
    monkeypatch.setattr(public_count, "_now", lambda: t[0])
    assert public_count.cached(engine, ADMINS) == 70
    assert public_count.cached(engine, ADMINS) == 70
    assert len(calls) == 1
    t[0] += public_count.KEEP_SECONDS + 1
    public_count.cached(engine, ADMINS)
    assert len(calls) == 2


# ---------- gate 2: where it shows, and its words ----------


def _with_count(monkeypatch, n: int) -> None:
    monkeypatch.setattr(public_count, "tradebooks_read", lambda sess, admins: n)


def _text(html: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)).strip()


def test_the_door_says_the_count_when_there_are_fifty_or_more(client, monkeypatch):
    _with_count(monkeypatch, 173)
    client.cookies.clear()
    page = client.get("/").text
    assert LINE.format(n=170) in _text(page)


def test_step_one_says_the_count_under_the_broker_cards(client, monkeypatch):
    _with_count(monkeypatch, 173)
    page = client.get("/connect").text
    text = _text(page)
    assert LINE.format(n=170) in text
    assert text.index("Other broker") < text.index(LINE.format(n=170))


def test_the_sample_pages_say_the_count_at_their_foot(client, monkeypatch):
    _with_count(monkeypatch, 173)
    client.cookies.clear()
    for path in ("/sample", "/sample/chapter/1"):
        assert LINE.format(n=170) in _text(client.get(path).text), path


def test_below_fifty_no_page_says_a_count(client, monkeypatch):
    _with_count(monkeypatch, 49)
    for path in ("/connect",):
        assert "tradebooks read so far" not in client.get(path).text, path
    client.cookies.clear()
    for path in ("/", "/sample"):
        assert "tradebooks read so far" not in client.get(path).text, path


# ---------- gate 3: nothing of a trader's beside it ----------


def test_the_line_names_no_trader_no_figure_and_no_broker(client, monkeypatch):
    _with_count(monkeypatch, 173)
    client.cookies.clear()
    page = client.get("/").text
    line = re.search(r'<p class="[^"]*public-count[^"]*"[^>]*>(.*?)</p>', page, re.DOTALL)
    assert line, "the count is one paragraph of its own"
    said = _text(line.group(1))
    assert said == LINE.format(n=170)
    for word in ("Dhan", "Zerodha", "Groww", "Upstox", "₹", "%", "profit", "trader"):
        assert word not in said, word
