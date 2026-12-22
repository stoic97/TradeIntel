"""TICKET-1397: start a challenge in one tap (epic 1395).

Gate (from the ticket, numbered as it numbers them):
1. With no challenge running, the hero offers up to three rules from
   ``home_habits.focus_options`` (Home's "Your focus" source), each with its "From {finding}"
   tag, its evidence line as Home prints it, and one button "Start 10 days with this ›";
   "Or choose your own rule ›" opens ``/rules/set``.
2. One tap (a POST with CSRF, no JavaScript) saves that rule exactly as ``/rules/set`` would and
   starts a 10-trading-day challenge on it exactly as ``/challenge/start`` would, in one request;
   the page that follows shows the running challenge. A rule he already has in force is reused.
3. Home's "Make this my focus" opens this start with that option chosen; Home keeps its card.
4. No new table and no migration: the rule is a ``RuleDeclaration``, the challenge a
   ``Challenge`` row.

The record is tests.helpers.read_again.FILE (made up): six NIFTY option trades, two a day on
Tue 02, Wed 03 and Thu 04 Jan 2024. The Size finding is made up too, as Home's own focus test
makes it (test_home_process_focus_found): usual 1 lot, 30 trades, 24 made money (80 of 100);
3 lots or more, 30 trades, 6 made money (20 of 100). So the one offer is "Stay at 1 lot".
"""

from __future__ import annotations

import json
import re
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest
from sqlalchemy import delete, select

from services.production.api import home_habits as HH
from services.production.api import routes_challenge, routes_rules
from services.production.db import models as m
from services.production.db.session import make_session
from tests.helpers.challenge import token
from tests.helpers.read_again import send
from tests.helpers.read_again import words as _words

# Thu 04 Jan 2024, the last day in the file: the next NSE trading day is Fri 05 Jan 2024.
TODAY = date(2024, 1, 4)
FIRST_DAY = "2024-01-05"


def words(page: str) -> str:
    return re.sub(r"\s+", " ", _words(page)).replace(" .", ".").replace(" ;", ";").strip()


@pytest.fixture()
def sized(monkeypatch):
    win, loss = SimpleNamespace(is_win=True, lots=1), SimpleNamespace(is_win=False, lots=3)
    usual = [win] * 24 + [SimpleNamespace(is_win=False, lots=1)] * 6
    big = [loss] * 24 + [SimpleNamespace(is_win=True, lots=3)] * 6
    monkeypatch.setattr(HH, "sizes", lambda trips, rows=None: HH.Sizes(Decimal(1), usual, big))
    monkeypatch.setattr(routes_challenge, "trader_today", lambda: TODAY)
    monkeypatch.setattr(routes_rules, "trader_today", lambda: TODAY)


def _hero(page: str) -> str:
    found = re.search(r'<section[^>]*class="[^"]*rx-hero[^"]*".*?</section>', page, re.DOTALL)
    assert found, "no hero"
    return found.group(0)


def _offers(page: str) -> list[str]:
    return re.findall(r'<form[^>]*class="rx-opt-form"[^>]*>.*?</form>', _hero(page), re.DOTALL)


def _rows(engine, model) -> list:
    with make_session(engine) as sess:
        return list(sess.scalars(select(model).order_by(model.id)))


def _tap(client, factor="most_lots", value="1", csrf=None, length="10"):
    data = {"factor": factor, "value": value, "length": length}
    data["csrf_token"] = csrf if csrf is not None else token(client, "/rules")
    return client.post("/challenge/begin", data=data, follow_redirects=False)


def _rule(row) -> tuple:
    return (row.text, row.factor, row.value, row.applies_from, row.applies_to, row.screen)


# ---------- gate 1: the offers ----------


def test_the_hero_offers_his_own_finding_with_its_tag_evidence_and_one_button(
    client, engine, sized
):
    send(client)
    page = client.get("/rules").text
    hero = words(_hero(page))
    assert "Your challenge" in hero and "Take a 10-day challenge." in hero
    assert (
        "Start with one rule from your own trades; you can add up to three. Scope checks them in "
        "every file you upload, day by day: kept, broken, or no trades." in hero
    )
    # The ticket's "Counts only, never a score." is left off: the Rules tab's words guard
    # (test_your_rules) refuses "score" there (decision recorded on the PR).
    assert "score" not in hero.lower()
    for step in ("Pick a rule", "Trade as you do", "Upload; see each day filled"):
        assert step in hero
    offers = _offers(page)
    assert len(offers) == 1
    said = words(offers[0])
    assert said.startswith("From Size Stay at 1 lot")
    assert "Usual 1 lot made money 80 of 100; 3 lots or more, 20 of 100" in said
    assert said.endswith("Start 10 days with this ›")
    assert said.count("Start 10 days with this") == 1
    # the own-rule way stays a link to Set a rule
    own = re.search(r'<a[^>]*href="/rules/set"[^>]*>([^<]*)</a>', _hero(page))
    assert own and words(own.group(1)) == "Or choose your own rule ›"


def test_the_evidence_line_reads_as_home_prints_it(client, engine, sized):
    send(client)
    home = client.get("/").text
    why_home = re.search(r'<span class="hm-fo__why">(.*?)</span>\s*</div>', home, re.DOTALL)
    assert why_home, "Home draws no focus option"
    why_rules = re.search(
        r'<span class="rx-opt__why">(.*?)</span>\s*<span',
        _hero(client.get("/rules").text),
        re.DOTALL,
    )
    assert why_rules
    assert words(why_rules.group(1)) == words(why_home.group(1))


def test_each_offer_is_a_form_that_needs_no_script(client, engine, sized):
    send(client)
    form = _offers(client.get("/rules").text)[0]
    assert re.search(r'<form[^>]*method="post"[^>]*action="/challenge/begin"', form)
    assert re.search(r'name="csrf_token" value="[^"]+"', form)
    assert 'name="factor" value="most_lots"' in form
    assert 'name="value" value="1"' in form
    assert 'name="length" value="10"' in form
    assert re.search(r'<button[^>]*type="submit"', form)
    assert "<script" not in form and "onclick" not in form


# ---------- gate 2: one tap ----------


def test_one_tap_saves_the_rule_as_set_a_rule_would_and_starts_ten_days(client, engine, sized):
    send(client)
    # What Set a rule saves, from the Rules page: the source the tap must match.
    client.post(
        "/rules/set",
        data={
            "factor": "most_lots",
            "value": "1",
            "csrf_token": token(client, "/rules/set?factor=most_lots"),
        },
    )
    (by_set,) = _rows(engine, m.RuleDeclaration)
    expected = _rule(by_set)
    with make_session(engine) as sess:
        sess.execute(delete(m.RuleDeclaration))
        sess.commit()

    r = _tap(client)
    assert r.status_code == 303 and r.headers["location"].startswith("/rules")
    (rule,) = _rows(engine, m.RuleDeclaration)
    assert _rule(rule) == expected
    (ch,) = _rows(engine, m.Challenge)
    assert json.loads(ch.rule_ids) == [rule.id]
    assert ch.length == 10
    assert ch.start_day == FIRST_DAY
    assert ch.ended_at is None
    assert ch.main_exchange == "NSE"


def test_the_challenge_matches_one_started_by_the_challenge_page(client, engine, sized):
    send(client)
    _tap(client)
    (tapped,) = _rows(engine, m.Challenge)
    shape = (tapped.length, tapped.start_day, tapped.main_exchange, tapped.main_sessions)
    with make_session(engine) as sess:
        sess.execute(delete(m.Challenge))
        sess.commit()
    (rule,) = _rows(engine, m.RuleDeclaration)
    client.post(
        "/challenge/start",
        data={"length": "10", "rule": [str(rule.id)], "csrf_token": token(client)},
    )
    (started,) = _rows(engine, m.Challenge)
    assert (
        started.length,
        started.start_day,
        started.main_exchange,
        started.main_sessions,
    ) == shape


def test_the_page_after_the_tap_shows_the_running_challenge(client, engine, sized):
    send(client)
    page = _tap(client)
    after = client.get(page.headers["location"]).text
    hero = _hero(after)
    assert 'data-state="running"' in hero
    assert "Take a 10-day challenge." not in words(hero)
    # the rule it set, by its one name: "At most 1 lot a trade" once 1394 (#551) is on main
    assert "At most 1 lot" in words(hero)


def test_a_rule_already_in_force_is_reused_not_saved_twice(client, engine, sized):
    send(client)
    client.post(
        "/rules/set",
        data={
            "factor": "most_lots",
            "value": "1",
            "csrf_token": token(client, "/rules/set?factor=most_lots"),
        },
    )
    (mine,) = _rows(engine, m.RuleDeclaration)
    _tap(client)
    assert [r.id for r in _rows(engine, m.RuleDeclaration)] == [mine.id]
    (ch,) = _rows(engine, m.Challenge)
    assert json.loads(ch.rule_ids) == [mine.id]


def test_a_paused_rule_is_not_reused(client, engine, sized):
    send(client)
    client.post(
        "/rules/set",
        data={
            "factor": "most_lots",
            "value": "1",
            "csrf_token": token(client, "/rules/set?factor=most_lots"),
        },
    )
    (mine,) = _rows(engine, m.RuleDeclaration)
    client.post(
        "/rules/choice",
        data={"rule": str(mine.id), "choice": "pause", "csrf_token": token(client, "/rules")},
    )
    _tap(client)
    rules = _rows(engine, m.RuleDeclaration)
    assert len(rules) == 2
    (ch,) = _rows(engine, m.Challenge)
    assert json.loads(ch.rule_ids) == [rules[-1].id]


def test_without_the_form_token_nothing_is_saved(client, engine, sized):
    send(client)
    r = _tap(client, csrf="wrong")
    assert r.status_code == 403
    assert _rows(engine, m.RuleDeclaration) == [] and _rows(engine, m.Challenge) == []


def test_a_value_that_is_not_a_choice_is_refused_and_nothing_saved(client, engine, sized):
    send(client)
    for factor, value in (("most_lots", "7"), ("nonsense", "1"), ("most_lots", "")):
        r = _tap(client, factor=factor, value=value)
        assert r.status_code == 400, (factor, value)
    r = _tap(client, length="15")
    assert r.status_code == 400
    assert _rows(engine, m.RuleDeclaration) == [] and _rows(engine, m.Challenge) == []


def test_with_a_challenge_running_a_second_tap_saves_nothing(client, engine, sized):
    send(client)
    _tap(client)
    r = _tap(client, factor="most_trades", value="2")
    assert r.status_code == 409
    assert len(_rows(engine, m.RuleDeclaration)) == 1
    assert len(_rows(engine, m.Challenge)) == 1


# ---------- gate 3: Home's "Make this my focus" ----------


def test_homes_make_this_my_focus_opens_this_start_with_that_option_chosen(client, engine, sized):
    send(client)
    home = client.get("/").text
    focus = re.search(r'<section[^>]*class="card hm-sec hm-focus".*?</section>', home, re.DOTALL)
    assert focus, "Home keeps its focus card"
    links = re.findall(r'<a[^>]*href="([^"]*)"[^>]*>\s*Make this my focus\s*</a>', focus.group(0))
    assert links == ["/rules?focus=most_lots#rx-hero"]
    page = client.get("/rules?focus=most_lots").text
    (offer,) = _offers(page)
    assert 'data-chosen="true"' in offer
    assert re.search(r"<button[^>]*\bautofocus\b", offer)
    # without the ask, nothing is chosen
    assert 'data-chosen="true"' not in _hero(client.get("/rules").text)
    assert "autofocus" not in _hero(client.get("/rules").text)


# ---------- gate 4: no new table ----------


def test_one_tap_writes_one_rule_row_and_one_challenge_row_only(client, engine, sized):
    send(client)
    tables = set(m.Base.metadata.tables)
    _tap(client)
    assert set(m.Base.metadata.tables) == tables
    assert len(_rows(engine, m.RuleDeclaration)) == 1
    assert len(_rows(engine, m.Challenge)) == 1
