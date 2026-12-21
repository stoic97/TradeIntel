"""TICKET-1307: a public count of the tradebooks read, "{N} tradebooks read so far".

The rule is rikk's of 19 Dec 2026, which replaced the ticket's first one: "let it count every
time we upload, so we will know how many times we are doing it". So every account counts,
the team's development, admin and test accounts included. Left out are only:

- rejected files;
- the files a broker connection writes for itself on a visit ("<broker>-connection.csv");
- the files the code puts in by itself: the sample's invented trader and the demo file;
- a deleted trader's files, which are deleted with him.

The number is shown as it is, from 1; at 0 there is no line. The words are D9-signed on the
ticket: request comment 18620, signed in 18621.

Hand-worked fixture (written from the rule, before the code):
    trader A: 3 accepted files                                          -> 3
    trader B: 1 accepted file read twice (2 readings, one raw file)     -> 1
    trader B: 1 rejected file                                           -> 0
    trader C: 1 accepted Groww reading of 2 files read together         -> 2
    trader C: 2 fetched days (dhan-connection.csv, zerodha-connection.csv) -> 0
    development trader D: 4 accepted files                              -> 4
    admin E: 2 accepted files                                           -> 2
    trader A: 1 demo file (source account DEMO)                         -> 0
    the sample's invented trader: 1 accepted file                       -> 0
    total: 3 + 1 + 2 + 4 + 2 = 12
"""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime

import pytest

from services.production import demo
from services.production.api import public_count, routes_identity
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
    sample = add_trader(engine, public_count.SAMPLE_LOGIN, dev=True)
    with make_session(engine) as sess:
        for n in range(3):
            add_import(sess, a, raw_file_id=_file(sess, a, "tradebook.csv", n))
        add_import(sess, a, raw_file_id=_file(sess, a, "demo.csv", 9), source=demo.ACCOUNT)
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
        add_import(sess, sample, raw_file_id=_file(sess, sample, "sample.csv", 0))
        sess.commit()


# ---------- gate 1: one number, from one place ----------


def test_the_count_is_the_hand_worked_twelve(engine):
    _world(engine)
    with make_session(engine) as sess:
        assert public_count.tradebooks_read(sess) == 12


def test_an_empty_site_counts_nothing(engine):
    with make_session(engine) as sess:
        assert public_count.tradebooks_read(sess) == 0


def test_the_sample_name_is_the_live_sample_login():
    assert public_count.SAMPLE_LOGIN == routes_identity.SAMPLE_LOGIN_ID


@pytest.mark.parametrize(("n", "shown"), [(0, None), (1, 1), (12, 12), (1234, 1234)])
def test_shown_is_the_number_as_it_is_and_nothing_at_zero(n, shown):
    assert public_count.shown(n) == shown


def test_the_count_is_kept_for_an_hour_and_not_recounted_on_a_refresh(engine, monkeypatch):
    calls = []

    def counted(sess):
        calls.append(1)
        return 70

    monkeypatch.setattr(public_count, "tradebooks_read", counted)
    t = [1000.0]
    monkeypatch.setattr(public_count, "_now", lambda: t[0])
    assert public_count.cached(engine) == 70
    assert public_count.cached(engine) == 70
    assert len(calls) == 1
    t[0] += public_count.KEEP_SECONDS + 1
    public_count.cached(engine)
    assert len(calls) == 2


# ---------- gate 2: where it shows, and its words ----------


def _with_count(monkeypatch, n: int) -> None:
    monkeypatch.setattr(public_count, "tradebooks_read", lambda sess: n)


def _text(html: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)).strip()


def test_the_door_says_the_count(client, monkeypatch):
    _with_count(monkeypatch, 173)
    client.cookies.clear()
    assert LINE.format(n=173) in _text(client.get("/").text)


def test_step_one_says_the_count_under_the_broker_cards(client, monkeypatch):
    _with_count(monkeypatch, 173)
    text = _text(client.get("/connect").text)
    assert LINE.format(n=173) in text
    assert text.index("Other broker") < text.index(LINE.format(n=173))


def test_the_sample_pages_say_the_count_at_their_foot(client, monkeypatch):
    _with_count(monkeypatch, 173)
    client.cookies.clear()
    for path in ("/sample", "/sample/chapter/1"):
        assert LINE.format(n=173) in _text(client.get(path).text), path


def test_one_tradebook_is_shown_as_one(client, monkeypatch):
    _with_count(monkeypatch, 1)
    client.cookies.clear()
    assert LINE.format(n=1) in _text(client.get("/").text)


def test_at_zero_no_page_says_a_count(client, monkeypatch):
    _with_count(monkeypatch, 0)
    assert "tradebooks read so far" not in client.get("/connect").text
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
    assert said == LINE.format(n=173)
    for word in ("Dhan", "Zerodha", "Groww", "Upstox", "₹", "%", "profit", "trader"):
        assert word not in said, word
