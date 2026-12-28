"""TICKET-1375: one rule, one name. A rule is shown by its own name everywhere it appears.

Ruling: "A rule is always shown by its own name ('At most 3 trades in a day'). 'If I've taken
3 trades → stop for the day' goes."

Gate:
1. A rule is shown by its own name on Set a rule, the hero after setting it, Rules → Today, the
   rule card, Before the session (and Home's line), e.g. "At most 3 trades in a day".
2. The "If I've taken N trades → stop for the day" wording is gone from every page.
3. Each kind's name comes from one place (``chips.name``), so no page can name it another way.

The names below are typed from the ruling and the chips' own words as Set a rule shows them,
not read back from the module under test. The record is tests.helpers.read_again.FILE (made up):
six NIFTY option trades, 02-04 Jan 2024, two a day at 09:30 and 10:00.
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
from tests.helpers.rule_clock import set_clock
from tests.helpers.upload import CSRF

# (kind, value, its one name), typed by hand
NAMES = [
    ("day_down", 5, "Stop for the day once it is down ₹5,000"),
    ("most_trades", 3, "At most 3 trades in a day"),
    ("most_trades", 1, "At most 1 trade in a day"),
    ("losses_in_a_row", 2, "Stop for the day after 2 losses in a row"),
    ("last_hour", 14, "No new trade from 14:00"),
    ("most_lots", 2, "At most 2 lots a trade"),
    # TICKET-1394: a 1-lot rule says its singular, as "1 trade" does above
    ("most_lots", 1, "At most 1 lot a trade"),
    ("first_minutes", 30, "No trades in the first 30 minutes"),
]

# Second names any kind carried before this ticket: the if-then lines and the row labels.
SECOND_NAMES = re.compile(r"If I've|If I'm|If it's|→ stop for the day|→ no new trade|→ at most")


def words(page: str) -> str:
    return _words(page).replace(" .", ".")


def token(client) -> str:
    return CSRF.search(client.get("/rules/today").text).group(1)


def _section(page: str, heading: str) -> str:
    found = re.search(
        rf'<section[^>]*data-section="{heading}"[^>]*>(.*?)</section>', page, re.DOTALL
    )
    assert found, heading
    return found.group(1)


def _add(engine, kind: str, value: int, text: str = "x", screen: str = "standing") -> int:
    """A rule saved with other words than its own name: the page must not print them."""
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader)).one()
        row = m.RuleDeclaration(
            trader_id=trader.id,
            text=text,
            declared_at=datetime(2024, 1, 1, tzinfo=UTC),
            factor=kind,
            value=value,
            applies_from="2024-01-01",
            applies_to=None,
            screen=screen,
        )
        sess.add(row)
        sess.commit()
        return row.id


# ---------- gate 3: one place ----------


@pytest.mark.parametrize(("kind", "value", "name"), NAMES)
def test_each_kind_is_named_in_one_place(kind, value, name):
    assert hasattr(chips, "name"), "no single name source yet"
    assert chips.name(kind, value, "saved words") == name


def test_a_kind_the_chips_no_longer_hold_reads_as_saved():
    assert chips.name("gone_kind", 3, "As it was saved") == "As it was saved"
    assert chips.name("most_trades", None, "As it was saved") == "As it was saved"


def test_no_kind_carries_a_second_name():
    for attr in ("if_then", "if_then_words", "named", "named_by_value"):
        assert not hasattr(chips.RuleFactor, attr), attr
    assert not hasattr(routes_rules, "if_then")
    assert not hasattr(routes_rules, "rule_label")


# ---------- gates 1 and 2: every place, by its own name ----------


@pytest.mark.parametrize(("kind", "value", "name"), NAMES)
def test_the_rules_page_names_each_kind_by_its_own_name(
    client, engine, monkeypatch, kind, value, name
):
    send(client)
    rid = _add(engine, kind, value)
    monkeypatch.setattr(routes_rules, "trader_today", lambda: date(2024, 1, 5))
    # Since 1396 the tab draws a day only when one is asked for (Home's line asks for one), and
    # each rule is a row of "Your rules" (rx-card).
    page = client.get("/rules?day=2024-01-05").text
    assert name in words(_section(page, "today"))
    card = re.search(r'<div class="rx-card"[^>]*>(.*?)<details', page, re.DOTALL)
    assert card, "no rule card"
    assert words(card.group(1)).startswith(name)
    trades = words(client.get(f"/rules/trades?rule={rid}&which=after").text)
    assert name in trades
    for said in (words(page), trades):
        assert not SECOND_NAMES.search(said), said


def test_set_a_rule_says_each_chip_as_the_rules_own_name(client, engine):
    send(client)
    said = words(client.get("/rules/set?factor=most_trades").text)
    assert "At most 3 trades in a day" in said
    assert not SECOND_NAMES.search(said)


def test_before_the_session_says_the_rule_set_for_today_by_its_name(client, engine, monkeypatch):
    send(client)
    set_clock(monkeypatch, "2026-12-24", "09:00")  # a trading day, before the close (TICKET-1441)
    client.post(
        "/rules/today", data={"factor": "most_trades", "value": "3", "csrf_token": token(client)}
    )
    said = words(client.get("/rules/today").text)
    assert "Set for today: At most 3 trades in a day." in said
    today = routes_rules.trader_today().isoformat()  # the tab draws today when asked (1396)
    rules = words(client.get(f"/rules?day={today}").text)
    assert "At most 3 trades in a day" in rules
    assert not SECOND_NAMES.search(said) and not SECOND_NAMES.search(rules)


def test_the_hero_after_setting_it_names_it_by_its_name(client, engine):
    send(client)
    form = client.get("/rules/set?factor=most_trades&back=/scope/hero/behaviour").text
    r = client.post(
        "/rules/set",
        data={
            "factor": "most_trades",
            "value": "3",
            "back": "/scope/hero/behaviour",
            "csrf_token": CSRF.search(form).group(1),
        },
        follow_redirects=False,
    )
    assert r.status_code == 303
    hero = client.get(r.headers["location"]).text
    place = re.search(r'<div class="hero-rules".*?</div>', hero, re.DOTALL)
    assert place, "no rule place on the hero"
    said = words(place.group(0))
    assert "At most 3 trades in a day" in said
    assert not SECOND_NAMES.search(said)


def test_homes_line_names_the_rule_by_its_name(client, engine):
    send(client)  # no export date: 03 Jan is the latest complete day; its 2nd trade breaks it
    _add(engine, "most_trades", 1)
    home = client.get("/").text
    line = re.search(r'<p class="[^"]*rules-line[^"]*".*?</p>', home, re.DOTALL)
    assert line, "no home line"
    assert words(line.group(0)) == "03 Jan 2024: At most 1 trade in a day broken at trade 2"
