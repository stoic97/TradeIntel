"""TICKET-1504: one count of the trades with no calculated charge, the same on every page.

Home's See before charges said "N trades are before 01 Oct 2024" and the charges page said
"M trades have no calculated charge" on the same record, M three short of N. The first counted
the import's stored rows, a position's legs one by one; the second counted trades, a position's
legs together, as every money figure reads a trade. One function now counts them, by trade.

The rate table prices each side of a trade on its own date, so a trade opened before the table
starts has no calculated charge even when it closed after it: the words say "opened before".

Every record here is made up. The counts were worked by hand before the run:

    s1  27 Sep 2024  one trade, one leg                 opened before 01 Oct 2024   no charge
    sp  26 Sep 2024  one trade, a spread of two legs    opened before 01 Oct 2024   no charge
    ov  30 Sep 2024 -> 01 Oct 2024, one leg             opened before, closed after no charge
    p1  03 Oct 2024  one trade, one leg                                              priced
    p2  04 Oct 2024  one trade, one leg                                              priced

    Trades with no calculated charge: s1, sp, ov = 3.
    Stored rows with no calculated charge: s1, sp's two legs, ov = 4 (the old, wrong count).

Record B is ov and p1 alone: 1 trade with no calculated charge, the one opened before the table
and closed after it.
"""

from __future__ import annotations

import re
import types

from sqlalchemy import select

from services.production.api import charges_words
from services.production.charges import record
from services.production.charges import waterfall as W
from services.production.ctr.intake import pipeline as pl
from services.production.db import models as m
from services.production.db.session import make_session
from tests.helpers.charges_dhan import DHAN, store

CONTRACT = "WIDGETOIL 17 OCT {k} CALL"


def _row(day, time, strike, side, price, order="INTRADAY"):
    value = f"{float(price) * 100:.2f}"
    return (
        f"{day},{time},{CONTRACT.format(k=strike)},{side},{order},MCX,Commodity,100,"
        f"{price},{value},Traded"
    )


S1 = [
    _row("2024-09-27", "10:00:00", 6950, "BUY", "52.00"),
    _row("2024-09-27", "10:30:00", 6950, "SELL", "57.00"),
]
SPREAD = [
    _row("2024-09-26", "09:30:00", 7100, "BUY", "10.00"),
    _row("2024-09-26", "09:30:05", 7000, "SELL", "30.00"),
    _row("2024-09-26", "15:00:00", 7100, "SELL", "4.00"),
    _row("2024-09-26", "15:00:05", 7000, "BUY", "11.00"),
]
OVERNIGHT = [
    _row("2024-09-30", "14:00:00", 6800, "BUY", "40.00", "MARGIN"),
    _row("2024-10-01", "11:00:00", 6800, "SELL", "45.00", "MARGIN"),
]
P1 = [
    _row("2024-10-03", "10:00:00", 6950, "BUY", "52.00"),
    _row("2024-10-03", "10:30:00", 6950, "SELL", "57.00"),
]
P2 = [
    _row("2024-10-04", "10:00:00", 6950, "BUY", "52.00"),
    _row("2024-10-04", "10:30:00", 6950, "SELL", "50.00"),
]

RECORD_A = "\n".join([DHAN, *S1, *SPREAD, *OVERNIGHT, *P1, *P2]) + "\n"
RECORD_B = "\n".join([DHAN, *OVERNIGHT, *P1]) + "\n"

# The proposed words, for rikk's D9 on this ticket: "opened before" in place of "is before".
OPENED_ONE = (
    "1 trade was opened before 01 Oct 2024, so its charges aren't included: "
    "the rates start that day."
)
OPENED_THREE = (
    "3 trades were opened before 01 Oct 2024, so their charges aren't included: "
    "the rates start that day."
)

COUNTS = (
    re.compile(r"(\d+) trades? (?:is|are|was|were) (?:opened )?before 01 Oct 2024"),
    re.compile(r"(\d+) trades? ha(?:s|ve) no calculated charge"),
    re.compile(r"none on (\d+) trades?"),
)


def _text(html: str) -> str:
    return " ".join(re.sub(r"<[^>]+>", " ", html).replace("&#39;", "'").split())


def _pages(client, imp_id: int) -> dict[str, str]:
    paths = ("/", "/mirror", "/mirror/fact/charges", f"/imports/{imp_id}/charges")
    out = {}
    for path in paths:
        got = client.get(path)
        assert got.status_code == 200, path
        out[path] = _text(got.text)
    return out


def _counts(text: str) -> list[int]:
    return [int(n) for pattern in COUNTS for n in pattern.findall(text)]


# ---------- gate 1: one function counts them, by trade ----------


def test_the_record_counts_trades_not_a_position_s_legs(client, engine):
    imp_id = store(engine, RECORD_A, pl.ChargesInput())
    with make_session(engine) as sess:
        imp = sess.get(m.Import, imp_id)
        assert record.not_priced_reasons(sess, imp) == (("before_table", 3),)  # s1, sp, ov
        assert record.not_priced_count(sess, imp) == 3


def test_the_charges_page_s_count_is_the_same_function_s(client, engine):
    imp_id = store(engine, RECORD_A, pl.ChargesInput())
    with make_session(engine) as sess:
        imp = sess.get(m.Import, imp_id)
        trader = sess.scalars(select(m.Trader)).first()
        entries = W.load(sess, trader, imp)
        assert W.build(entries, None).left_out == 3
        one = getattr(W, "no_charge", None)
        assert one is not None, "waterfall.no_charge: the one count"
        counted = one(entries)
        assert counted.not_priced == (("before_table", 3),)
        assert counted.total == 3


def test_every_page_reads_the_count_from_the_one_function(client, engine, monkeypatch):
    """Seven is no count of this record: a page that still counts for itself prints 3 or 4."""
    imp_id = store(engine, RECORD_A, pl.ChargesInput())
    seven = types.SimpleNamespace(not_priced=(("before_table", 7),), none=0, total=7)
    monkeypatch.setattr(W, "no_charge", lambda entries, trips=None: seven, raising=False)
    pages = _pages(client, imp_id)
    assert "7 trades were opened before 01 Oct 2024" in pages["/"]
    assert "7 trades were opened before 01 Oct 2024" in pages["/mirror"]
    assert "7 trades have no calculated charge" in pages["/mirror/fact/charges"]


# ---------- gate 2: the made-up record, every page the same number ----------


def test_every_page_prints_one_count_of_three(client, engine):
    imp_id = store(engine, RECORD_A, pl.ChargesInput())
    pages = _pages(client, imp_id)
    assert OPENED_THREE in pages["/"]  # See before charges
    assert OPENED_THREE in pages["/mirror"]  # Scope's money section
    assert "3 trades have no calculated charge" in pages["/mirror/fact/charges"]
    seen = {path: _counts(text) for path, text in pages.items()}
    # Home's Charges tile ("none on N trades"), while it exists, counts the same 3.
    assert {n for found in seen.values() for n in found} == {3}, seen


def test_no_page_counts_a_position_s_legs(client, engine):
    imp_id = store(engine, RECORD_A, pl.ChargesInput())
    for path, text in _pages(client, imp_id).items():
        assert 4 not in _counts(text), path


# ---------- gate 3: the rule is "opened before", and the sentence says so ----------


def test_the_words_say_opened_before():
    assert charges_words.BEFORE_TABLE_ONE == (
        "1 trade was opened before {day}, so its charges aren't included: the rates start that day."
    )
    assert charges_words.BEFORE_TABLE_MANY == (
        "{n} trades were opened before {day}, so their charges aren't included: "
        "the rates start that day."
    )


def test_a_trade_opened_before_and_closed_after_is_counted_and_said_so(client, engine):
    imp_id = store(engine, RECORD_B, pl.ChargesInput())
    pages = _pages(client, imp_id)
    assert OPENED_ONE in pages["/"]
    assert "1 trade has no calculated charge" in pages["/mirror/fact/charges"]
    for path, text in pages.items():
        assert "trade is before 01 Oct 2024" not in text, path
        assert "trades are before 01 Oct 2024" not in text, path
