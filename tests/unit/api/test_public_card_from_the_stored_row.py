"""The public card /c/<token> is drawn from the challenge row alone [TICKET-1180].

The card's line is stored on the challenge when it ends (``card_line``, written by ``_end`` at
finish or stop). The public page reads that line and nothing else: never the owner's record,
never a trade. With his record made unreadable (a quantity that is not whole lots, an instrument
with no profile) a signed-out visitor still sees the stored card, and nothing of the owner.

A row ended without a stored line shows the "isn't available" sentence until it is filled, once,
the next time the owner opens /challenge. Removing the link and deleting the account still take
the card away.

All files are synthetic.
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, select, update

from services.production.api.app import create_app
from services.production.db import models as m
from services.production.db.session import make_session
from tests.helpers.challenge import set_rule, share, start, stop, token
from tests.helpers.read_again import FILE as GOOD
from tests.helpers.read_again import HEADER, send, words
from tests.helpers.upload import CSRF, sign_up

UNAVAILABLE = "This challenge's record isn't available right now."

# Hand-worked from the shipped card words (rules/challenge.py card_line, 1004) and the rule's chip
# words (rules/chips.py "At most {v} trades in a day", v = 2):
# - started today and stopped at once: no day of it is in his 2024 file, so day 0 of 10.
DAY_0 = "Stopped on day 0 of 10 · the rules you set: At most 2 trades in a day · no day of it in a file yet"
# - started on Tue 2 Jan 2024 (moved back by hand) and stopped: his file holds 2, 3 and 4 Jan,
#   three NSE trading days, two round trips on each, so the rule (at most 2) is kept on all three.
DAY_3 = "Stopped on day 3 of 10 · the rules you set: At most 2 trades in a day · kept on 3 of 3 days"

NAME = "RELIANCE 26 FEB 2500 CALL"


def _row(day: str, time: str, side: str, value: int) -> str:
    return (f"{day},{time},{NAME},{side},INTRADAY,NSE,Derivative,37,{value / 37:.2f},"
            f"{value:.2f},Traded")


# 37 units of an option whose lot is 500: not whole lots, so his record can't be read.
MISDECLARED = "\n".join([
    HEADER,
    _row("2026-02-17", "09:30:00", "BUY", 25000),
    _row("2026-02-17", "10:00:00", "SELL", 26000),
]).encode() + b"\n"
UNKNOWN = MISDECLARED.replace(b"RELIANCE", b"ZZQUUX")

# Negative space (rule 18): nothing of the owner, his files or a result reaches the public page.
NEVER = ("₹", "Rs", "holder", "RELIANCE", "ZZQUUX", "NIFTY", "2500", "20000", "37", "2024",
         "2026-02-17", "17 Feb", "Jan", "lot", "quantity", "units of", "profit", "loss", "NSE")


def _owner(engine):
    owner = sign_up(TestClient(create_app()), engine, "C-2", "holder")
    send(owner, GOOD, "good.csv")
    set_rule(owner)
    start(owner, engine)
    return owner


def _backdate(engine, day: str) -> None:
    with make_session(engine) as sess:
        sess.execute(update(m.Challenge).values(start_day=day))
        sess.commit()


def _link(engine) -> str:
    with make_session(engine) as sess:
        (link,) = [t for t in sess.scalars(select(m.Challenge.share_token)) if t]
    return link


def _visitor():
    """A signed-out client whose app records every SQL statement it runs."""
    app = create_app()
    seen: list[str] = []
    event.listen(app.state.engine, "before_cursor_execute",
                 lambda conn, cursor, statement, *a: seen.append(statement.lower()))
    return TestClient(app, raise_server_exceptions=False), seen


def _public(link: str, monkeypatch) -> tuple[int, str, list[str]]:
    """GET /c/<link> signed out, with load_for made to fail loudly if anything calls it."""
    from services.production.mirror import loader

    def refuse(*_a, **_k):
        raise AssertionError("the public card read the owner's record")

    with monkeypatch.context() as patch:  # only this; conftest's environment stays set
        patch.setattr(loader, "load_for", refuse)
        visitor, seen = _visitor()
        page = visitor.get(f"/c/{link}")
    return page.status_code, page.text, seen


def _assert_card_only(text: str, card: str) -> None:
    said = words(text)
    assert card in said, said
    assert UNAVAILABLE not in said
    for never in NEVER:
        assert never not in said, never


# ---------- gate 1: drawn from the stored row, never the record ----------

@pytest.mark.parametrize("backdate, card", [(None, DAY_0), ("2024-01-02", DAY_3)])
def test_the_public_card_is_the_stored_line_and_reads_no_record(engine, monkeypatch, backdate, card):
    owner = _owner(engine)
    if backdate:
        _backdate(engine, backdate)
    stop(owner)
    share(owner)
    # The owner's own page shows the same words for this ended challenge.
    assert card in words(owner.get("/challenge").text)
    status, text, seen = _public(_link(engine), monkeypatch)
    assert status == 200
    _assert_card_only(text, card)
    # Not a trade, not an import, not his record: only the challenge row.
    for table in ("trip", "import", "raw_file", "import_row"):
        assert not any(f" {table} " in s or f'"{table}"' in s or f" {table}\n" in s for s in seen), table


# ---------- gate 2: his record unreadable, the card still shows ----------

@pytest.mark.parametrize("bad", [MISDECLARED, UNKNOWN], ids=["misdeclared-quantity", "unknown-instrument"])
def test_an_unreadable_record_still_shows_the_stored_card_signed_out(engine, monkeypatch, bad):
    owner = _owner(engine)
    _backdate(engine, "2024-01-02")
    stop(owner)
    share(owner)
    send(owner, bad, "bad.csv")
    status, text, _seen = _public(_link(engine), monkeypatch)
    assert status == 200
    _assert_card_only(text, DAY_3)
    assert "whole number of lots" not in text and "no instrument profile" not in text


# ---------- gate 3: a card ended without its line is filled once ----------

def test_a_card_with_no_stored_line_says_unavailable_then_is_filled_once(engine, monkeypatch):
    owner = _owner(engine)
    _backdate(engine, "2024-01-02")
    stop(owner)
    share(owner)
    with make_session(engine) as sess:  # as a row ended before its line was stored would read
        sess.execute(update(m.Challenge).values(card_line=None))
        sess.commit()
    link = _link(engine)
    status, text, _seen = _public(link, monkeypatch)
    assert status == 200 and UNAVAILABLE in words(text)
    assert "Stopped on day" not in words(text)

    owner.get("/challenge")  # his next look at his own page stores it
    with make_session(engine) as sess:
        assert sess.scalars(select(m.Challenge.card_line)).one() == DAY_3
    status, text, _seen = _public(link, monkeypatch)
    assert status == 200
    _assert_card_only(text, DAY_3)

    send(owner, MISDECLARED, "bad.csv")  # filled once: later uploads never touch it
    owner.get("/challenge")
    with make_session(engine) as sess:
        assert sess.scalars(select(m.Challenge.card_line)).one() == DAY_3


# ---------- gate 4: the link comes down, and the card goes with the account ----------

def test_removing_the_link_still_makes_the_card_404(engine, monkeypatch):
    owner = _owner(engine)
    stop(owner)
    share(owner)
    link = _link(engine)
    owner.post("/challenge/unshare", data={"csrf_token": token(owner)})
    status, _text, _seen = _public(link, monkeypatch)
    assert status == 404


def test_deleting_the_account_removes_the_stored_card(engine, monkeypatch):
    owner = _owner(engine)
    stop(owner)
    share(owner)
    link = _link(engine)
    csrf = CSRF.search(owner.get("/account/delete").text).group(1)
    assert owner.post("/account/delete", data={"understood": "yes", "csrf_token": csrf}).status_code == 200
    with make_session(engine) as sess:
        assert sess.scalars(select(m.Challenge)).all() == []
    status, _text, _seen = _public(link, monkeypatch)
    assert status == 404
