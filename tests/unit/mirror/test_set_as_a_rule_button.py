"""TICKET-1227: "Set as a rule" on a fact page is a button that opens Set a rule, nothing chosen.

The gate (founder's yes, 18 Dec 2026, Jira comment 18403):
1. On every fact page that matches a kind of rule he can set, the "Set as a rule" step of the
   five steps is a button. It opens the Set-a-rule screen.
2. The screen opens on its first step, as it is today: every kind of rule shown alike, none
   marked, no value chosen.
3. The list of facts that carry the button is fixed in code and asserted by a test. A rule set
   this way counts only trades opened after it, as today.

Since TICKET-1235 the five marks sit inside the page's one info panel; comment 18346 on the
ticket says the button then "stays on the page on its own", so it is looked for outside it.

TICKET-1349 narrows gate 2 (its comment 18839, founder, 20 Dec 2026): the button opens Set a rule
on the page's own matching kind first (the pairs below, by_hand), still with no value chosen, and
every other kind alike after it; a rule saved from it keeps the fact it was set from.

Sources independent of the code: the five page titles are typed from the ticket's description
("Proposed list of facts that carry the button"); the button's words from 1250's signed D9 text.
"""

from __future__ import annotations

import re

from sqlalchemy import select

from services.production.api import findings as F
from services.production.api import scope_map as SM
from services.production.api.routes_consent import trader_today
from services.production.db import models as m
from services.production.db.session import make_session
from services.production.rules import chips
from tests.helpers import worlds
from tests.helpers.openers import split
from tests.helpers.read_again import words

# Typed from the ticket's description, approved with the gate on 18 Dec (comment 18403).
TICKET_TITLES = {
    "Your busiest day",
    "The clock",
    "After two straight losses",
    "Your size after a loss",
    "Your worst trading days",
}
# The button's words: comment 18346 asks for one set of words for this button and the hero
# screens' (1250); those were signed for D9 on 1250 (comment 18823) as "Set this as my rule".
LABEL = "Set this as my rule"
SET_A_RULE = "/rules/set"

TO_SET_A_RULE = re.compile(r'<a class="([^"]*)" href="(/rules/set[^"]*)">([^<]*)</a>')


def listed() -> set[str]:
    return set(getattr(F, "SETS_A_RULE", ()))


def _key_of(title: str) -> str:
    (key,) = [k for k, fact in SM.FACTS.items() if fact.title == title]
    return key


TICKET_KEYS = {_key_of(t) for t in TICKET_TITLES}


def outside_the_panel(page: str) -> str:
    """The page outside every "How it's worked ›" opener (they hold what its notes panel held)."""
    main = page.split("<main", 1)[1]
    return split(main)[1]


def links_to_set_a_rule(page: str) -> list[tuple[str, str, str]]:
    return TO_SET_A_RULE.findall(page.split("<main", 1)[1])


def fact_page(client, key: str) -> str:
    r = client.get(f"/mirror/fact/{key}")
    assert r.status_code == 200, (key, r.status_code)
    return r.text


def the_button(client, key: str) -> tuple[str, str, str]:
    """The one link to Set a rule on a fact page, outside its info panel: (classes, href, label)."""
    shown = TO_SET_A_RULE.findall(outside_the_panel(fact_page(client, key)))
    assert len(shown) == 1, (key, shown)
    return shown[0]


# Gate 3, first sentence: the list is fixed in code, and it is the ticket's list.
def test_the_list_of_facts_is_fixed_in_code_and_is_the_tickets():
    assert listed() == TICKET_KEYS, f"findings.SETS_A_RULE is {sorted(listed())}"


def test_every_listed_fact_matches_a_kind_of_rule_he_can_set():
    # Each of the five has a chip row on Set a rule that it is about (chips.FACTORS); the pairs
    # are read off the two lists by hand, not from any code that joins them.
    by_hand = {
        "busiest": "most_trades",
        "clock": "last_hour",
        "down": "losses_in_a_row",
        "size": "most_lots",
        "worst-days": "day_down",
    }
    assert set(by_hand) == TICKET_KEYS
    assert set(by_hand.values()) <= set(chips.FACTORS)


# Gate 1: on each of them the step is a button, on the page on its own, to Set a rule.
def test_each_listed_fact_page_carries_the_button_outside_the_info_panel(client):
    for key in sorted(TICKET_KEYS):
        classes, href, label = the_button(client, key)
        assert "btn" in classes.split(), (key, classes)
        assert href == f"{SET_A_RULE}?fact={key}", (key, href)  # 1349: the page's own kind
        assert label.strip() == LABEL, (key, label)


def test_no_other_fact_page_carries_it(client):
    for key in sorted(set(SM.FACTS) - TICKET_KEYS):
        assert links_to_set_a_rule(fact_page(client, key)) == [], key


# Gate 2: the button opens the first step, nothing chosen for him.
def test_the_button_opens_set_a_rule_on_its_own_kind_with_no_value_chosen(client):
    by_hand = {
        "busiest": "most_trades",
        "clock": "last_hour",
        "down": "losses_in_a_row",
        "size": "most_lots",
        "worst-days": "day_down",
    }
    for key in sorted(TICKET_KEYS):
        (_classes, href, _label) = the_button(client, key)
        assert "factor=" not in href and "value=" not in href and "#" not in href, (key, href)
        r = client.get(href)
        assert r.status_code == 200
        main = r.text.split("<main", 1)[1]
        own = re.findall(r'<input type="hidden" name="factor" value="([\w_]+)">', main)
        assert own == [by_hand[key]], (key, own)
        kinds = re.findall(r'<a class="([^"]+)" href="/rules/set\?factor=([\w_]+)[^"]*">', main)
        assert [k for _c, k in kinds] == [k for k in chips.FACTORS if k != by_hand[key]]
        assert len({c for c, _k in kinds}) == 1, "every other kind shown alike"
        for mark in ("checked", "selected", 'aria-pressed="true"', "btn--primary"):
            assert mark not in main, mark


# Gate 3, second sentence: a rule set this way counts only trades opened after it.
def test_a_rule_set_from_the_button_counts_only_later_trades(client, engine):
    (_c, href, _l) = the_button(client, "busiest")
    kind = client.get(href).text
    token = re.search(r'name="csrf_token"\s+value="([^"]+)"', kind).group(1)
    r = client.post(
        SET_A_RULE,
        data={"factor": "most_trades", "value": "3", "fact": "busiest", "csrf_token": token},
        follow_redirects=False,
    )
    assert r.status_code == 303
    with make_session(engine) as sess:
        (rule,) = sess.scalars(select(m.RuleDeclaration)).all()
    # 1349: it keeps the fact page it was set from
    assert (rule.factor, rule.value, rule.screen) == ("most_trades", 3, "fact:busiest")
    assert rule.applies_from == trader_today().isoformat()  # dated the day he tapped
    assert rule.applies_to is None  # a standing rule, from that day on
    # Every trade in the 40-trip contract fixture was opened before today, so none is counted.
    said = words(client.get("/rules").text)
    assert "At most 3 trades in a day" in said
    assert "0 trades counted" in said, said


# Negative space: no kind or value said for him, and nothing on the sample's pages.
def test_the_button_never_names_a_kind_or_a_value(client):
    for key in sorted(TICKET_KEYS):
        for _c, href, label in links_to_set_a_rule(fact_page(client, key)):
            assert "factor=" not in href and "value=" not in href, (key, href)
            assert label.strip() == LABEL, (key, label)
            for f in chips.FACTORS.values():
                assert f.label not in label, (key, f.label)


def test_the_sample_pages_carry_no_button(engine):
    visitor = worlds.signed_out()
    for key in sorted(SM.FACTS):
        r = visitor.get(f"/sample/fact/{key}", follow_redirects=False)
        assert r.status_code == 200, key
        assert links_to_set_a_rule(r.text) == [], key
