"""TICKET-1250: "Set this as my rule" at the end of a hero screen. He sets it, it is dated, and
Scope counts it from that day.

The gate (accepted as written by the founder, comment 18810, 20 Dec 2026):
1. Each hero screen ends on one button, "Set this as my rule". It opens the Set-a-rule screen on
   its first step, as it is today: every kind of rule shown alike, none marked, no value chosen.
2. When he saves a rule from there, the rule is dated at the tap, he is returned to the hero
   screen, and the screen says in one line that Scope counts it from today.
3. From then on the hero screen lists, under its numbers, the rules he has set and each one's
   count so far, in the Rules page's own words ("Kept on k of n trades", or "Not enough trades
   yet").
4. A rule set this way is the same record as one set from the Rules page. It governs only trades
   opened after it, and no page says what it would have done on earlier trades.

Comment 18810: the button never opens at a kind of rule (ruling 1 of 15 Dec).

TICKET-1349 narrows gates 1, 3 and 4 (its ruling (b), founder, 20 Dec 2026: "the kind follows the
screen"; "every kind alike and none chosen" now holds for the values only). The button opens Set
a rule on the screen's own kinds, each with its chips and none chosen, the rest alike under
"Other kinds"; the rule keeps the screen's key in place of "standing"; and the screen lists first
the rules set from it, with the others as one line. The tests below say where they follow 1349.

The record is the contract fixture (tests/fixtures/mirror_contract/main.json, made up): 40
WIDGETOIL option trades, 1 to 10 Sep 2026, each opened before today. Trades a day, counted by
hand from the JSON's trading_day:

    01 Sep 3 · 02 Sep 6 · 03 Sep 4 · 04 Sep 5 · 07 Sep 8 · 08 Sep 4 · 09 Sep 6 · 10 Sep 4  = 40

"At most 5 trades in a day", dated before the first trade, governs all 40. The 6th trade of a
day and later break it: 02 Sep 1, 07 Sep 3, 09 Sep 1 = 5 broken, so it is kept on 35 of 40.
40 is past the 30 the Rules page waits for, so it says "Kept on 35 of 40 trades."
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from html import unescape
from urllib.parse import parse_qs, urlsplit

import pytest
from sqlalchemy import select

from services.production.api import scope_map as SM
from services.production.api.routes_consent import trader_today
from services.production.db import models as m
from services.production.db.session import make_session
from services.production.rules import chips
from tests.helpers.upload import CSRF

BUTTON = "Set this as my rule"  # gate 1's words
SAVED_LINE = "Rule set. Scope counts it from today."  # gate 2's line, pending D9
HEROES = [SM.hero_href(h.key) for h in SM.HEROES]
CLOCK = "/scope/hero/clock"
NEVER = ("would have", "could have", "saved you", "cost you", "you'd have", "you would")


def text(html: str) -> str:
    said = re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", " ", html))).strip()
    return re.sub(r" ([,.:])", r"\1", said)


def section(html: str, marker: str) -> str:
    """The element that opens at `marker` (an attribute), up to its matching close tag."""
    at = html.index(marker)
    start = html.rindex("<", 0, at)
    tag = re.match(r"<(\w+)", html[start:]).group(1)
    depth = 0
    for mt in re.finditer(rf"<(/?){tag}\b[^>]*>", html[start:]):
        depth += -1 if mt.group(1) else 1
        if depth == 0:
            return html[start : start + mt.end()]
    raise AssertionError(marker)


def main(html: str) -> str:
    return html.split("<main", 1)[1].split("</main>", 1)[0]


def rule_place(client, hero: str = CLOCK, query: str = "") -> str:
    r = client.get(hero + query)
    assert r.status_code == 200, (hero, r.status_code)
    return section(r.text, 'data-hero-part="rule"')


def the_button(part: str) -> tuple[str, str, str]:
    """The rule place's one control: (classes, href, label)."""
    found = re.findall(r'<a class="([^"]*)" href="([^"]*)">([^<]*)</a>', part)
    buttons = [f for f in found if "btn" in f[0].split()]
    assert len(buttons) == 1, buttons
    classes, href, label = buttons[0]
    return classes, unescape(href), label.strip()


def rules(engine) -> list[m.RuleDeclaration]:
    with make_session(engine) as sess:
        return list(sess.scalars(select(m.RuleDeclaration).order_by(m.RuleDeclaration.id)))


def save_from(client, hero: str, factor: str, value: str):
    """The walk: the hero screen's button, the kind of rule (one of the screen's own opens with
    its chips, 1349; any other is one tap under "Other kinds"), then the value."""
    _c, href, _l = the_button(rule_place(client, hero))
    first = client.get(href).text
    own = f'name="factor" value="{factor}"'
    if own in first:
        form_page = first[first.rindex("<form", 0, first.index(own)) :]
    else:
        kind = re.search(rf'href="([^"]*factor={factor}[^"]*)"', first).group(1)
        form_page = client.get(unescape(kind)).text
    form = form_page[form_page.index('<form method="post" action="/rules/set"') :]
    form = form[: form.index("</form>")]
    hidden = dict(re.findall(r'<input type="hidden" name="(\w+)" value="([^"]*)">', form))
    hidden = {k: unescape(v) for k, v in hidden.items()}
    assert hidden["factor"] == factor
    return client.post("/rules/set", data={**hidden, "value": value}, follow_redirects=False)


def add_rule(engine, factor: str, value: int, declared: datetime, screen: str = "standing") -> None:
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader)).one()
        sess.add(
            m.RuleDeclaration(
                trader_id=trader.id,
                text=chips.FACTORS[factor].words(value),
                declared_at=declared,
                factor=factor,
                value=value,
                applies_from=declared.date().isoformat(),
                applies_to=None,
                screen=screen,
            )
        )
        sess.commit()


# ---------- gate 1: one button, to the first step, nothing chosen ----------


def test_each_hero_screen_ends_on_the_one_button(client):
    assert HEROES, "the hero screens declared in scope_map"
    for hero in HEROES:
        page = client.get(hero).text
        part = section(page, 'data-hero-part="rule"')
        classes, href, label = the_button(part)
        assert label == BUTTON, (hero, label)
        assert "disabled" not in part, hero
        assert urlsplit(href).path == "/rules/set", (hero, href)
        # the screen ends on it: nothing in the rule place after it, and nothing after the place
        assert text(part).endswith(BUTTON), (hero, text(part)[-80:])
        body = main(page)
        after = body[body.index('data-hero-part="rule"') :]
        last = re.findall(r"<a [^>]*>", body)[-1]
        assert 'class="btn' in last and "/rules/set" in last, (hero, last)
        assert "<button" not in after and "<form" not in after, hero


def test_the_button_never_opens_at_a_kind_of_rule_or_a_value(client):
    for hero in HEROES:
        _c, href, _l = the_button(rule_place(client, hero))
        query = parse_qs(urlsplit(href).query)
        assert "factor" not in query and "value" not in query, (hero, href)
        assert "#" not in href, (hero, href)
        part = text(rule_place(client, hero))
        for f in chips.FACTORS.values():
            assert f.label not in part.replace(BUTTON, ""), (hero, f.label)


def test_it_opens_set_a_rule_with_every_kind_there_and_no_value_chosen(client):
    # 1349 narrows "as it is today": the screen's own kinds open first with their chips (its own
    # test pins which); every kind is still there, once, and no value is chosen for him.
    plain = main(client.get("/rules/set").text)
    kinds = re.findall(r'<a class="([^"]+)" href="/rules/set\?factor=([\w_]+)[^"]*">', plain)
    assert [k for _c, k in kinds] == list(chips.FACTORS), "the Rules page's way in, as it was"
    for hero in HEROES:
        _c, href, _l = the_button(rule_place(client, hero))
        r = client.get(href)
        assert r.status_code == 200, href
        opened = main(r.text)
        own = re.findall(r'<input type="hidden" name="factor" value="([\w_]+)">', opened)
        rest = re.findall(r'<a class="([^"]+)" href="/rules/set\?factor=([\w_]+)[^"]*">', opened)
        assert sorted(own + [k for _c, k in rest]) == sorted(chips.FACTORS), hero
        assert len({c for c, _k in rest}) == 1, "every other kind shown alike"
        for mark in ("checked", "selected", 'aria-pressed="true"'):
            assert mark not in opened, mark


# ---------- gate 2: dated at the tap, back to the hero screen, one line ----------


def test_saving_dates_it_at_the_tap_and_returns_him_to_the_hero_screen(client, engine):
    for hero in HEROES:
        before = datetime.now(UTC)
        r = save_from(client, hero, "most_trades", "5")
        after = datetime.now(UTC)
        assert r.status_code == 303, r.text
        assert urlsplit(r.headers["location"]).path == hero, r.headers["location"]
        rule = rules(engine)[-1]
        declared = rule.declared_at.replace(tzinfo=rule.declared_at.tzinfo or UTC)
        assert before <= declared <= after
        assert rule.applies_from == trader_today().isoformat()
        back = client.get(r.headers["location"])
        assert back.status_code == 200
        assert text(main(back.text)).count(SAVED_LINE) == 1, hero


def test_the_line_is_said_only_after_a_save(client, engine):
    assert SAVED_LINE not in text(client.get(CLOCK).text)
    # the address alone, with no rule set today, says nothing
    assert SAVED_LINE not in text(client.get(CLOCK + "?rule=set").text)
    add_rule(engine, "most_trades", 5, datetime(2026, 8, 31, tzinfo=UTC))
    assert SAVED_LINE not in text(client.get(CLOCK + "?rule=set").text)


# ---------- gate 3: his rules and their counts, in the Rules page's words ----------


@pytest.mark.parametrize("key", [h.key for h in SM.HEROES])
def test_the_hero_screen_lists_his_rules_in_the_rules_pages_own_words(client, engine, key):
    # 1349: the screen lists the rules set from it (the rule keeps the screen's key)
    add_rule(engine, "most_trades", 5, datetime(2026, 8, 31, tzinfo=UTC), key)
    said_rules = text(main(client.get("/rules").text))
    assert "Kept on 35 of 40 trades." in said_rules  # by hand, in the docstring
    for hero in [SM.hero_href(key)]:
        page = client.get(hero).text
        part = text(section(page, 'data-hero-part="rule"'))
        assert "At most 5 trades in a day" in part
        assert "Kept on 35 of 40 trades." in part
        # After the numbers to remember, or after the last block on a screen with none
        # (wins and losses ends on its own Numbers to carry card).
        last = (
            'data-hero-part="remember"'
            if 'data-hero-part="remember"' in page
            else "data-hero-block="
        )
        assert page.rindex(last) < page.index('data-hero-part="rule"'), hero


def test_a_rule_set_from_the_hero_screen_says_not_enough_trades_yet(client, engine):
    save_from(client, CLOCK, "most_lots", "2")
    part = text(rule_place(client))
    assert "At most 2 lots a trade" in part
    assert "Not enough trades yet: 0 of 30." in part
    assert "Not enough trades yet: 0 of 30." in text(main(client.get("/rules").text))


def test_with_no_rule_the_place_lists_none(client):
    part = text(rule_place(client))
    assert "Rules you set" not in part and "Kept on" not in part and "Not enough" not in part


# ---------- gate 4: the same record; only later trades; never what it would have done ----------


def test_a_rule_set_this_way_is_the_same_record_as_one_set_from_the_rules_page(client, engine):
    save_from(client, CLOCK, "most_trades", "4")
    form = client.get("/rules/set?factor=most_trades").text
    token = CSRF.search(form).group(1)
    r = client.post(
        "/rules/set",
        data={"factor": "most_trades", "value": "4", "csrf_token": token},
        follow_redirects=False,
    )
    assert r.headers["location"] == "/rules"  # from the Rules page it still goes back there
    hero_row, rules_row = rules(engine)

    def record(row):
        return (
            row.trader_id,
            row.text,
            row.factor,
            row.value,
            row.applies_from,
            row.applies_to,
            row.screen,
        )

    # the same record but for where it was set (1349): the screen's key, or "standing"
    assert record(hero_row)[:-1] == record(rules_row)[:-1]
    assert (hero_row.screen, rules_row.screen) == ("clock", "standing")
    assert hero_row.applies_to is None


def test_it_governs_only_later_trades_and_says_nothing_of_earlier_ones(client, engine):
    save_from(client, CLOCK, "most_trades", "1")
    # every trade in the fixture was opened before today, so it governs none of them
    for page in (client.get(CLOCK + "?rule=set").text, client.get("/rules").text):
        said = text(main(page))
        assert "At most 1 trade in a day" in said
        assert "Not enough trades yet: 0 of 30." in said
        assert "Kept on" not in said
        for phrase in NEVER:
            assert phrase not in said.lower(), phrase


# ---------- negative space: where it can send him back to ----------


def test_only_a_hero_screen_is_gone_back_to(client, engine):
    form = client.get("/rules/set?factor=most_trades").text
    token = CSRF.search(form).group(1)
    for back in ("https://example.com/x", "//example.com", "/rules/today", "/scope/hero/nope"):
        r = client.post(
            "/rules/set",
            data={"factor": "most_trades", "value": "3", "csrf_token": token, "back": back},
            follow_redirects=False,
        )
        assert r.status_code == 303
        assert r.headers["location"] == "/rules", back
        page = client.get("/rules/set", params={"back": back}).text
        assert "example.com" not in page and "nope" not in page, back
