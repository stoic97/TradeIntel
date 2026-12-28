"""TICKET-1452: Your week leaves Home for the Journal, and /week takes the Journal and Rules look.

The gate is the ticket's, with what comment 19318 says it covers (each approved by rikk on
localhost): the Journal hub's 2x2 grid, the navy hero with its three figures and the usual week,
"Your days this week", week stepping, "Look back at", one rule from his own trades under "Next
week", and why the week shown is older than his file. Every word below is typed from the D9
lists signed in the ticket's description and in comment 19318, never read back from the module.

The record is the synthetic contract history with its day Journals (tests/helpers/journals.py):
40 trades from Tue 01 Sep to Thu 10 Sep 2026, day Journals on 1, 2, 3, 4, 7, 8 and 9 Sep. Its
latest closed week is 07 Sep: t19-t40, 22 trades; -12000 on Mon 7 (t19-t26), -500 on Tue 8
(t27-t30), -1000 on Wed 9 (t31-t36), -1000 on Thu 10 (t37-t40) = -14500; t27, t31 and t35 made
money -> 3 of 22. One earlier week with trades (31 Aug), so no usual week. Worked by hand.
"""

from __future__ import annotations

import json
import re
from datetime import date, datetime
from pathlib import Path

import pytest
from sqlalchemy import select

from services.production.api import routes_rules as RR
from services.production.api import week_card as W
from services.production.db import models as m
from services.production.db.session import make_session
from services.production.journal import fields as fl
from tests.helpers.back_in_b1 import IST, trip
from tests.helpers.journals import _journals, journals_client, journals_engine
from tests.helpers.read_again import words
from tests.helpers.week_file import CHRISTMAS, FILE

# --- the words, typed from the ticket's D9 (description) and comment 19318 ---
STEP_FOUR = "After each week, see your week: open your Journal."
CARD_TITLE = "Your week"
CARD_UNDER = "07 Sep 2026 to 11 Sep 2026, beside your usual week: the middle of your last 8."
HERO = "The week, beside your usual week"
BASIS = "Your usual week is the middle of your last {n} weeks with trades. Same-day trades only."
TOO_FEW = "Fewer than 4 earlier weeks with trades, so no usual week yet."
EARLIER = "‹ Week of {date}"
LATER = "Week of {date} ›"
NO_EARLIER = "‹ Earlier"
NO_LATER = "Latest ›"
DAYS = "Your days this week"
DAYS_KEY = "✓ looked back · — no trades that day"
LOOK_BACK = "Look back at {weekday} {date} ›"
NO_JOURNAL = "Nothing written in your Journal this week."
WROTE_ON = "You wrote in your Journal on"
SET_ONE = "Set one and your next week shows each day you kept it."
START = "Start 10 days with this ›"
OWN_RULE = "Or set your own rule ›"
# 19318 signs "only {n} position(s) held past the day": the "(s)" is the signed token, kept.
WHY = (
    "The latest week of same-day trades in your file. After it, your file has only 1 position(s) "
    "held past the day, not counted here."
)
OPEN = "Open your week ›"
BACK = "‹ Your Journal"
NONE_YET = "Your week shows once your tradebook has a full week of trades."
SIGNED = (
    STEP_FOUR,
    HERO,
    TOO_FEW,
    NO_EARLIER,
    NO_LATER,
    DAYS,
    DAYS_KEY,
    NO_JOURNAL,
    WROTE_ON,
    SET_ONE,
    START,
    OWN_RULE,
    OPEN,
    BACK,
    NONE_YET,
)
CSS = Path("services/production/api/static/css/pages/week-card.css")


@pytest.fixture
def engine():
    return journals_engine()


@pytest.fixture
def client(engine):
    return journals_client(engine)


def _main(html: str) -> str:
    return html.split("<main", 1)[1].split("</main>", 1)[0]


def _by_day(engine) -> dict[str, m.Journal]:
    return {j.period_start: j for j in _journals(engine) if j.period_start == j.period_end}


def _answer(engine, day: str, n: int = 1) -> None:
    """Answers "How did it end?" on the day's first ``n`` trades."""
    journal = _by_day(engine)[day]
    with make_session(engine) as sess:
        j = sess.get(m.Journal, journal.id)
        for trip_id in json.loads(journal.trip_ids)[:n]:
            fl.record(sess, journal=j, field="exit_how", value="stop", trip_id=trip_id)
        sess.commit()


def _section(html: str, marker: str) -> str:
    """The section marked ``marker``: from the end of its opening tag to its close."""
    assert marker in html, marker
    at = html.index(">", html.index(marker)) + 1
    return html[at : html.index("</section>", at)]


# ---------- Gate 1: Home no longer carries Your week; Guide me points at the Journal ----------


def test_home_has_no_your_week_link_and_no_hide(client):
    """Negative space: no "Your week ›", no link to /week, no hide form or cookie."""
    response = client.get("/")
    html = response.text
    assert "Your week ›" not in words(html)
    assert 'href="/week' not in html
    assert "hn-week" not in html and "/home/week/hide" not in html
    assert "week_card_hidden" not in response.headers.get("set-cookie", "")
    assert client.post("/home/week/hide", data={"week": "2026-09-07"}).status_code in (404, 405)
    assert not hasattr(W, "COOKIE") and not hasattr(W, "HIDE")


def test_guide_me_step_four_opens_the_journal(client):
    from services.production.api import scope_map as SM

    steps = SM.home_tour()[0].steps
    assert steps[3].text == STEP_FOUR
    assert steps[3].target == '.bottom-nav a[href="/journals"]'
    html = client.get("/").text
    assert STEP_FOUR in html
    assert "On Sunday, see your week" not in html


# ---------- Gate 2: the Journal's Your week card ----------


def test_the_journal_shows_your_week_card_opening_the_week(client):
    main = _main(client.get("/journals").text)
    assert 'data-jx="your-week"' in main, "no Your week card on the Journal"
    card = main[main.index(">", main.index('data-jx="your-week"')) + 1 :]
    card = card[: card.index("</a>\n")]
    said = words(card)
    # One earlier week with trades: too few for a middle, so the card names only its dates.
    assert said.startswith(f"{CARD_TITLE} {OPEN} 07 Sep 2026 to 11 Sep 2026 Trades")
    assert "the middle of your last" not in said
    assert re.search(r"Trades 22\b", said)
    assert "Result after charges −₹14,500" in said
    assert "Made money 3 of 22 trades" in said
    assert "Usual week" not in said  # one earlier week: too few for a usual week
    assert '<a class="card jx-card-week" href="/week"' in main
    assert "style=" not in card


def test_the_journal_card_says_its_usual_week_beside_each_figure(client, monkeypatch):
    """The made-up file of 1451's test: week of 23 Mar 2026, 3 trades, +350, 1 made money;
    usual 2 trades, +35, 1 made money; one position after the week, held past the day."""
    real = W.build
    monkeypatch.setattr(W, "build", lambda record, today, **more: real(FILE, CHRISTMAS))
    main = _main(client.get("/journals").text)
    assert 'data-jx="your-week"' in main, "no Your week card on the Journal"
    card = words(main[main.index('data-jx="your-week"') : main.index('data-jx="days"')])
    assert "Trades 3 Usual week: 2" in card
    assert "Result after charges +₹350 Usual week: +₹35" in card
    assert "Made money 1 of 3 trades Usual week: 1" in card
    assert WHY in card


def test_on_the_week_the_nav_marks_the_journal(client):
    html = client.get("/week").text
    assert 'href="/journals" aria-current="page"' in html
    assert 'href="/" aria-current="page"' not in html


# ---------- Comment 19318: the Journal hub's 2x2 grid ----------


def _rows(main: str) -> list[str]:
    starts = [i.start() for i in re.finditer(r'<div class="jx-row2[^"]*"', main)]
    assert len(starts) >= 2, "the Journal's two rows"
    return [main[a:b] for a, b in zip(starts, [*starts[1:], len(main)], strict=True)]


def test_row_one_is_your_week_beside_your_days(client):
    rows = _rows(_main(client.get("/journals").text))
    first = rows[0]
    assert first.startswith('<div class="jx-row2"')
    assert first.index('data-jx="your-week"') < first.index('data-jx="days"')


def test_while_the_tracker_is_locked_days_worth_a_look_has_its_row(client):
    """How your trades ended is not drawn twice: the navy tracker already says it is locked."""
    main = _main(client.get("/journals").text)
    rows = _rows(main)
    assert rows[1].startswith('<div class="jx-row2 jx-row2--one"')
    assert 'data-jx="worth-card"' in rows[1]
    assert 'data-jx="ended"' not in main
    assert "How your trades ended" not in words(main)
    assert 'data-jx="worth"' not in _section(main, 'data-jx="days"')  # its own card now


def test_once_the_tracker_shows_how_your_trades_ended_sits_beside_days_worth_a_look(engine, client):
    # 10 answers unlock the tracker: 3 on 1 Sep, 6 on 2 Sep, 1 on 3 Sep.
    _answer(engine, "2026-09-01", 3)
    _answer(engine, "2026-09-02", 6)
    _answer(engine, "2026-09-03", 1)
    rows = _rows(_main(client.get("/journals").text))
    assert rows[1].startswith('<div class="jx-row2"')
    assert rows[1].index('data-jx="ended"') < rows[1].index('data-jx="worth-card"')


# ---------- Gate 3 and comment 19318: /week in the Journal's look ----------


def test_the_week_has_a_navy_hero_with_its_three_figures_each_opening_its_trades(client):
    html = client.get("/week").text
    hero = _section(html, 'data-wk="hero"')
    assert '<section class="jx-hero2 on-navy wk-hero" aria-labelledby="wk-hero-title"' in html
    said = words(hero)
    assert said.startswith(HERO)
    assert re.search(r"Trades 22 Result after charges −₹14,500 Made money 3 of 22 trades", said)
    assert TOO_FEW in said
    href = "/mirror/fact/risk/trades?week=2026-09-07&amp;same_day=yes"
    assert hero.count(f'href="{href}"') == 2  # trades and result
    assert f'href="{href}&amp;result=winners"' in hero


def test_the_usual_week_basis_names_its_weeks(client, monkeypatch):
    monkeypatch.setattr(W, "today", lambda: CHRISTMAS)
    _with_file(monkeypatch, FILE)
    hero = words(_section(client.get("/week").text, 'data-wk="hero"'))
    assert BASIS.format(n=8) in hero
    assert "1 position held past the day is not counted here." in hero


def test_your_days_this_week_is_the_journals_strip_each_day_opening_its_journal(engine, client):
    days = _by_day(engine)
    html = client.get("/week").text
    strip = _section(html, 'data-wk="days"')
    said = words(strip)
    assert said.startswith(f"{DAYS} Every day ›")
    # Mon 7 -12000, Tue 8 -500, Wed 9 -1000, Thu 10 -1000 (no Journal), Fri 11 no trades.
    assert "Mon 7 −₹12,000 Tue 8 −₹500 Wed 9 −₹1,000 Thu 10 −₹1,000 Fri 11 —" in said
    for day in ("2026-09-07", "2026-09-08", "2026-09-09"):
        assert f'href="/journals/{days[day].id}"' in strip, day
    assert 'class="jx-week__days"' in strip
    assert DAYS_KEY in said
    assert NO_JOURNAL in said


def test_look_back_opens_the_first_day_not_looked_back_at(engine, client):
    days = _by_day(engine)
    strip = _section(client.get("/week").text, 'data-wk="days"')
    button = LOOK_BACK.format(weekday="Mon", date="07 Sep 2026")
    assert f'href="/journals/{days["2026-09-07"].id}">{button}</a>' in strip
    _answer(engine, "2026-09-07")
    strip = _section(client.get("/week").text, 'data-wk="days"')
    assert LOOK_BACK.format(weekday="Tue", date="08 Sep 2026") in words(strip)
    assert strip.count("jx-week__seen--on") == 1  # Mon 7, looked back at


def test_the_weeks_step_to_the_week_before_and_back(client):
    said = words(client.get("/week").text)
    assert EARLIER.format(date="31 Aug 2026") in said and NO_LATER in said
    html = client.get("/week?week=2026-08-31").text
    assert 'href="/week?week=2026-08-31"' not in html
    assert NO_EARLIER in words(html)
    assert f'href="/week?week=2026-09-07">{LATER.format(date="07 Sep 2026")}</a>' in html
    assert "31 Aug 2026 to 04 Sep 2026" in words(html)


def test_with_no_rule_in_force_one_rule_from_his_own_trades_starts_ten_days(client, monkeypatch):
    offer = {"from": "Your edge", "words": "No trade after 14:00", "kind": "last_hour", "chip": 14}
    monkeypatch.setattr(RR, "_offers", lambda *a: [{**offer, "chip": None}, offer])
    html = client.get("/week").text
    assert 'data-section="next-week"' in html
    nxt = html[html.index('data-section="next-week"') :]
    form = re.search(
        r'<form class="wk-offer" method="post" action="/challenge/begin">.*?</form>', nxt, re.S
    )
    assert form is not None
    for field in (
        'name="factor" value="last_hour"',
        'name="value" value="14"',
        'name="length" value="10"',
    ):
        assert field in form.group(0), field
    assert f"From Your edge No trade after 14:00 {START}" in words(form.group(0))
    assert f'href="/rules/set">{OWN_RULE}</a>' in nxt
    said = words(html)
    assert "You haven't set a rule yet." in said and SET_ONE in said


def test_with_a_rule_in_force_no_offer_is_made(engine, client, monkeypatch):
    monkeypatch.setattr(RR, "_offers", lambda *a: pytest.fail("offers read with a rule in force"))
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader).order_by(m.Trader.id)).first()
        sess.add(
            m.RuleDeclaration(
                trader_id=trader.id,
                text="At most 1 trade in a day",
                declared_at=datetime(2000, 1, 1, tzinfo=IST),
                factor="most_trades",
                value=1,
                applies_from="2000-01-01",
                applies_to=None,
                screen="standing",
            )
        )
        sess.commit()
    html = client.get("/week").text
    assert "/challenge/begin" not in html and OWN_RULE not in words(html)
    assert ">Keep it</button>" in html


def _with_file(monkeypatch, trips):
    real = RR.counted

    def counted(sess, trader):
        _c, _t, imp, fees = real(sess, trader)
        return [], list(trips), imp, fees

    monkeypatch.setattr(RR, "counted", counted)


def test_why_this_week_shows_when_the_file_goes_on_only_with_held_positions(client, monkeypatch):
    monkeypatch.setattr(W, "today", lambda: CHRISTMAS)
    _with_file(monkeypatch, FILE)
    assert WHY in words(client.get("/week").text)
    # An earlier week is not the latest: no why.
    assert "The latest week of same-day trades" not in words(
        client.get("/week?week=2026-03-09").text
    )
    # A file whose last week is its last trade: no why.
    _with_file(monkeypatch, [t for t in FILE if t.trip_id != "h3"])
    assert "The latest week of same-day trades" not in words(client.get("/week").text)


def test_with_no_closed_week_the_page_says_so_with_no_figure(client, monkeypatch):
    monkeypatch.setattr(W, "today", lambda: date(2026, 9, 2))
    said = words(_main(client.get("/week").text))
    assert NONE_YET in said
    assert "₹" not in said and HERO not in said


# ---------- Gate 4: colour belongs to rupees alone ----------


def _zero_file():
    """Four weeks of one +0.40 trade each (each prints ₹0, and each is on the Winners list, so
    each made money), then the week of 09 Mar 2026: one trade, -100. Usual: 1 trade, ₹0, 1 made
    money; the week itself made money 0 of 1. Worked by hand."""
    weeks = ["2026-02-02", "2026-02-09", "2026-02-16", "2026-02-23"]
    trips = [trip(f"z{i}", d, "09:20", "09:40", "0.40") for i, d in enumerate(weeks)]
    return [*trips, trip("z9", "2026-03-09", "09:20", "09:40", -100)]


def test_a_zero_or_a_count_is_ink_never_red(client, monkeypatch):
    monkeypatch.setattr(W, "today", lambda: CHRISTMAS)
    _with_file(monkeypatch, _zero_file())
    hero = _section(client.get("/week").text, 'data-wk="hero"')
    said = words(hero)
    assert "Usual week: ₹0" in said and said.count("Usual week: 1") == 2
    assert "Made money 0 of 1 trade" in said
    for usual in re.findall(r'<p class="jx-kpi__was">.*?</p>', hero):
        assert "loss" not in usual and "gain" not in usual, usual
    assert 'wk-money--loss">−₹100<' in hero  # the week's own result is a rupee figure
    counts = re.findall(r'<p class="jx-kpi__n">(.*?)</p>', hero)
    assert len(counts) == 3
    for i in (0, 2):
        assert "loss" not in counts[i] and "gain" not in counts[i], counts[i]
    # The week of 02 Feb alone: ₹0 for the week, ink.
    zero = client.get("/week?week=2026-02-02").text
    assert 'wk-money--plain">₹0<' in _section(zero, 'data-wk="hero"')


# ---------- The words: D9-signed, held as constants, no inline styles ----------


def test_every_new_word_is_the_signed_word_and_lives_in_one_place():
    from services.production.api import scope_map as SM

    assert SM.HOME_TOUR_STEPS[3] == STEP_FOUR
    for name, signed in (
        ("HERO", HERO),
        ("BASIS", BASIS),
        ("TOO_FEW", TOO_FEW),
        ("EARLIER", EARLIER),
        ("LATER", LATER),
        ("NO_EARLIER", NO_EARLIER),
        ("NO_LATER", NO_LATER),
        ("DAYS", DAYS),
        ("DAYS_KEY", DAYS_KEY),
        ("LOOK_BACK", LOOK_BACK),
        ("NO_JOURNAL", NO_JOURNAL),
        ("WROTE_ON", WROTE_ON),
        ("SET_ONE", SET_ONE),
        ("START", START),
        ("OWN_RULE", OWN_RULE),
        ("OPEN", OPEN),
        ("BACK", BACK),
        ("NONE_YET", NONE_YET),
    ):
        assert getattr(W, name, None) == signed, name
    templates = Path("services/production/api/templates")
    for name in ("week.html", "journals.html"):
        source = (templates / name).read_text(encoding="utf-8")
        for signed in SIGNED:
            assert signed not in source, (name, signed)  # read from week_card, not typed twice
    assert not (templates / "_week_card.html").exists()


def test_the_week_page_and_card_carry_no_inline_style_and_components_css_is_untouched():
    week = Path("services/production/api/templates/week.html").read_text(encoding="utf-8")
    assert "style=" not in week
    css = CSS.read_text(encoding="utf-8")
    assert "a.jx-card-week" in css and "!important" not in css
    assert "PROTOTYPE" not in css


def test_a_minus_sign_never_leaves_its_figure():
    css = CSS.read_text(encoding="utf-8")
    assert ".wk-kpi .num, .jx-card-week .num { white-space: nowrap; }" in css


# ---------- Gate 4: every figure opens its trades and equals the day pages and the Rules page ----


def _show_trades(html: str) -> int:
    """The trade list's own count of what its filters leave: "Show trades {n} of {all}"."""
    found = re.search(r"Show trades (\d+) of \d+ trades?\b", words(html))
    assert found, "the trade list names no count"
    return int(found.group(1))


def _made(said: str) -> tuple[int, int]:
    found = re.search(r"Made money (\d+) of (\d+) trades?", said)
    assert found, "no Made money figure"
    return int(found.group(1)), int(found.group(2))


def test_made_money_on_the_week_and_the_journal_card_counts_exactly_the_trades_its_link_opens(
    client, monkeypatch
):
    """Megha's review of #583, line 4: a +₹0.40 trade prints ₹0 and is on the Winners list. Week
    of 23 Mar 2026: Mon p1 +0.40, Tue p2 -100 -> Made money 1 of 2, and its link opens 1 trade,
    on /week and on the Journal's card alike. Worked by hand."""
    from tests.helpers.drawn_record import drawn_from

    tiny = [
        trip("p1", "2026-03-23", "09:20", "09:40", "0.40"),
        trip("p2", "2026-03-24", "09:20", "09:40", -100),
    ]
    monkeypatch.setattr(W, "today", lambda: CHRISTMAS)
    drawn_from(client, monkeypatch, tiny)
    hero = _section(client.get("/week").text, 'data-wk="hero"')
    winners = "/mirror/fact/risk/trades?week=2026-03-23&same_day=yes&result=winners"
    assert f'href="{winners.replace("&", "&amp;")}"' in hero
    opened = _show_trades(client.get(winners).text)
    assert opened == 1
    assert _made(words(hero)) == (opened, 2)
    main = _main(client.get("/journals").text)
    card = words(main[main.index('data-jx="your-week"') : main.index('data-jx="days"')])
    assert _made(card) == (opened, 2)


def test_each_day_of_the_week_equals_its_day_page(engine, client):
    """The strip's Mon 7 -12000, Tue 8 -500 and Wed 9 -1000 are the figures each day's own page
    prints as "The day" (opened past its questions, ``?then=day``), and they add up to the hero's
    -14500 with Thu 10's -1000 (no Journal)."""
    days = _by_day(engine)
    html = client.get("/week").text
    strip = words(_section(html, 'data-wk="days"'))
    for day, wd, figure in (
        ("2026-09-07", "Mon 7", "−₹12,000"),
        ("2026-09-08", "Tue 8", "−₹500"),
        ("2026-09-09", "Wed 9", "−₹1,000"),
    ):
        assert f"{wd} {figure}" in strip, day
        page = words(_main(client.get(f"/journals/{days[day].id}?then=day").text))
        found = re.search(r"The day (\S+) (\d+) trades?", page)
        assert found and found.group(1) == figure, (day, found and found.group(1))
    assert "Result after charges −₹14,500" in words(_section(html, 'data-wk="hero"'))


def _rule_in_force(engine) -> int:
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader).order_by(m.Trader.id)).first()
        rule = m.RuleDeclaration(
            trader_id=trader.id,
            text="At most 1 trade in a day",
            declared_at=datetime(2000, 1, 1, tzinfo=IST),
            factor="most_trades",
            value=1,
            applies_from="2000-01-01",
            applies_to=None,
            screen="standing",
        )
        sess.add(rule)
        sess.commit()
        return rule.id


def test_each_rules_figures_this_week_equal_the_rules_pages_trades_for_the_week(engine, client):
    """ "At most 1 trade in a day" over the week of 07 Sep: after the line is every trade but the
    day's first. Worked by hand from the fixture's days: Mon 7 trades -11000, Tue 3 -2000, Wed 5
    -2000 (one +500, t35), Thu 3 -750 -> 18 trades, -15750, 1 made money. The card says so, and
    the Rules page's list for the week, which its figures open, holds those same 18 rows."""
    rule = _rule_in_force(engine)
    html = client.get("/week").text
    rules = _section(html, 'data-section="week-rules"')
    assert f'data-rule="{rule}"' in rules
    assert "After the line: 18 trades · net −₹15,750 · 1 of 18 made money" in words(rules)
    href = f"/rules/trades?rule={rule}&which=after&week=2026-09-07"
    assert f'href="{href.replace("&", "&amp;")}"' in rules
    listed = words(_main(client.get(href).text))
    assert "18 trades, net −₹15,750" in listed
    rows = re.findall(r"\d\d:\d\d WIDGETOIL ([−+]₹[\d,]+)", listed)
    assert len(rows) == 18
    assert sum(1 for r in rows if r.startswith("+")) == 1


def _midweek_file():
    """Read on Wed 25 Mar 2026: same-day trades s1 (Mon 16 Mar, +100), b1 (Mon 23 Mar, +50) and
    b2 (Wed 25 Mar, -20), and hp opened Tue 24 Mar, closed Wed 25 Mar: held past the day. The
    week of 23 Mar is still open, so the week shown is 16 Mar; after it his file has same-day
    trades (b1, b2) as well as hp, so "only ... held past the day" would be false."""
    from tests.helpers.week_file import held

    return [
        trip("s1", "2026-03-16", "09:20", "09:40", 100),
        trip("b1", "2026-03-23", "09:20", "09:40", 50),
        held("hp", "2026-03-24", "2026-03-25", 30),
        trip("b2", "2026-03-25", "09:20", "09:40", -20),
    ]


def test_why_this_week_is_not_said_mid_week_while_his_newest_week_has_same_day_trades(
    client, monkeypatch
):
    monkeypatch.setattr(W, "today", lambda: date(2026, 3, 25))
    _with_file(monkeypatch, _midweek_file())
    said = words(client.get("/week").text)
    assert "16 Mar 2026 to 20 Mar 2026" in said
    assert "The latest week of same-day trades" not in said
    # Once that week has ended it is the week shown, and after it comes nothing: no why either.
    monkeypatch.setattr(W, "today", lambda: CHRISTMAS)
    said = words(client.get("/week").text)
    assert "23 Mar 2026 to 27 Mar 2026" in said
    assert "The latest week of same-day trades" not in said


def test_the_why_line_is_the_signed_sentence_word_for_word(client, monkeypatch):
    """19318's D9: "... only {n} position(s) held past the day, not counted here." The "(s)" is
    the signed token, for one position as for many."""
    assert W.WHY == (
        "The latest week of same-day trades in your file. After it, your file has only {n} "
        "position(s) held past the day, not counted here."
    )
    monkeypatch.setattr(W, "today", lambda: CHRISTMAS)
    _with_file(monkeypatch, FILE)
    assert WHY in words(client.get("/week").text)


# ---------- The card's line names the weeks it really used ----------


def _weeks_before(k: int):
    """One +100 same-day trade on the Monday of each of the ``k`` weeks before 23 Mar 2026, and
    one on Mon 23 Mar: the week shown, with ``k`` earlier weeks with trades (capped at 8)."""
    from datetime import timedelta

    mondays = [date(2026, 3, 23) - timedelta(weeks=i) for i in range(k + 1)]
    return [trip(f"w{i}", d.isoformat(), "09:20", "09:40", 100) for i, d in enumerate(mondays)]


@pytest.mark.parametrize(
    ("earlier", "line"),
    [
        (2, "23 Mar 2026 to 27 Mar 2026"),
        (5, "23 Mar 2026 to 27 Mar 2026, beside your usual week: the middle of your last 5."),
        (8, "23 Mar 2026 to 27 Mar 2026, beside your usual week: the middle of your last 8."),
        (11, "23 Mar 2026 to 27 Mar 2026, beside your usual week: the middle of your last 8."),
    ],
)
def test_the_cards_line_names_the_earlier_weeks_it_used_and_none_below_the_floor(
    client, monkeypatch, earlier, line
):
    """Megha's review of #583: "the middle of your last 8" was drawn whatever he had. It names
    the weeks used (at most 8); below the usual week's floor (4) there is no middle, so the card
    names only the week's dates."""
    real = W.build
    trips = _weeks_before(earlier)
    monkeypatch.setattr(W, "build", lambda record, today, **more: real(trips, CHRISTMAS))
    main = _main(client.get("/journals").text)
    under = re.search(r'<p class="body-small jx-under">(.*?)</p>', main)
    assert under and under.group(1) == line, under and under.group(1)
