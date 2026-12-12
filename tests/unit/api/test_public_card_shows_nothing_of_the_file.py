"""The public challenge card shows a visitor nothing of the owner's file [TICKET-1103].

/c/<token> needs no sign-in. When the owner's latest upload cannot be read (a quantity that
is not whole lots, an instrument with no profile) the page must not carry his instrument,
quantity, trade date or lot size, nor the exception's text: a signed-out visitor sees the
card's neutral state, and only that. Review of PR #262, 30 Nov: str(exc) was rendered here.
Since 1180 the card is drawn from the stored challenge row, so it shows in full here.

Synthetic file: a share-option the profile gives a lot of 500, traded 37 units at a time,
on a date and with a name that cannot appear on any other page by chance.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from services.production.api.app import create_app
from services.production.db import models as m
from services.production.db.session import make_session
from tests.helpers.challenge import set_rule, share, start, stop
from tests.helpers.read_again import FILE as GOOD
from tests.helpers.read_again import HEADER, send, words
from tests.helpers.upload import sign_up

NAME = "RELIANCE 26 FEB 2500 CALL"
SENTENCE = "This challenge's record isn't available right now."


def _row(day: str, time: str, side: str, value: int) -> str:
    return (
        f"{day},{time},{NAME},{side},INTRADAY,NSE,Derivative,37,{value / 37:.2f},{value:.2f},Traded"
    )


BAD = (
    "\n".join(
        [
            HEADER,
            _row("2026-02-17", "09:30:00", "BUY", 25000),
            _row("2026-02-17", "10:00:00", "SELL", 26000),
        ]
    ).encode()
    + b"\n"
)

# What the exception says, and what the file holds: none of it may reach a signed-out visitor.
LEAKS = (
    "RELIANCE",
    "2500",
    "37",
    "500",
    "2026-02-17",
    "17 Feb",
    "Feb 2026",
    "lot size",
    "units of",
    "whole number of lots",
    "NSE:",
    "not a position",
)


def _owner(engine):
    """Signed in with a real file (the demo is replaced by the first real upload, challenge and all)."""
    owner = sign_up(TestClient(create_app()), engine, "C-2", "holder")
    send(owner, GOOD, "good.csv")
    return owner


def _shared_card_then_a_bad_upload(engine):
    """A finished, shared challenge; then the owner uploads the bad file. Returns the page before."""
    owner = _owner(engine)
    set_rule(owner)
    start(owner, engine)
    stop(owner)
    share(owner)
    with make_session(engine) as sess:
        (link,) = [t for t in sess.scalars(select(m.Challenge.share_token)) if t]
    before = TestClient(create_app()).get(f"/c/{link}")
    assert before.status_code == 200
    send(owner, BAD, "bad.csv")
    return link, words(before.text)


def test_a_signed_out_visitor_sees_nothing_of_the_owners_bad_upload(engine):
    link, was = _shared_card_then_a_bad_upload(engine)
    page = TestClient(create_app(), raise_server_exceptions=False).get(f"/c/{link}")
    assert page.status_code == 200
    said = words(page.text)
    for leaked in LEAKS:
        assert leaked not in said, leaked
    for leaked in ("RELIANCE", "2026-02-17", "lot size", "whole number of lots"):
        assert leaked not in page.text, leaked  # not hidden in markup either
    # The stored card, as before the bad upload (1180: the card never reads his record).
    assert SENTENCE not in said and said == was
    # Nothing owner-facing beyond what the card already showed before the bad upload.
    assert "holder" not in page.text  # his login id
    assert set(said.split()) <= set(was.split()) | set(SENTENCE.split())


def test_an_unknown_instrument_shows_a_visitor_nothing_either(engine):
    owner = _owner(engine)
    set_rule(owner)
    start(owner, engine)
    stop(owner)
    share(owner)
    with make_session(engine) as sess:
        (link,) = [t for t in sess.scalars(select(m.Challenge.share_token)) if t]
    send(owner, BAD.replace(b"RELIANCE", b"ZZQUUX"), "unknown.csv")
    page = TestClient(create_app(), raise_server_exceptions=False).get(f"/c/{link}")
    assert page.status_code == 200
    assert "ZZQUUX" not in page.text and "no instrument profile" not in page.text
    assert SENTENCE not in words(page.text)
    assert "Stopped on day 0 of 10" in words(page.text)  # the stored card (1180)


# ---------- the reason text reaches no template ----------

API = Path("services/production/api")


def test_no_route_hands_an_exceptions_text_to_a_page():
    """Grep-style: ``reason=str(exc)`` (or any str of an exception) is on no render path."""
    found = []
    for path in sorted(API.glob("*.py")):
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if re.search(r"reason\s*=\s*(str|repr)\(", line) or re.search(r"=\s*str\(exc", line):
                found.append(f"{path}:{number}: {line.strip()}")
    assert found == []


def test_no_not_ready_page_prints_a_reason():
    for name in ("mirror_no_profile.html", "eligibility_unreadable.html", "challenge_shared.html"):
        source = (API / "templates" / name).read_text(encoding="utf-8")
        assert not re.search(r"\{\{\s*(reason|exc|error)\b", source), name


@pytest.mark.parametrize("name", ["mirror_no_profile.html", "challenge_shared.html"])
def test_the_not_ready_pages_carry_only_words_from_the_copy_module(name):
    """Every sentence the template holds is a signed one: the rest comes from the words module."""
    source = (API / "templates" / name).read_text(encoding="utf-8")
    assert "str(" not in source and "exception" not in source.lower()
    words_module = (API / "record_words.py").read_text(encoding="utf-8")
    assert "pending D9" not in words_module  # signed: Pawan's comment of 30 Nov, 14:30
    for signed in (
        "This challenge's record isn't available right now.",
        (
            "Your file has {instrument} in a quantity that is not a whole number of lots, so Scope "
            "can't read this upload yet."
        ),
        "This is our gap, not a problem with your file. Nothing has been discarded.",
    ):
        assert signed in words_module, signed


def test_no_page_says_an_earlier_reading_still_shows():
    """No route shows one after an unreadable upload: the failed upload becomes the record."""
    for path in sorted([*API.glob("*.py"), *(API / "templates").rglob("*.html")]):
        assert "earlier reading still shows" not in path.read_text(encoding="utf-8").lower(), path
