"""TICKET-1349: "Set this as my rule" opens this screen's kinds of rule, remembers the screen, and
shows how that rule is going; "Does this match your trading?" is asked again on each new upload
and can be changed.

The gate (lines 1-7; comment 18833 moves lines 8-14 to another ticket):
1. "Set this as my rule" on a hero screen opens Set a rule on that screen's own kinds of rule,
   with no value chosen. The map: Clock -> Hour; Decisions (after a loss) -> What would make me
   stop, Today's limit; Behaviour -> Most trades, Size; Where your money went and Wins and
   losses -> Today's limit, Most trades. Every other kind sits under one "Other kinds" line, all
   alike. The chips' values stay as they are, none ranked or chosen.
   Comment 18839: the "Set as a rule" button on the five fact pages opens Set a rule on its own
   matching kind, with no value chosen, the same behaviour everywhere.
2. A rule saved from a hero screen records that screen's key (RuleDeclaration.screen); a rule set
   from the Rules page stays "standing".
3. Back on the screen, the rule place shows first the rule he set from this screen, in the Rules
   page's own words: set on, counted from, and how it is going (kept). His other rules are one
   line, "Your other rules (n) ›", which opens /rules. Before any rule exists from this screen,
   the place is just the button.
4. "Does this match your trading?" is asked once per screen per upload. A new upload asks again;
   the same file read again does not. The earlier answers are kept.
5. After answering, one quiet "Change" link changes the latest answer on this upload. The latest
   answer stands, and each change is kept with its time.
6. Rules stay trader level: the screen's book filter does not narrow a rule. Feedback stays per
   trader, per screen, per upload.
7. Nothing on the sample writes. The sample keeps the button inactive and asks nothing.

Sources independent of the code: the kinds' names in KINDS are typed from gate line 1; the fact
pages' kinds are the pairs TICKET-1227's own test reads off by hand (tests/unit/mirror/
test_set_as_a_rule_button.py, by_hand), each the subject of its page.

The record is the contract fixture (tests/fixtures/mirror_contract/main.json, made up): 40
WIDGETOIL option trades, 1 to 10 Sep 2026. Trades a day, counted by hand from its trading_day:
01 Sep 3 · 02 Sep 6 · 03 Sep 4 · 04 Sep 5 · 07 Sep 8 · 08 Sep 4 · 09 Sep 6 · 10 Sep 4 = 40.
"At most 5 trades in a day", dated before the first trade, is broken by the 6th trade of a day
and later: 02 Sep 1, 07 Sep 3, 09 Sep 1 = 5, so it is kept on 35 of 40 trades.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from html import unescape
from urllib.parse import parse_qs, urlsplit

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from sqlalchemy import func, select

from services.production.api import scope_map as SM
from services.production.db import models as m
from services.production.db.session import (
    ALEMBIC_INI,
    make_engine,
    make_session,
    run_migrations,
)
from services.production.rules import chips
from tests.helpers import worlds
from tests.helpers.upload import CSRF

# Gate line 1, typed from the ticket: each hero screen's own kinds, by their names on the chips.
# 1366 adds "No trades in the first N minutes" to the clock's own kinds: the hero's rule place
# where the clock's finding (the first 30 minutes) is shown, as its build line says; before a value
# is chosen it reads "…" for the value (the founder's ruling on that PR).
KINDS = {
    "clock": ["Hour", "No trades in the first … minutes"],
    "after-loss": ["What would make me stop", "Today's limit"],
    "behaviour": ["Most trades", "Size"],
    "money": ["Today's limit", "Most trades"],
    "wins-and-losses": ["Today's limit", "Most trades"],
}
# Comment 18839, with 1227's own pairs (its test's by_hand): each fact page's matching kind.
FACT_KINDS = {
    "busiest": ["Most trades"],
    "clock": ["Hour"],
    "down": ["What would make me stop"],
    "size": ["Size"],
    "worst-days": ["Today's limit"],
}
OTHER_KINDS = "Other kinds"  # gate 1's line, pending D9
OTHERS_LINE = "Your other rules ({n}) ›"  # gate 3's line, pending D9
CHANGE = "Change"  # gate 5's link, pending D9
BUTTON = "Set this as my rule"
CLOCK = "/scope/hero/clock"
QUESTION = "Does this match your trading?"
TOKEN = re.compile(r'name="csrf_token" value="([^"]+)"')
HTMX = {"HX-Request": "true"}
NEVER = ("would have", "could have", "saved you", "cost you", "you'd have", "you would")


def by_label(label: str) -> str:
    (key,) = [k for k, f in chips.FACTORS.items() if f.label == label]
    return key


def text(html: str) -> str:
    said = re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", " ", html))).strip()
    return re.sub(r" ([,.:])", r"\1", said)


def main(html: str) -> str:
    return html.split("<main", 1)[1].split("</main>", 1)[0]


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


def rule_place(client, hero: str = CLOCK) -> str:
    r = client.get(hero)
    assert r.status_code == 200, (hero, r.status_code)
    return section(r.text, 'data-hero-part="rule"')


def hero_button(client, hero: str) -> str:
    found = re.findall(r'<a class="([^"]*)" href="([^"]*)">([^<]*)</a>', rule_place(client, hero))
    (href,) = [unescape(h) for c, h, label in found if "btn" in c.split() and label == BUTTON]
    return href


def fact_button(client, key: str) -> str:
    page = client.get(f"/mirror/fact/{key}").text
    found = re.findall(r'<a class="([^"]*)" href="(/rules/set[^"]*)">', main(page))
    assert len(found) == 1, (key, found)
    return unescape(found[0][1])


def forms(opened: str) -> list[dict]:
    """Each value form on Set a rule: its hidden fields and its buttons' values, in order."""
    out = []
    for f in re.findall(r'<form method="post" action="/rules/set".*?</form>', opened, re.DOTALL):
        hidden = dict(re.findall(r'<input type="hidden" name="(\w+)" value="([^"]*)">', f))
        values = re.findall(r'<button [^>]*name="value" value="(\d+)"', f)
        out.append({"hidden": {k: unescape(v) for k, v in hidden.items()}, "values": values})
    return out


def kind_links(opened: str) -> list[tuple[str, str]]:
    """The links to a kind of rule: (classes, factor)."""
    return re.findall(r'<a class="([^"]+)" href="/rules/set\?factor=([\w_]+)[^"]*">', opened)


def rules(engine) -> list[m.RuleDeclaration]:
    with make_session(engine) as sess:
        return list(sess.scalars(select(m.RuleDeclaration).order_by(m.RuleDeclaration.id)))


def add_rule(engine, factor: str, value: int, declared: datetime, screen: str) -> None:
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


def save_own_kind(client, href: str, factor: str, value: str):
    """The walk from a screen's button: the opened page's form for `factor`, then a value."""
    opened = main(client.get(href).text)
    found = [f for f in forms(opened) if f["hidden"]["factor"] == factor]
    assert len(found) == 1, f"no value form for {factor} on {href}"
    (form,) = found
    return client.post(
        "/rules/set", data={**form["hidden"], "value": value}, follow_redirects=False
    )


def save_other_kind(client, href: str, factor: str, value: str):
    """The walk through "Other kinds": the kind's link, then its form."""
    opened = main(client.get(href).text)
    link = re.search(rf'href="(/rules/set\?factor={factor}[^"]*)"', opened).group(1)
    return save_own_kind(client, unescape(link), factor, value)


# ---------- gate 1: the screen's own kinds first, no value chosen, the rest alike ----------


@pytest.mark.parametrize("key", list(KINDS))
def test_the_hero_button_opens_set_a_rule_on_the_screens_own_kinds(client, key):
    assert set(KINDS) == set(SM.HERO), "every hero screen has its kinds in the gate"
    href = hero_button(client, SM.hero_href(key))
    assert urlsplit(href).path == "/rules/set"
    assert "factor" not in parse_qs(urlsplit(href).query) and "value" not in href
    r = client.get(href)
    assert r.status_code == 200
    opened = main(r.text)
    own = [by_label(label) for label in KINDS[key]]
    shown = forms(opened)
    assert [f["hidden"]["factor"] for f in shown] == own, "this screen's kinds, in the gate's order"
    for f in shown:
        # every chip's value as the lists hold it: none left out, none moved, none chosen
        assert f["values"] == [str(v) for v in chips.FACTORS[f["hidden"]["factor"]].values]
    for mark in ("checked", "selected", 'aria-pressed="true"', "btn--selected", "autofocus"):
        assert mark not in opened, mark
    said = text(opened)
    assert said.count(OTHER_KINDS) == 1
    others = kind_links(opened[opened.index(OTHER_KINDS) :])
    assert [k for _c, k in others] == [k for k in chips.FACTORS if k not in own], (
        "the rest, in order"
    )
    assert len({c for c, _k in others}) == 1, "every other kind shown alike"
    assert opened.rindex("</form>") < opened.index(OTHER_KINDS), "the screen's kinds come first"


@pytest.mark.parametrize("key", list(FACT_KINDS))
def test_the_fact_pages_button_opens_set_a_rule_on_its_own_kind(client, key):
    href = fact_button(client, key)
    assert urlsplit(href).path == "/rules/set" and "value" not in href
    opened = main(client.get(href).text)
    own = [by_label(label) for label in FACT_KINDS[key]]
    assert [f["hidden"]["factor"] for f in forms(opened)] == own
    assert text(opened).count(OTHER_KINDS) == 1
    others = kind_links(opened[opened.index(OTHER_KINDS) :])
    assert [k for _c, k in others] == [k for k in chips.FACTORS if k not in own]
    for mark in ("checked", "selected", 'aria-pressed="true"', "btn--selected"):
        assert mark not in opened, mark


def test_set_a_rule_from_the_rules_page_is_as_it_was(client):
    opened = main(client.get("/rules/set").text)
    assert OTHER_KINDS not in text(opened)
    assert forms(opened) == [], "no value form before he picks a kind"
    kinds = kind_links(opened)
    assert [k for _c, k in kinds] == list(chips.FACTORS)
    assert len({c for c, _k in kinds}) == 1


def test_an_unknown_screen_or_fact_opens_the_plain_first_step(client):
    plain = text(main(client.get("/rules/set").text))
    for query in ("?back=/scope/hero/nope", "?fact=nope", "?back=https://example.com"):
        assert text(main(client.get("/rules/set" + query).text)) == plain, query


# ---------- gate 2: the screen's key on the rule; the Rules page's stays standing ----------


def test_a_rule_saved_from_a_hero_screen_records_the_screens_key(client, engine):
    for hero in SM.HEROES:
        href = hero_button(client, SM.hero_href(hero.key))
        own = by_label(KINDS[hero.key][0])
        r = save_own_kind(client, href, own, str(chips.FACTORS[own].values[0]))
        assert r.status_code == 303
        assert urlsplit(r.headers["location"]).path == SM.hero_href(hero.key)
        assert rules(engine)[-1].screen == hero.key, hero.key


def test_a_rule_saved_through_other_kinds_still_records_the_screen(client, engine):
    r = save_other_kind(client, hero_button(client, CLOCK), "most_lots", "2")
    assert r.status_code == 303 and urlsplit(r.headers["location"]).path == CLOCK
    assert rules(engine)[-1].screen == "clock"


def test_a_rule_set_from_the_rules_page_stays_standing(client, engine):
    form = client.get("/rules/set?factor=most_trades").text
    token = CSRF.search(form).group(1)
    r = client.post(
        "/rules/set",
        data={"factor": "most_trades", "value": "4", "csrf_token": token},
        follow_redirects=False,
    )
    assert r.headers["location"] == "/rules"
    assert rules(engine)[-1].screen == "standing"


def test_a_rule_saved_from_a_fact_page_records_the_fact(client, engine):
    r = save_own_kind(client, fact_button(client, "busiest"), "most_trades", "3")
    assert r.status_code == 303 and r.headers["location"] == "/rules"
    assert rules(engine)[-1].screen == "fact:busiest"


def test_a_made_up_screen_is_never_recorded(client, engine):
    token = CSRF.search(client.get("/rules/set?factor=most_trades").text).group(1)
    for extra in ({"back": "/scope/hero/nope"}, {"fact": "nope"}, {"fact": "../x"}):
        client.post(
            "/rules/set",
            data={"factor": "most_trades", "value": "3", "csrf_token": token, **extra},
            follow_redirects=False,
        )
        assert rules(engine)[-1].screen == "standing", extra


# ---------- gate 3: the rule from this screen first, the others as one line ----------


def test_the_place_shows_the_rule_from_this_screen_then_one_line_for_the_others(client, engine):
    add_rule(engine, "most_trades", 5, datetime(2026, 8, 31, tzinfo=UTC), "clock")
    add_rule(engine, "most_lots", 3, datetime(2026, 8, 31, tzinfo=UTC), "standing")
    add_rule(engine, "day_down", 2, datetime(2026, 8, 31, tzinfo=UTC), "behaviour")
    rules_page = text(main(client.get("/rules").text))
    assert "Kept on 35 of 40 trades." in rules_page  # by hand, in the docstring
    part = rule_place(client, CLOCK)
    said = text(part)
    assert "At most 5 trades in a day" in said
    assert "Set 31 Aug" in said and "from that day on." in said  # set on, counted from
    assert "Kept on 35 of 40 trades." in said  # how it is going, the Rules page's words
    # the others are one line, not listed
    assert "At most 3 lots a trade" not in said and "Stop for the day once it is down" not in said
    line = OTHERS_LINE.format(n=2)
    assert said.count(line) == 1, said
    (href,) = re.findall(r'<a class="[^"]*" href="([^"]*)">[^<]*Your other rules', part)
    assert href == "/rules"
    assert said.index("At most 5 trades in a day") < said.index(line) < said.index(BUTTON)


def test_another_screens_rule_is_that_screens(client, engine):
    add_rule(engine, "day_down", 2, datetime(2026, 8, 31, tzinfo=UTC), "behaviour")
    said = text(rule_place(client, "/scope/hero/behaviour"))
    assert "Stop for the day once it is down ₹2,000" in said
    assert "Your other rules" not in said, "no others to count"


def test_before_any_rule_from_this_screen_the_place_is_just_the_button(client, engine):
    add_rule(engine, "most_lots", 3, datetime(2026, 8, 31, tzinfo=UTC), "standing")
    add_rule(engine, "day_down", 2, datetime(2026, 8, 31, tzinfo=UTC), "behaviour")
    part = rule_place(client, CLOCK)
    assert 'id="hero-rules"' not in part and "Rules you set" not in part
    assert text(part[part.rindex("<p", 0, part.index('class="hero-rules__set"')) :]) == BUTTON
    assert "Your other rules" not in part and "Kept on" not in part


def test_after_saving_from_the_screen_it_shows_there_first(client, engine):
    add_rule(engine, "most_lots", 3, datetime(2026, 8, 31, tzinfo=UTC), "standing")
    r = save_own_kind(client, hero_button(client, CLOCK), "last_hour", "14")
    back = client.get(r.headers["location"]).text
    said = text(section(back, 'data-hero-part="rule"'))
    assert "Rule set. Scope counts it from today." in said
    assert "No new trade from 14:00" in said
    assert "Not enough trades yet: 0 of 30." in said
    assert OTHERS_LINE.format(n=1) in said
    for phrase in NEVER:
        assert phrase not in said.lower(), phrase


# ---------- gates 4 and 5: once per screen per upload; Change; every answer kept ----------


def hero(client, key: str = "clock", query: str = "") -> str:
    r = client.get(SM.hero_href(key) + query)
    assert r.status_code == 200, key
    return r.text


def answer(client, key: str = "clock", headers=HTMX, **data):
    token = TOKEN.search(hero(client, key))[1]
    return client.post(
        f"/scope/hero/{key}/feedback",
        data={"csrf_token": token, **data},
        headers=headers,
        follow_redirects=False,
    )


def asks(page: str) -> bool:
    return 'name="answer" value="accurate"' in page


def answers(engine) -> list[tuple[str, int, str]]:
    with make_session(engine) as sess:
        return [
            (f.screen, f.import_id, f.answer)
            for f in sess.scalars(select(m.HeroFeedback).order_by(m.HeroFeedback.id))
        ]


def changes(engine) -> list[tuple[str, datetime]]:
    table = getattr(m, "HeroFeedbackChange", None)
    if table is None:  # before the change history exists, there is none
        return []
    with make_session(engine) as sess:
        return [(c.answer, c.changed_at) for c in sess.scalars(select(table).order_by(table.id))]


def new_reading(engine, same_file: bool) -> int:
    """Another reading of his record, with the same trades: of a new file, or of the same bytes
    read again. Returns the new import's id."""
    with make_session(engine) as sess:
        imp = sess.scalars(select(m.Import).order_by(m.Import.id.desc())).first()
        raw_id = imp.raw_file_id
        if not same_file:
            raw = sess.get(m.RawFile, imp.raw_file_id)
            copy = m.RawFile(
                **{
                    c.name: getattr(raw, c.name)
                    for c in m.RawFile.__table__.columns
                    if c.name != "id"
                }
            )
            copy.sha256 = raw.sha256[:-1] + ("1" if raw.sha256[-1] == "0" else "0")  # new bytes
            sess.add(copy)
            sess.flush()
            raw_id = copy.id
        fields = {
            c.name: getattr(imp, c.name) for c in m.Import.__table__.columns if c.name != "id"
        }
        fields.update(raw_file_id=raw_id, reads_files=None, created_at=datetime.now(UTC))
        new = m.Import(**fields)
        sess.add(new)
        sess.flush()
        for trip in sess.scalars(select(m.Trip).where(m.Trip.import_id == imp.id)).all():
            row = {
                c.name: getattr(trip, c.name) for c in m.Trip.__table__.columns if c.name != "id"
            }
            row["import_id"] = new.id
            sess.add(m.Trip(**row))
        sess.commit()
        return new.id


def test_asked_once_per_screen_on_this_upload(client, engine):
    assert asks(hero(client))
    answer(client, answer="accurate")
    assert not asks(hero(client))
    # a second tap without Change is a slip, not a second answer
    token = TOKEN.search(hero(client, "behaviour"))[1]
    client.post(
        "/scope/hero/clock/feedback",
        data={"csrf_token": token, "answer": "wrong"},
        headers=HTMX,
    )
    assert [(s, a) for s, _i, a in answers(engine)] == [("clock", "accurate")]
    assert changes(engine) == []


def test_a_new_upload_asks_again_and_the_earlier_answer_is_kept(client, engine):
    answer(client, answer="accurate")
    first = answers(engine)
    assert len(first) == 1
    later = new_reading(engine, same_file=False)
    assert asks(hero(client)), "a new upload is a new reading: asked again"
    answer(client, answer="wrong")
    kept = answers(engine)
    assert kept[0] == first[0], "the earlier answer is kept"
    assert kept[1] == ("clock", later, "wrong")


def test_the_same_file_read_again_does_not_ask_again(client, engine):
    answer(client, answer="not_sure")
    new_reading(engine, same_file=True)
    page = hero(client)
    assert not asks(page)
    assert "Recorded. Thank you." in text(page)
    assert len(answers(engine)) == 1


def test_change_lets_him_change_the_latest_answer_on_this_upload(client, engine):
    r = answer(client, answer="accurate")
    done = r.text
    links = re.findall(r'<a class="([^"]*)" href="([^"]*)">Change</a>', done)
    assert len(links) == 1, done
    classes, href = links[0]
    assert "btn" not in classes.split(), "a quiet link, not a button"
    page = hero(client, query=unescape(href).replace(SM.hero_href("clock"), "").split("#")[0])
    form = section(page, 'id="feedback"')
    assert asks(form), "Change asks the question again"
    assert 'name="change"' in form
    token = TOKEN.search(form)[1]
    before = datetime.now(UTC)
    client.post(
        "/scope/hero/clock/feedback",
        data={"csrf_token": token, "answer": "wrong", "change": "1"},
        headers=HTMX,
    )
    after = datetime.now(UTC)
    assert [(s, a) for s, _i, a in answers(engine)] == [("clock", "accurate")], "first kept"
    ((changed, at),) = changes(engine)
    assert changed == "wrong"
    at = at.replace(tzinfo=at.tzinfo or UTC)
    assert before <= at <= after, "kept with its time"
    # the latest answer stands: after Wrong, he may say which
    assert "If you like, tell us which:" in text(hero(client))


def test_every_change_is_kept_and_the_latest_stands(client, engine):
    answer(client, answer="wrong")
    for latest in ("accurate", "not_sure"):
        page = hero(client, query="?feedback=change")
        token = TOKEN.search(section(page, 'id="feedback"'))[1]
        client.post(
            "/scope/hero/clock/feedback",
            data={"csrf_token": token, "answer": latest, "change": "1"},
            headers=HTMX,
        )
    assert [a for a, _t in changes(engine)] == ["accurate", "not_sure"]
    page = hero(client)
    assert not asks(page) and "Recorded. Thank you." in text(page)


def test_change_without_javascript_comes_back_to_the_screen(client, engine):
    answer(client, answer="accurate")
    page = hero(client, query="?feedback=change")
    found = TOKEN.search(section(page, 'id="feedback"'))
    assert found, "Change asks the question again, with its form"
    token = found[1]
    r = client.post(
        "/scope/hero/clock/feedback",
        data={"csrf_token": token, "answer": "wrong", "change": "1"},
        follow_redirects=False,
    )
    assert r.status_code == 303 and r.headers["location"] == f"{CLOCK}#feedback"
    assert [a for a, _t in changes(engine)] == ["wrong"]


def test_change_before_any_answer_simply_asks(client, engine):
    page = hero(client, query="?feedback=change")
    assert asks(page) and 'name="change"' not in page
    assert ">Change</a>" not in page


def test_the_chapters_question_has_no_change_link(client, engine):
    chapter = client.get(SM.chapter_href(2)).text
    token = TOKEN.search(chapter)[1]
    r = client.post(
        "/mirror/chapter/2/feedback",
        data={"csrf_token": token, "answer": "accurate"},
        headers=HTMX,
    )
    assert ">Change</a>" not in r.text
    assert ">Change</a>" not in client.get(SM.chapter_href(2)).text


# ---------- gate 6: rules trader level; feedback per trader, screen and upload ----------


def test_a_book_filter_does_not_narrow_a_rule(client, engine):
    add_rule(engine, "most_trades", 5, datetime(2026, 8, 31, tzinfo=UTC), "clock")
    client.get(
        "/mirror/filter",
        params={"period": "all", "book": "Some other book", "next": CLOCK},
        follow_redirects=False,
    )
    said = text(rule_place(client, CLOCK))
    assert "Kept on 35 of 40 trades." in said, "his whole record, as the Rules page counts"


def test_feedback_is_kept_per_screen_and_per_upload(client, engine):
    answer(client, "clock", answer="accurate")
    answer(client, "behaviour", answer="wrong")
    (clock, behaviour) = answers(engine)
    assert clock[0] == "clock" and behaviour[0] == "behaviour"
    assert clock[1] == behaviour[1], "both on this upload"
    assert asks(hero(client, "money")), "another screen still asks for itself"


# ---------- gate 7: nothing on the sample writes ----------


def counts(engine) -> tuple[int, int, int]:
    with make_session(engine) as sess:
        return (
            sess.scalar(select(func.count()).select_from(m.RuleDeclaration)),
            sess.scalar(select(func.count()).select_from(m.HeroFeedback)),
            sess.scalar(select(func.count()).select_from(m.HeroFeedbackChange))
            if hasattr(m, "HeroFeedbackChange")
            else 0,
        )


@pytest.mark.parametrize("key", list(KINDS))
def test_the_sample_keeps_the_button_inactive_and_asks_nothing(engine, key):
    before = counts(engine)
    visitor = worlds.signed_out()
    for query in ("", "?feedback=change", "?rule=set"):
        page = visitor.get(f"/sample/hero/{key}{query}").text
        body = main(page)
        assert "<form" not in body and QUESTION not in page
        assert ">Change</a>" not in body
        assert "/rules/set" not in body, "no way to Set a rule from the sample"
        part = section(page, 'data-hero-part="rule"')
        assert "disabled" in part and BUTTON in part
    assert counts(engine) == before


# ---------- the migration: every answer and reason kept on the way up ----------


def _filled(table: sa.Table, **given) -> dict:
    """A row for ``table`` with a made-up value in every column that must have one."""
    out = dict(given)
    for column in table.columns:
        if column.name in out or column.nullable or column.primary_key:
            continue
        kind = column.type
        out[column.name] = (
            False
            if isinstance(kind, sa.Boolean)
            else 0
            if isinstance(kind, sa.Integer)
            else datetime(2026, 1, 1, tzinfo=UTC)
            if isinstance(kind, sa.DateTime)
            else "x"
        )
    return out


def test_the_migration_keeps_every_answer_and_reason_and_takes_one_per_upload(tmp_path):
    engine = make_engine(f"sqlite:///{(tmp_path / 'old.db').as_posix()}")
    run_migrations(engine, "0042")
    meta = sa.MetaData()
    names = ["trader", "raw_file", "import", "hero_feedback", "hero_feedback_reason"]
    meta.reflect(bind=engine, only=names)
    t = meta.tables
    with engine.begin() as conn:
        trader = conn.execute(
            sa.insert(t["trader"]).values(**_filled(t["trader"], login_id="a", display_name="a"))
        ).inserted_primary_key[0]
        raw = conn.execute(
            sa.insert(t["raw_file"]).values(**_filled(t["raw_file"], trader_id=trader))
        ).inserted_primary_key[0]
        first, second = (
            conn.execute(
                sa.insert(t["import"]).values(
                    **_filled(t["import"], trader_id=trader, raw_file_id=raw)
                )
            ).inserted_primary_key[0]
            for _ in range(2)
        )
        for screen, answer in (("clock", "wrong"), ("behaviour", "accurate")):
            conn.execute(
                sa.insert(t["hero_feedback"]).values(
                    trader_id=trader,
                    screen=screen,
                    answer=answer,
                    import_id=first,
                    answered_at=datetime(2026, 12, 1, tzinfo=UTC),
                )
            )
        conn.execute(
            sa.insert(t["hero_feedback_reason"]).values(
                feedback_id=1, reason="wrong_facts", given_at=datetime(2026, 12, 1, tzinfo=UTC)
            )
        )
    run_migrations(engine, "0047")
    with engine.begin() as conn:
        assert conn.execute(
            sa.text("SELECT id, screen, answer, import_id FROM hero_feedback ORDER BY id")
        ).all() == [(1, "clock", "wrong", first), (2, "behaviour", "accurate", first)]
        assert conn.execute(
            sa.text("SELECT feedback_id, reason FROM hero_feedback_reason")
        ).all() == [(1, "wrong_facts")]
        # the same screen on the next upload now has its own answer, and a change its row
        conn.execute(
            sa.text(
                "INSERT INTO hero_feedback (trader_id, screen, answer, import_id, answered_at) "
                "VALUES (:t, 'clock', 'accurate', :i, '2026-12-20 00:00:00')"
            ),
            {"t": trader, "i": second},
        )
        conn.execute(
            sa.text(
                "INSERT INTO hero_feedback_change (feedback_id, answer, changed_at) "
                "VALUES (1, 'not_sure', '2026-12-20 00:00:00')"
            )
        )
        with pytest.raises(sa.exc.IntegrityError):  # still one per screen per upload
            with conn.begin_nested():
                conn.execute(
                    sa.text(
                        "INSERT INTO hero_feedback (trader_id, screen, answer, import_id, "
                        "answered_at) VALUES (:t, 'clock', 'wrong', :i, '2026-12-20 00:00:00')"
                    ),
                    {"t": trader, "i": second},
                )
    config = Config(str(ALEMBIC_INI))
    config.attributes["connection"] = engine
    command.downgrade(config, "0042")
    with engine.begin() as conn:
        assert conn.execute(
            sa.text("SELECT id, screen, answer FROM hero_feedback ORDER BY id")
        ).all() == [(1, "clock", "wrong"), (2, "behaviour", "accurate")], "each first answer"
        assert conn.execute(
            sa.text("SELECT feedback_id, reason FROM hero_feedback_reason")
        ).all() == [(1, "wrong_facts")]
    engine.dispose()
