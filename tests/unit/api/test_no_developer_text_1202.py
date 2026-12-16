"""TICKET-1202: the "What we read" pages show no developer text.

An upload with an option row whose year cannot be told (the expiry would land more than
120 days out), a row that is simply not a traded row, and so few trades a day that the
journal default is per-N-trips. Rendered through the real upload route, on made-up rows.
The trader sees the signed words (D9, Jira 18203); the adapter's own sentence goes to the log.
"""

from __future__ import annotations

import logging
import re
from html import unescape

import pytest
from sqlalchemy import select

from services.production.db import models as m
from services.production.db.session import make_session
from tests.helpers.upload import upload

HEADER = (
    "Date,Time,Name,Buy/Sell,Order,Exchange,Segment,Quantity/Lot,Trade Price,Trade Value,Status"
)
SELL = "2026-09-17,09:48:11,NIFTY 22 SEP 23300 PUT,SELL,INTRADAY,NSE,Derivative,65,140.45,9129.25,Traded"
BUY = "2026-09-17,09:39:08,NIFTY 22 SEP 23300 PUT,BUY,INTRADAY,NSE,Derivative,65,135.20,8788.00,Traded"
AMBIGUOUS_YEAR = (
    "2026-05-20,10:00:00,CRUDEOILM 14 MAY 9700 CALL,BUY,INTRADAY,MCX,Commodity,10,"
    "195.05,1950.50,Traded"
)
CANCELLED = (
    "2026-09-17,10:01:00,NIFTY 22 SEP 23300 PUT,BUY,INTRADAY,NSE,Derivative,65,"
    "135.20,8788.00,Cancelled"
)
FILE = f"{HEADER}\n{SELL}\n{BUY}\n{AMBIGUOUS_YEAR}\n{CANCELLED}".encode()

CONTRACT_LINE = "We couldn't tell which contract this row is, so we didn't guess."
OTHER_LINE = "We couldn't read this row."

SNAKE_CASE = re.compile(r"\b[a-z][a-z0-9]*(?:_[a-z0-9]+)+\b")
BANNED = ("inference", "inferred", "misfired", "per_n_trips", "dhan_tradebook", "Journal unit")
THE_TRADERS_OWN = (
    r'<span class="upload__file-name">.*?</span>',
    r"<p[^>]*duplicate__raw[^>]*>.*?</p>",
)


def shown(html: str) -> str:
    """Visible text, less the trader's own file names and raw rows, which are his words."""
    for own in THE_TRADERS_OWN:
        html = re.sub(own, " ", html, flags=re.DOTALL)
    html = re.sub(r"<(script|style)\b.*?</\1>", " ", html, flags=re.DOTALL)
    return " ".join(unescape(re.sub(r"<[^>]+>", " ", html)).split())


@pytest.fixture()
def the_import(client, engine, caplog):
    caplog.set_level(logging.INFO)
    response = upload(client, content=FILE)
    assert response.status_code == 303, response.text[:400]
    with make_session(engine) as sess:
        return sess.scalars(select(m.Import).order_by(m.Import.id.desc())).first()


def test_the_upload_is_the_one_this_test_means(the_import, engine):
    """Guard on the fixture: the sparse journal default and both kinds of row exist."""
    assert the_import.density_default_unit == "per_n_trips"
    with make_session(engine) as sess:
        rows = sess.scalars(select(m.ImportRow).where(m.ImportRow.import_id == the_import.id)).all()
    assert sorted(r.status for r in rows).count("REJECTED") == 2


@pytest.mark.parametrize("path", ["/imports/{id}", "/mirror/fact/unread"])
def test_the_page_says_the_signed_words_and_no_developer_text(client, the_import, path):
    page = client.get(path.format(id=the_import.id))
    assert page.status_code == 200
    text = shown(page.text)
    assert CONTRACT_LINE in text and OTHER_LINE in text
    for word in BANNED:
        assert word.lower() not in text.lower(), word
    assert SNAKE_CASE.findall(text) == []


def test_the_review_page_drops_the_two_provenance_identifiers(client, the_import):
    text = shown(client.get(f"/imports/{the_import.id}").text)
    assert "Read by Scope version" in text
    assert "Every figure above can be reproduced from your file and these versions." in text


def test_the_log_names_the_row_and_which_line_and_never_the_adapters_sentence(the_import, caplog):
    """Founder ruling (Jira 18217): the raw reason can hold values from his file, so the log
    carries the import id, the row number and A or B, and the raw reason stays in import_row.
    The upload runs in the fixture, so its log is the setup phase's."""
    logged = " ".join(r.getMessage() for r in caplog.get_records("setup"))
    assert f"import {the_import.id} row 3 not read: A" in logged
    assert f"import {the_import.id} row 4 not read: B" in logged
    for raw in (
        "year inference misfired",
        "inferred expiry",
        "Cancelled",
        "2027-05-14",
        "CRUDEOILM",
    ):
        assert raw not in logged


def test_what_is_stored_is_still_the_adapters_sentence(the_import, engine):
    with make_session(engine) as sess:
        stored = sess.scalars(
            select(m.ImportRow.reason).where(
                m.ImportRow.import_id == the_import.id, m.ImportRow.status == "REJECTED"
            )
        ).all()
    assert any("year inference misfired" in (r or "") for r in stored)


@pytest.mark.parametrize(
    "reason",
    [
        (
            "inferred expiry 2027-05-14 is 359 days after the trade -- the year inference misfired, "
            "so the contract cannot be identified"
        ),
        "name 'X' is not 'SYMBOL DD MON STRIKE CALL|PUT' -- the contract cannot be identified",
        "unknown month 'XYZ' in name 'N 1 XYZ 5 CALL'",
        "no expiry date on or after the trade date could be formed",
        "symbol 'S' names no real expiry: day is out of range for month",
        "contract 'S' expired 2026-01-01, before the trade",
        (
            "a monthly contract on X names no expiry day, and there is no rule for that exchange's "
            "expiry day -- the contract cannot be identified"
        ),
        "symbol 'S' is not a contract name and the row has no ISIN -- the instrument cannot be identified",
    ],
)
def test_every_contract_refusal_says_the_contract_line(reason):
    from services.production.api import row_words

    assert row_words.plain(reason) == CONTRACT_LINE


@pytest.mark.parametrize(
    "reason",
    [
        "status is 'Cancelled', not 'Traded'",
        "unknown side 'X'",
        "unknown segment 'Y'",
        "quantity is not whole: 1.5",
        "unparseable date/time: bad",
        "name is empty",
        "ValueError: something",
        "expected 11 columns, found 3",
        "No date",
        None,
        "",
    ],
)
def test_anything_else_says_the_other_line(reason):
    from services.production.api import row_words

    assert row_words.plain(reason) == OTHER_LINE


@pytest.mark.parametrize(
    "reason",
    [
        "unknown side 'contract'",
        "status is 'expiry', not 'Traded'",
        "unknown segment 'the contract cannot be identified'",
        'unknown side "instrument cannot be identified"',
        "quantity is not whole: 1.5 in 'unknown month'",
    ],
)
def test_a_quoted_value_cannot_make_an_ordinary_reason_an_a(reason):
    """The match reads the adapter's fixed text, not the values it quotes from his file."""
    from services.production.api import row_words

    assert row_words.which(reason) == "B"
    assert row_words.plain(reason) == OTHER_LINE


@pytest.mark.parametrize(
    "reason",
    [
        "unknown month 'contract' in name 'expiry'",
        "symbol 'x' names no real expiry: day is out of range for month",
        "contract 'expiry' expired 2026-01-01, before the trade",
    ],
)
def test_the_fixed_text_still_makes_an_a_whatever_is_quoted(reason):
    from services.production.api import row_words

    assert row_words.which(reason) == "A"
    assert row_words.plain(reason) == CONTRACT_LINE
