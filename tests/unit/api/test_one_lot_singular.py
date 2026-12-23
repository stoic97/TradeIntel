"""TICKET-1394: a 1-lot rule says "lot". The Size rule's name used its plural for every value,
so Home's "Stay at 1 lot" became the rule "At most 1 lots a trade".

Gate:
1. ``chips.FACTORS["most_lots"].words(1)`` is "At most 1 lot a trade" and ``.words(2)`` is
   "At most 2 lots a trade": the phrase says ``{n}`` as the other kinds do.
2. Every page that prints a rule's one name says "1 lot" for a 1-lot rule.
3. A rule saved before the fix, with the old words, reads through ``chips.name``.

The names are typed by hand from the ticket, not read back from chips.py. The record is
tests.helpers.read_again.FILE (made up): six NIFTY option trades, 02-04 Jan 2024.
"""

from __future__ import annotations

import re
from datetime import UTC, date, datetime

import pytest
from sqlalchemy import select

from services.production.api import routes_rules
from services.production.db import models as m
from services.production.db.session import make_session
from services.production.rules import chips
from tests.helpers.read_again import send
from tests.helpers.read_again import words as _words

ONE = "At most 1 lot a trade"
TWO = "At most 2 lots a trade"
OLD = "At most 1 lots a trade"  # the words a 1-lot rule was saved with before this ticket


def words(page: str) -> str:
    return _words(page).replace(" .", ".")


def _section(page: str, heading: str) -> str:
    found = re.search(
        rf'<section[^>]*data-section="{heading}"[^>]*>(.*?)</section>', page, re.DOTALL
    )
    assert found, heading
    return found.group(1)


def _add(engine, value: int, text: str) -> int:
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader)).one()
        row = m.RuleDeclaration(
            trader_id=trader.id,
            text=text,
            declared_at=datetime(2024, 1, 1, tzinfo=UTC),
            factor="most_lots",
            value=value,
            applies_from="2024-01-01",
            applies_to=None,
            screen="standing",
        )
        sess.add(row)
        sess.commit()
        return row.id


# ---------- gate 1 ----------


def test_one_lot_is_said_singular():
    assert chips.FACTORS["most_lots"].words(1) == ONE


def test_two_lots_stay_plural():
    assert chips.FACTORS["most_lots"].words(2) == TWO


def test_the_size_phrase_says_its_noun_as_the_other_kinds_do():
    f = chips.FACTORS["most_lots"]
    assert "{n}" in f.phrase
    assert (f.noun, f.one) == ("lots", "lot")


# ---------- gate 3 ----------


def test_a_rule_saved_with_the_old_words_reads_by_its_name():
    assert chips.name("most_lots", 1, OLD) == ONE


def test_the_rules_own_reader_works_it_out_again():
    class Saved:
        factor, value, text = "most_lots", 1, OLD

    assert routes_rules.rule_words(Saved()) == ONE


# ---------- gate 2: the pages ----------


def test_the_rules_page_says_one_lot(client, engine, monkeypatch):
    send(client)
    rid = _add(engine, 1, OLD)
    monkeypatch.setattr(routes_rules, "trader_today", lambda: date(2024, 1, 5))
    page = client.get("/rules").text
    said = words(page)
    assert ONE in said
    assert "1 lots" not in said
    trades = words(client.get(f"/rules/trades?rule={rid}&which=after").text)
    assert ONE in trades and "1 lots" not in trades


def test_set_a_rule_says_one_lot(client, engine):
    send(client)
    said = words(client.get("/rules/set?factor=most_lots").text)
    assert "1 lots" not in said


@pytest.mark.parametrize("value", [1, 2])
def test_set_a_rule_saves_the_right_words(client, engine, value):
    from tests.helpers.upload import CSRF

    send(client)
    form = client.get("/rules/set?factor=most_lots").text
    client.post(
        "/rules/set",
        data={
            "factor": "most_lots",
            "value": str(value),
            "csrf_token": CSRF.search(form).group(1),
        },
        follow_redirects=False,
    )
    with make_session(engine) as sess:
        row = sess.scalars(
            select(m.RuleDeclaration).where(m.RuleDeclaration.factor == "most_lots")
        ).one()
    assert row.text == (ONE if value == 1 else TWO)
