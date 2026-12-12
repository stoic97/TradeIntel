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

import re
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, inspect, select, update

from services.production.api.app import create_app
from services.production.db import models as m
from services.production.db.session import make_session
from services.production.mirror import loader as file_loader
from tests.helpers.challenge import set_rule, share, start, stop, token
from tests.helpers.read_again import FILE as GOOD
from tests.helpers.read_again import HEADER, send, words
from tests.helpers.upload import CSRF, sign_up

UNAVAILABLE = "This challenge's record isn't available right now."

# Hand-worked from the shipped card words (rules/challenge.py card_line, 1004) and the rule's chip
# words (rules/chips.py "At most {v} trades in a day", v = 2):
# - started today and stopped at once: no day of it is in his 2024 file, so day 0 of 10.
DAY_0 = "Stopped on day 0 of 10 · the rules you set: At most 2 trades in a day · no day of it in a file yet"
# - started on Tue 2 Jan 2024 and the rule set on 1 Dec 2023 (both moved back by hand), then
#   stopped: his file holds 2, 3 and 4 Jan, three NSE trading days, two round trips on each, so the
#   rule (at most 2) is kept on all three: day 3 of 10, kept on 3 of 3.
DAY_3 = (
    "Stopped on day 3 of 10 · the rules you set: At most 2 trades in a day · kept on 3 of 3 days"
)

NAME = "RELIANCE 26 FEB 2500 CALL"


def _row(day: str, time: str, side: str, value: int) -> str:
    return (
        f"{day},{time},{NAME},{side},INTRADAY,NSE,Derivative,37,{value / 37:.2f},{value:.2f},Traded"
    )


# 37 units of an option whose lot is 500: not whole lots, so his record can't be read.
MISDECLARED = (
    "\n".join(
        [
            HEADER,
            _row("2026-02-17", "09:30:00", "BUY", 25000),
            _row("2026-02-17", "10:00:00", "SELL", 26000),
        ]
    ).encode()
    + b"\n"
)
UNKNOWN = MISDECLARED.replace(b"RELIANCE", b"ZZQUUX")

# Negative space (rule 18): nothing of the owner, his files or a result reaches the public page.
NEVER = (
    "₹",
    "Rs",
    "holder",
    "RELIANCE",
    "ZZQUUX",
    "NIFTY",
    "2500",
    "20000",
    "37",
    "2024",
    "2026-02-17",
    "17 Feb",
    "Jan",
    "lot",
    "quantity",
    "units of",
    "profit",
    "loss",
    "NSE",
)


def _owner(engine, rule_set_on: str | None = None):
    """Signed in with his 2024 file and a challenge started on at most 2 trades a day. With
    ``rule_set_on`` the rule is written as set on that day, so it governs his 2024 trades (a rule
    governs only trades opened after it was set); rule rows are insert-only, so it is written so."""
    owner = sign_up(TestClient(create_app()), engine, "C-2", "holder")
    send(owner, GOOD, "good.csv")
    if rule_set_on is None:
        set_rule(owner)
    else:
        with make_session(engine) as sess:
            trader = sess.scalars(select(m.Trader).where(m.Trader.login_id == "holder")).one()
            sess.add(
                m.RuleDeclaration(
                    trader_id=trader.id,
                    text="At most 2 trades in a day",
                    declared_at=datetime.fromisoformat(rule_set_on).replace(tzinfo=UTC),
                    factor="most_trades",
                    value=2,
                    applies_from=rule_set_on,
                    applies_to=None,
                    screen=None,
                )
            )
            sess.commit()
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
    event.listen(
        app.state.engine,
        "before_cursor_execute",
        lambda conn, cursor, statement, *a: seen.append(statement.lower()),
    )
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
def test_the_public_card_is_the_stored_line_and_reads_no_record(
    engine, monkeypatch, backdate, card
):
    owner = _owner(engine, "2023-12-01" if backdate else None)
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
        assert not any(
            f" {table} " in s or f'"{table}"' in s or f" {table}\n" in s for s in seen
        ), table


# ---------- gate 2: his record unreadable, the card still shows ----------


@pytest.mark.parametrize(
    "bad", [MISDECLARED, UNKNOWN], ids=["misdeclared-quantity", "unknown-instrument"]
)
def test_an_unreadable_record_still_shows_the_stored_card_signed_out(engine, monkeypatch, bad):
    owner = _owner(engine, "2023-12-01")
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
    owner = _owner(engine, "2023-12-01")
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
    assert (
        owner.post("/account/delete", data={"understood": "yes", "csrf_token": csrf}).status_code
        == 200
    )
    with make_session(engine) as sess:
        assert sess.scalars(select(m.Challenge)).all() == []
    status, _text, _seen = _public(link, monkeypatch)
    assert status == 404


# ---------- gate 1: /challenge shows the same stored line after a later upload ----------


def _copy(row, **changed):
    values = {a.key: getattr(row, a.key) for a in inspect(type(row)).column_attrs if a.key != "id"}
    return type(row)(**{**values, **changed})


def _a_later_file_with_two_more_trades_on_4_jan(engine) -> None:
    """A newer import, so his current file from now on: the same trips, plus two more on Thu 4 Jan."""
    with make_session(engine) as sess:
        trader = sess.get(m.Trader, sess.scalars(select(m.Challenge.trader_id)).one())
        old = file_loader.current_import(sess, trader)
        raw = _copy(sess.get(m.RawFile, old.raw_file_id), sha256="f" * 64)
        sess.add(raw)
        sess.flush()
        imp = _copy(old, raw_file_id=raw.id)
        sess.add(imp)
        sess.flush()
        trips = list(sess.scalars(select(m.Trip).where(m.Trip.import_id == old.id)))
        extra = [t for t in trips if t.trading_day == "2024-01-04"][:2]
        assert len(extra) == 2
        for t in trips:
            sess.add(_copy(t, import_id=imp.id))
        # A real later upload keeps the rows its trips were read from, and a NIFTY lot is read
        # from the expiry on them (TICKET-966); the copy keeps them too.
        for r in sess.scalars(select(m.ImportRow).where(m.ImportRow.import_id == old.id)):
            sess.add(_copy(r, import_id=imp.id))
        for i, t in enumerate(extra):
            sess.add(_copy(t, import_id=imp.id, trip_id=f"{t.trip_id}-again{i}"))
        sess.commit()
        assert file_loader.current_import(sess, trader).id == imp.id


def test_after_a_later_upload_challenge_and_the_public_card_show_the_same_stored_line(
    engine, monkeypatch
):
    """1004's rule: a card is kept as it read when it ended. A later file adds two trades on
    Thu 4 Jan (four that day, so at most 2 is broken there): counted live it would read kept on
    2 of 3 days. Both pages keep the stored line, kept on 3 of 3."""
    owner = _owner(engine, "2023-12-01")
    _backdate(engine, "2024-01-02")
    stop(owner)
    share(owner)
    _a_later_file_with_two_more_trades_on_4_jan(engine)
    card = re.search(
        r'<section class="card challenge__card">\s*<p class="body">(.*?)</p>',
        owner.get("/challenge").text,
        re.DOTALL,
    )
    assert card and words(card.group(1)) == DAY_3, card and words(card.group(1))
    status, text, _seen = _public(_link(engine), monkeypatch)
    assert status == 200
    _assert_card_only(text, DAY_3)


def test_challenge_s_ended_card_keeps_its_count_links(engine):
    """The stored line is drawn with the same links as before (1082): each count opens its trades."""
    owner = _owner(engine, "2023-12-01")
    _backdate(engine, "2024-01-02")
    stop(owner)
    page = owner.get("/challenge").text
    for href in ('href="/challenge/trades"', 'href="/challenge/trades?days=kept"'):
        assert href in page, href


@pytest.mark.parametrize(
    "line, want",
    [
        (
            "10 trading days · the rules you set: At most 2 trades in a day · kept on 7 of 10 days",
            (False, 10, 10, "At most 2 trades in a day", 7),
        ),
        (
            (
                "Stopped on day 4 of 20 · the rules you set: At most 2 trades in a day, No new trade after a "
                "loss · kept on 1 of 4 days"
            ),
            (True, 4, 20, "At most 2 trades in a day, No new trade after a loss", 1),
        ),
        (
            "Stopped on day 0 of 10 · the rules you set: At most 2 trades in a day · no day of it in a file yet",
            (True, 0, 10, "At most 2 trades in a day", 0),
        ),
    ],
)
def test_a_stored_line_reads_back_into_its_counts(line, want):
    from services.production.rules import challenge as C

    assert hasattr(C, "read_card"), "no reader for a stored line"
    got = C.read_card(line)
    assert (got.stopped, got.so_far, got.length, got.rules, got.kept) == want
