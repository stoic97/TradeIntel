"""TICKET-1396: the Rules tab as one story (epic 1395).

Gate (from the ticket, numbered as it numbers them):
1. ``/rules`` opens with the broker as one line (Home's top-row line; the big account chip not
   drawn), "Your rules", then Home's blue hero holding the challenge in its state. With no rule,
   the first rule offer and its "Start 10 days with this" are on the first screen; with a
   challenge running, "Day N of 10", its tally and tomorrow's rule are.
2. Desktop is Home's wide page (``hs-body``, Home's white cards); "Does keeping it pay?" and
   "Your rules" side by side, sharing one top and one bottom (comment 19016).
3. With no rule saved, only the hero and the quiet links show. With a rule: "Does keeping it
   pay?" and "Your rules": each rule's one name, "{k} of {n} days you traded, kept", Keep it /
   Change it / Pause it (the ``/rules/choice`` forms), "since {date}". No day strip and no
   after-the-line figure on the card.
4. Quiet links at the foot: "Before the session: today's limits ›" (/rules/today), "Rule
   adherence in full ›" (/rules/kept), and "Before a trade ›" only while he has no note.
5. Today's sections this replaces are gone from the tab and kept as their own pages where they
   have one; every route still answers.

The record is tests.helpers.read_again.FILE (made up): six NIFTY option trades, two a day on
Tue 02, Wed 03 and Thu 04 Jan 2024. Every count below is worked by hand from that file.
"""

from __future__ import annotations

import json
import re
from datetime import UTC, date, datetime

from sqlalchemy import select

from services.production.api import routes_challenge, routes_rules
from services.production.db import models as m
from services.production.db.session import make_session
from tests.helpers.read_again import send
from tests.helpers.read_again import words as _words


def words(page: str) -> str:
    return re.sub(r"\s+", " ", _words(page).replace(" .", ".")).strip()


def _add(engine, kind: str, value: int, text: str = "x") -> int:
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader)).one()
        row = m.RuleDeclaration(
            trader_id=trader.id,
            text=text,
            declared_at=datetime(2023, 12, 31, tzinfo=UTC),
            factor=kind,
            value=value,
            applies_from="2024-01-01",
            applies_to=None,
            screen="standing",
        )
        sess.add(row)
        sess.commit()
        return row.id


def _challenge(engine, rule_id: int, start: str = "2024-01-01") -> None:
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader)).one()
        cal = routes_challenge._Calendar.at_start(sess, trader)
        sess.add(
            m.Challenge(
                trader_id=trader.id,
                rule_ids=json.dumps([rule_id]),
                length=10,
                start_day=start,
                started_at=datetime(2023, 12, 31, tzinfo=UTC),
                main_exchange=cal.exchange,
                main_sessions=cal.stored_sessions,
            )
        )
        sess.commit()


def _note(engine) -> None:
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader)).one()
        sess.add(
            m.PreTradeNote(
                trader_id=trader.id,
                book="NIFTY options",
                reason="My setup",
                entered_at=datetime(2024, 1, 4, 3, 55, tzinfo=UTC),
            )
        )
        sess.commit()


def _hero(page: str) -> str:
    found = re.search(r'<section[^>]*class="[^"]*rx-hero[^"]*".*?</section>', page, re.DOTALL)
    assert found, "no hero"
    return found.group(0)


def _block(page: str, name: str) -> str | None:
    found = re.search(rf'<section[^>]*data-block="{name}"[^>]*>.*?</section>', page, re.DOTALL)
    return found.group(0) if found else None


def _links(page: str) -> dict[str, str]:
    nav = re.search(r'<nav[^>]*class="[^"]*rx-more[^"]*".*?</nav>', page, re.DOTALL)
    assert nav, "no quiet links"
    return {
        words(text): href
        for href, text in re.findall(r'<a[^>]*href="([^"]*)"[^>]*>(.*?)</a>', nav.group(0))
    }


# ---------- gate 1: the top, and the hero's state ----------


def test_the_tab_opens_with_the_broker_line_then_your_rules_then_the_hero(client, engine):
    send(client)
    page = client.get("/rules").text
    assert 'class="hs-body' in page or "hs-body" in re.search(r"<main[^>]*>", page).group(0)
    assert "account-chip" not in re.search(r"<main.*", page, re.DOTALL).group(0).split("rx-hero")[0]
    top = page.index("rx-line")
    title = page.index(">Your rules</h1>")
    hero = page.index("rx-hero")
    assert top < title < hero
    line = re.search(r'<p class="[^"]*rx-line[^"]*".*?</p>', page, re.DOTALL).group(0)
    assert 'href="/connect"' in line and "Upload new trades" in words(line)
    said = words(page)
    assert "Up to three rules, for 10 or 20 trading days. Your file checks every day." in said


def test_with_no_rule_the_hero_offers_a_rule_and_the_start(client, engine):
    send(client)
    hero = words(_hero(client.get("/rules").text))
    assert "Your challenge" in hero
    assert "Take a 10-day challenge." in hero
    # A record with no finding to offer still has its way in: his own rule.
    assert "Start 10 days with this ›" in hero or "Choose your own rule" in hero
    assert "Or choose your own rule ›" in hero or "Set a rule ›" in hero


def test_with_a_challenge_running_the_hero_says_its_day_tally_and_tomorrow(client, engine):
    send(client)
    rid = _add(engine, "most_trades", 1)
    _challenge(engine, rid)
    hero = words(_hero(client.get("/rules").text))
    # From Mon 01 Jan 2024 his file runs to Thu 04 Jan: four trading days in a file.
    # 01 Jan: no trades. 02, 03, 04 Jan: two trades each, so "at most 1" broke each day.
    assert "Day 4 of 10" in hero
    assert "0 kept" in hero and "3 broken" in hero and "1 no trades" in hero
    assert "Next trading day" in hero
    assert "At most 1 trade in a day" in hero
    assert "Take a 10-day challenge." not in hero


# ---------- gate 3: no empty cards; the rule card ----------


def test_with_no_rule_only_the_hero_and_the_quiet_links(client, engine):
    send(client)
    page = client.get("/rules").text
    assert _block(page, "pay") is None
    assert _block(page, "rules") is None
    assert "Does keeping it pay?" not in page
    _links(page)


def test_with_a_rule_both_cards_side_by_side_in_one_row(client, engine):
    send(client)
    _add(engine, "most_trades", 2)
    page = client.get("/rules").text
    row = page.index('data-block="row"')
    pay, rules = _block(page, "pay"), _block(page, "rules")
    assert pay and rules
    assert row < page.index(pay) < page.index(rules)
    # the two cards are the row's only children: the row closes straight after "Your rules"
    assert re.match(r"\s*</div>", page[page.index(rules) + len(rules) :])
    assert "Does keeping it pay?" in words(pay) and "Your rules" in words(rules)


def test_the_rule_card_says_its_name_days_kept_choices_and_since(client, engine):
    send(client)
    rid = _add(engine, "most_trades", 2, text="saved words")
    card = _block(client.get("/rules").text, "rules")
    assert card
    said = words(card)
    # Two trades a day on 02, 03 and 04 Jan: at most 2 kept on each of the 3 days he traded.
    assert "At most 2 trades in a day" in said
    assert "saved words" not in said
    assert "3 of 3 days you traded, kept" in said
    assert "since 01 Jan 2024" in said
    assert re.search(r'<form[^>]*action="/rules/choice"', card)
    assert f'name="rule" value="{rid}"' in card
    assert 'value="keep"' in card and 'value="pause"' in card
    assert "Keep it" in said and "Pause it" in said
    assert 'href="/rules/set?factor=most_trades"' in card and "Change it" in said


def test_the_rule_card_draws_no_strip_and_no_after_the_line_figure(client, engine):
    send(client)
    _add(engine, "most_trades", 1)
    card = _block(client.get("/rules").text, "rules")
    assert "day-strip" not in card
    assert "After the line" not in words(card) and "after the line" not in words(card)
    assert "₹" not in words(card)


# ---------- gate 4: the quiet links ----------


def test_the_quiet_links_at_the_foot(client, engine):
    send(client)
    links = _links(client.get("/rules").text)
    assert links["Before the session: today's limits ›"] == "/rules/today"
    assert links["Rule adherence in full ›"] == "/rules/kept"
    assert links["Before a trade ›"] == "/rules/click"


def test_before_a_trade_leaves_the_quiet_links_once_he_has_a_note(client, engine):
    send(client)
    _note(engine)
    page = client.get("/rules").text
    assert "Before a trade ›" not in _links(page)
    notes = _block(page, "notes")
    assert notes and "NIFTY options" in words(notes) and "My setup" in words(notes)


# ---------- gate 5: what this replaces ----------


def test_the_replaced_sections_are_gone_from_the_tab(client, engine):
    send(client)
    _add(engine, "most_trades", 1)
    page = client.get("/rules").text
    said = words(page)
    for gone in (
        'data-section="month"',
        'data-section="today"',
        'data-section="across"',
        'data-section="challenge"',
        'data-section="click"',
        'data-section="told"',
    ):
        assert gone not in page, gone
    for gone in ("Across your rules", "What you told us", "Before a click"):
        assert gone not in said, gone


def test_a_paused_rule_is_listed_under_the_folded_earlier_rules(client, engine, monkeypatch):
    """Decided 23 Dec on #552: a rule he paused or changed never drops out of sight. "Earlier
    rules" stays, folded, at the foot of the tab, after the quiet links."""
    send(client)
    rid = _add(engine, "most_trades", 1)
    _add(engine, "most_lots", 2)  # a rule of another kind, still in force
    monkeypatch.setattr(routes_rules, "trader_today", lambda: date(2024, 1, 3))
    token = re.search(r'name="csrf_token" value="([^"]+)"', client.get("/rules").text).group(1)
    client.post("/rules/choice", data={"rule": str(rid), "choice": "pause", "csrf_token": token})
    page = client.get("/rules").text
    earlier = _block(page, "earlier")
    assert earlier, "no folded Earlier rules"
    assert re.search(r"<details>\s*<summary[^>]*>Earlier rules</summary>", earlier)
    said = words(earlier)
    # set 01 Jan 2024, paused on 03 Jan: it counted from the one to the other
    assert "At most 1 trade in a day" in said
    assert "Counted from 01 Jan 2024 to 03 Jan 2024" in said
    assert page.index("rx-more") < page.index('data-block="earlier"')
    # the rule still in force is a row of "Your rules", not an earlier one
    assert "At most 2 lots a trade" in words(_block(page, "rules"))
    assert "At most 2 lots a trade" not in said


def test_with_no_earlier_rule_nothing_is_folded(client, engine):
    send(client)
    _add(engine, "most_trades", 1)
    assert _block(client.get("/rules").text, "earlier") is None


def test_every_route_still_answers(client, engine, monkeypatch):
    send(client)
    rid = _add(engine, "most_trades", 1)
    monkeypatch.setattr(routes_rules, "trader_today", lambda: date(2024, 1, 5))
    for path in (
        "/rules",
        "/rules?day=2024-01-03",
        "/rules/today",
        "/rules/kept",
        "/rules/click",
        "/rules/set",
        f"/rules/trades?rule={rid}&which=after",
        f"/rules/trades?rule={rid}&which=kept",
        "/challenge",
    ):
        assert client.get(path).status_code == 200, path


def test_homes_link_to_a_day_still_opens_that_day(client, engine):
    """Home's rules line opens /rules?day=<day>#day: the day is drawn when it is asked for."""
    send(client)
    _add(engine, "most_trades", 1)
    page = client.get("/rules?day=2024-01-03").text
    day = re.search(r'<section[^>]*id="day".*?</section>', page, re.DOTALL)
    assert day, "the asked-for day is not drawn"
    assert "At most 1 trade in a day" in words(day.group(0))
    assert 'id="day"' not in client.get("/rules").text


# ---------- a card head's link is a 44 px tap on a phone ----------


def _rules_css() -> str:
    from pathlib import Path

    css = Path("services/production/api/static/css/pages/rules.css").read_text(encoding="utf-8")
    return re.sub(r"/\*.*?\*/", "", css, flags=re.DOTALL)


def test_a_card_heads_link_is_a_44px_tap_below_desktop_and_keeps_its_size():
    """A card head's link ("Set a rule ›", "In full ›", "Add one ›") is a tap of the repo's
    44 px (--tap-min, app.css) up to 1023px, as .figure-link--tap does it: the padding that
    makes the tap is taken back by a margin of the same size, so the head, and the cards' shared
    top and bottom from 1024px, do not move. From 1024px the rule does not apply at all."""
    css = _rules_css()
    block = re.search(r"@media \(max-width: 1023px\) \{(.*?)\n\}", css, re.DOTALL)
    assert block, "no rules for below desktop"
    rule = re.search(r"\.rx-head \.link \{([^}]*)\}", block.group(1))
    assert rule, "the card head's link has no tap rule below desktop"
    body = rule.group(1)
    assert re.search(r"min-height:\s*var\(--tap-min\)", body)
    pad = re.search(r"padding:\s*(\d+)px 0", body)
    margin = re.search(r"margin:\s*-(\d+)px 0", body)
    assert pad and margin and pad.group(1) == margin.group(1), body
    outside = css.replace(block.group(0), "")
    assert not re.search(r"\.rx-head \.link\s*\{[^}]*min-height", outside)


def test_every_card_head_link_on_the_tab_carries_the_link_class():
    """The tap rule reaches each card head's link only through class "link"."""
    from pathlib import Path

    for path in sorted(Path("services/production/api/templates/rules").glob("*.html")):
        for head in re.findall(r'<div class="rx-head">.*?</div>', path.read_text(), re.DOTALL):
            for a in re.findall(r"<a\b[^>]*>", head):
                assert 'class="link"' in a, (path.name, a)
