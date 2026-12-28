"""The Journal tab, one story: the tracker hero with the next day's first question, then How your
trades ended | Your days [TICKET-1387]. Since 1452 (comment 19318) the rows are Your week | Your
days, then Days worth a look as its own card, with How your trades ended beside it once the tracker
shows.

Gate (approved by rikk, 22 Dec 2026), the lines a test can hold (1 and 2 are a person's read on
staging at 390, 768 and 1280 px; their page order and classes are pinned here):
3. Tapping an answer in the hero stores it through the existing POST /journals/<id>/field (or
   /day-answer, /wtp) and the page that follows is that day with its next question; with
   JavaScript off the plain form post still works.
4. "Your days": the last five day Journals, each with weekday, date, the day's net (the figure
   mx.daily_series decides), a tick when he has answered on it, the next one due outlined; links
   to that day. "Every day" opens /journals/catch-up. "Days worth a look" lists
   days_worth_a_look.to_start_with's days with a tick each, and folds to one line when all are
   looked back at.
5. Nothing from Home is drawn; no calendar copy (catch-up is linked); the reason tally beside
   results is absent. Small text on the hero is at least 4.5:1 contrast.

The fixture is the eight-day contract history (tests/helpers/journals.py): day Journals on
1, 2, 3, 4, 7, 8 and 9 Sep 2026, with 3, 6, 4, 5, 8, 4 and 6 trades. Every expected figure
below is worked by hand in the comment beside it. The words are typed from the tickets.
"""

from __future__ import annotations

import html as htmllib
import importlib
import importlib.util
import json
import re
from pathlib import Path

import pytest

from services.production.api import routes_journal
from services.production.db import models as m
from services.production.db.session import make_session
from services.production.journal import fields as fl
from services.production.mirror import metrics as mx
from tests.helpers.journals import _journals, journals_client, journals_engine

CSS = Path("services/production/api/static/css/pages/journal.css")


@pytest.fixture
def engine():
    return journals_engine()


@pytest.fixture
def client(engine):
    return journals_client(engine)


def _by_day(engine) -> dict[str, m.Journal]:
    return {j.period_start: j for j in _journals(engine) if j.period_start == j.period_end}


def _answer(engine, day: str, values: list[str], field: str = "exit_how") -> list[str]:
    """Answers the day's trades in order, one value each; returns the trips answered."""
    journal = _by_day(engine)[day]
    trips = json.loads(journal.trip_ids)[: len(values)]
    with make_session(engine) as sess:
        j = sess.get(m.Journal, journal.id)
        for trip, value in zip(trips, values, strict=True):
            fl.record(sess, journal=j, field=field, value=value, trip_id=trip)
        sess.commit()
    return trips


def _main(html: str) -> str:
    return html.split("<main", 1)[1].split("</main>", 1)[0]


def _text(html: str) -> str:
    return htmllib.unescape(" ".join(re.sub(r"<[^>]+>", " ", html).split()))


def _block(html: str, name: str) -> str:
    """The element marked data-jx="name", up to the end of the page's main."""
    at = html.index(f'data-jx="{name}"')
    return html[html.index(">", at) + 1 :]


def _section(html: str, name: str) -> str:
    assert f'data-jx="{name}"' in html, name
    at = html.index(f'data-jx="{name}"')
    return html[at : html.index("</section>", at)]


# ---------- Gates 1 and 2: the page's order and Home's wide page ----------


def test_the_tab_reads_in_the_prototypes_order(client):
    html = client.get("/journals").text
    main = _main(html)
    assert "hs-body" in main.split(">", 1)[0], "Home's wide page"
    assert 'class="account-chip"' not in html, "the big account chip is not drawn"
    assert 'data-jx="worth-card"' in main, "Days worth a look is its own card"
    order = [
        main.index('class="hs-chipline jx-chipline"'),
        main.index(">Your Journal</h1>"),
        main.index('data-jx="hero"'),
        main.index("Your tracker"),
        main.index('data-jx="ask"'),
        main.index(">Your days<"),
        main.index('data-jx="worth-card"'),
    ]
    assert order == sorted(order), order
    assert "Your file shows what you did. Your look-backs show why, and Scope keeps count." in (
        _text(main)
    )
    # The question's answers are a two-column grid of chips.
    assert 'class="jx-chips jx-chips--navy jx-chips--grid"' in _block(main, "ask")


def test_the_two_cards_share_a_row(engine, client):
    for day, n in (("2026-09-01", 3), ("2026-09-02", 6), ("2026-09-03", 1)):
        _answer(engine, day, ["stop"] * n)  # 10 answers: the tracker shows
    main = _main(client.get("/journals").text)
    row = main[main.index('data-jx="days"') :]
    assert 'data-jx="worth-card"' in row, "the second row"
    row = row[row.index('class="jx-row2"') :]
    assert row.index('data-jx="ended"') < row.index('data-jx="worth-card"')
    css = CSS.read_text(encoding="utf-8")
    # Each row's cards share one top and one bottom (rikk's comment on the ticket, 22 Dec).
    assert ".jx-row2 { align-items: stretch; }" in css
    assert ".jx-row2 > .card { height: 100%; margin: 0; }" in css


# ---------- The tracker in the hero (TICKET-1388's numbers, drawn) ----------


def test_with_no_answers_the_tracker_says_what_unlocks_it(client):
    text = _text(_block(_main(client.get("/journals").text), "tracker"))
    assert "How many of your trades end at your stop or target?" in text
    assert (
        'Only your answers can tell. 10 more to "How did it end?" and Scope starts counting.'
        in (text)
    )
    assert (
        'Your file can\'t tell these; only your answers can. Answer "How did it end?" on 10 more '
        "trades and Scope fills them in. Then, week by week, you see them move."
    ) in text


def test_ten_answers_draw_ended_at_your_stop_or_target(engine, client):
    # 1 Sep: stop, stop, closed. 2 Sep: target, then five closed. 3 Sep: closed.
    # Counted: 10. At stop or target: 3 -> 30 of 100. Days looked back at: 3, so up or down
    # needs 11 - 3 = 8 more. Sides: 3 at stop or target, 7 closed; under 10 a side, so the
    # made-money line waits.
    _answer(engine, "2026-09-01", ["stop", "stop", "closed"])
    _answer(engine, "2026-09-02", ["target", "closed", "closed", "closed", "closed", "closed"])
    _answer(engine, "2026-09-03", ["closed"])
    main = _main(client.get("/journals").text)
    plan = _text(_block(main, "plan").split("</div>", 1)[0])
    assert plan.startswith("Ended at your stop or target 30 of 100"), plan
    assert "Up or down shows after 8 more days looked back at" in plan
    assert "Not closed by hand" in plan
    remembered = _text(_block(main, "remembered").split("</div>", 1)[0])
    assert (
        'Answer "What was the trade?" on 10 more trades to see how often you can say why you '
        "took one."
    ) in remembered
    assert "Your last 10 days looked back at, against the days before them." in _text(main)
    ended = _text(_section(main, "ended"))
    assert "At my stop or target 3 trades" in ended
    assert "I closed it myself 7 trades" in ended
    assert "made money shows once each side has 10 trades" in ended
    assert "3 made money" not in ended


def test_his_reason_is_never_set_beside_a_result(engine, client):
    # Ten trades named on 7 Sep: setup x6, tip x4; and ten exits so the card draws.
    _answer(engine, "2026-09-07", ["setup"] * 6 + ["tip"] * 2, field="reason")
    _answer(engine, "2026-09-02", ["tip"] * 2, field="reason")
    _answer(engine, "2026-09-07", ["closed"] * 8)
    _answer(engine, "2026-09-02", ["stop"] * 2)
    main = _main(client.get("/journals").text)
    mix = _section(main, "ended")
    words = _text(mix[mix.index('data-jx="mix"') :])
    # Named: 10. setup 6 -> 60%, tip 4 -> 40%.
    assert re.search(r"My setup 60 ?%", words) and re.search(r"Someone's call or tip 40 ?%", words)
    assert "₹" not in words and "made money" not in words
    assert "Your own words, never set beside a result." in words


# ---------- Gate 3: a tap in the hero is the day page's own form ----------


def _hero_form(html: str) -> tuple[str, dict[str, str]]:
    ask = _block(_main(html), "ask")
    form = re.search(r'<form[^>]*action="([^"]+)"[^>]*>(.*?)</form>', ask, re.S)
    assert form, ask[:400]
    data = dict(re.findall(r'<input type="hidden" name="([^"]+)" value="([^"]*)"', form.group(2)))
    button = re.search(r'<button[^>]*name="([^"]+)" value="([^"]+)"', form.group(2))
    data[button.group(1)] = button.group(2)
    return form.group(1), data


def test_a_tap_in_the_hero_stores_it_and_opens_that_day_at_its_next_question(engine, client):
    html = client.get("/journals").text
    action, data = _hero_form(html)
    journal_id = int(re.match(r"/journals/(\d+)/field$", action).group(1))
    # The newest day not looked back at: 9 Sep.
    assert _by_day(engine)["2026-09-09"].id == journal_id
    assert "Look back · 09 Sep 2026" in _text(_block(_main(html), "ask"))
    sent = client.post(action, data=data, follow_redirects=False)
    assert sent.status_code == 303
    assert sent.headers["location"] == f"/journals/{journal_id}"
    name = next(k for k in data if k not in ("csrf_token", "trip_id"))
    with make_session(engine) as sess:
        j = sess.get(m.Journal, journal_id)
        stored = fl.current(sess, journal=j, field=name, trip_id=data["trip_id"])
        assert stored is not None and stored.value == data[name]
    day = client.get(sent.headers["location"]).text
    # The day's story page (TICKET-1390) asks one question at a time: it opens at its next
    # question, never the one just answered.
    step = re.search(r'<section class="card jx-step"[^>]*>(.*?)</section>', day, re.S)
    assert step, "the day opens at its next question"
    shown = re.search(r"<form[^>]*>(.*?)</form>", step.group(1), re.S).group(1)
    trip = re.search(r'name="trip_id" value="([^"]*)"', shown)
    asked = re.search(r'<button[^>]*name="([^"]+)"', shown).group(1)
    assert (trip.group(1) if trip else None, asked) != (data["trip_id"], name)


def test_the_hero_carries_no_script_so_a_tap_works_without_it(client):
    main = _main(client.get("/journals").text)
    assert "<script" not in main
    assert 'type="submit"' in _block(main, "ask")


def test_the_pay_question_is_asked_first_when_the_day_would(engine, client, monkeypatch):
    monkeypatch.setattr(routes_journal.wtp, "ask_here", lambda *a, **k: True)
    # the tab reads the day without writing, through would_ask_here
    monkeypatch.setattr(routes_journal.wtp, "would_ask_here", lambda *a, **k: True)
    html = client.get("/journals").text
    action, data = _hero_form(html)
    assert action.endswith("/wtp") and data.get("answer") == "yes"
    sent = client.post(action, data=data, follow_redirects=False)
    assert sent.status_code == 303


def test_reading_the_tab_marks_no_day_opened_and_stores_nothing(engine, client):
    before = {j.id: j.opened_at for j in _journals(engine)}
    client.get("/journals")
    assert {j.id: j.opened_at for j in _journals(engine)} == before
    with make_session(engine) as sess:
        assert sess.query(m.JournalFieldEntry).count() == 0
        assert sess.query(m.WtpAsked).count() == 0


def test_the_steps_follow_the_day_page_pay_then_day_then_cards():
    from types import SimpleNamespace as NS

    context = {
        "ask_wtp": True,
        "wtp_question": "Pay?",
        "day_questions": [NS(key="k1", text="Did you know?")],
        "day_latest": {},
        "rows": [{"trip_id": "a", "trade": {}}],
        "rest_rows": [],
        "cards": {"a": {"asks": ["exit_how"]}},
        "choice_prompts": {"exit_how": ("How did it end?", (("stop", "At my stop"),))},
        "answers": {"a": {"exit_how": None}},
    }
    name = "services.production.api.routes_journal_tab"
    assert importlib.util.find_spec(name), "the Journal tab's own module"
    tab = importlib.import_module(name)
    kinds = [(s["kind"], s["text"]) for s in tab.steps(context)]
    assert kinds == [("wtp", "Pay?"), ("day", "Did you know?"), ("card", "How did it end?")]


# ---------- Gate 4: Your days ----------


def test_your_days_are_the_last_five_with_weekday_date_net_and_link(engine, client):
    days = _by_day(engine)
    main = _main(client.get("/journals").text)
    card = _section(main, "days")
    links = re.findall(r'<a class="jx-week__day[^"]*" href="([^"]+)">(.*?)</a>', card, re.S)
    # The last five day Journals, oldest first: 3, 4, 7, 8, 9 Sep 2026 (Thu Fri Mon Tue Wed).
    expected = ["2026-09-03", "2026-09-04", "2026-09-07", "2026-09-08", "2026-09-09"]
    assert [href for href, _ in links] == [f"/journals/{days[d].id}" for d in expected]
    words = [_text(inner).split(" ")[:2] for _, inner in links]
    assert words == [["Thu", "3"], ["Fri", "4"], ["Mon", "7"], ["Tue", "8"], ["Wed", "9"]]
    with make_session(engine) as sess:
        from services.production.mirror import loader

        trader = sess.query(m.Trader).filter_by(login_id="fx").one()
        record = loader.load_for(sess, trader)[0]
    nets = {d.trading_day: d.net for d in mx.daily_series(record)}
    for (_, inner), day in zip(links, expected, strict=True):
        written = _text(inner).split(" ")[2]
        # The page writes the day's net from mx.daily_series, as every page writes rupees.
        assert written.lstrip("−+₹").replace(",", "") == str(abs(int(nets[day]))), (day, written)
    assert 'href="/journals/catch-up">Every day ›</a>' in card


def test_a_tick_on_a_day_answered_and_the_next_one_due_outlined(engine, client):
    _answer(engine, "2026-09-03", ["stop"])
    _answer(engine, "2026-09-09", ["stop"])
    card = _section(_main(client.get("/journals").text), "days")
    days = _by_day(engine)
    cells = dict(re.findall(r'href="/journals/(\d+)">(.*?)</a>', card, re.S))
    ticked = {d for d in days if str(days[d].id) in cells and "✓" in cells[str(days[d].id)]}
    assert ticked == {"2026-09-03", "2026-09-09"}
    # The newest day not looked back at is 8 Sep: outlined, and the hero asks it.
    due = re.findall(r'jx-week__day--due" href="/journals/(\d+)"', card)
    assert due == [str(days["2026-09-08"].id)]
    assert "✓ looked back · outlined: next to look back at" in _text(card)


def test_days_worth_a_look_tick_and_fold_to_one_line(engine, client):
    from services.production.api import days_worth_a_look as worth

    # Its own card since 1452 (comment 19318), no longer under Your days.
    worth_days = ["2026-09-04", "2026-09-07", "2026-09-02", "2026-09-09"]
    card = _section(_main(client.get("/journals").text), "worth-card")
    listed = re.findall(r'class="jx-worth__date num">([^<]+)<', card)
    assert listed == ["04 Sep 2026", "07 Sep 2026", "02 Sep 2026", "09 Sep 2026"]
    assert worth.k.JOURNALS_ON_SURFACE == 5 and len(listed) <= 5
    assert "Days worth a look · 0 of 4" in _text(card)
    _answer(engine, "2026-09-02", ["stop"])
    card = _section(_main(client.get("/journals").text), "worth-card")
    assert "Days worth a look · 1 of 4" in _text(card)
    assert card.count("jx-worth__mark--done") == 1
    for day in worth_days:
        _answer(engine, day, ["stop"])
    card = _section(_main(client.get("/journals").text), "worth-card")
    assert "Days worth a look · all 4 looked back at ✓" in _text(card)
    assert 'data-jx="worth"' not in card


def test_every_day_looked_back_at(engine, client):
    for day in _by_day(engine):
        _answer(engine, day, ["stop"])
    ask = _text(_block(_main(client.get("/journals").text), "ask"))
    assert ask.startswith("You've looked back at every day.")
    assert "Your next upload brings new ones, 3 taps each." in ask


# ---------- Gate 5: nothing from Home; no calendar; no tally beside results ----------

HOME_BLOCKS = (
    "Account progress",
    "Know your numbers",
    "Your process",
    "Your focus",
    "What's working",
    "What Scope found",
    "Recently",
)


def test_nothing_from_home_and_no_calendar(client):
    text = _text(_main(client.get("/journals").text))
    for words in HOME_BLOCKS:
        assert words not in text, words
    assert "Mon Tue Wed Thu Fri Sat Sun" not in text
    for word in ("streak", "score", "grade", "Streak", "Score", "Grade"):
        assert word not in text, word


def test_the_reason_tally_beside_results_is_gone(engine, client):
    _answer(engine, "2026-09-07", ["setup"] * 8, field="reason")
    main = _main(client.get("/journals").text)
    assert 'id="said-after"' not in main
    assert "said after the trade" not in _text(main)


def test_signed_out_the_tab_shows_nothing_of_anyone(client):
    client.cookies.clear()
    response = client.get("/journals", follow_redirects=False)
    assert response.status_code == 303 and response.headers["location"] == "/login"


def _luminance(rgb: tuple[float, float, float]) -> float:
    def lin(c: float) -> float:
        c /= 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = (lin(c) for c in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _over(color: str, background: tuple[int, int, int]) -> tuple[float, float, float]:
    found = re.fullmatch(r"rgba\(255,\s*255,\s*255,\s*([.\d]+)\)", color)
    if found:
        a = float(found.group(1))
        return tuple(a * 255 + (1 - a) * c for c in background)  # type: ignore[return-value]
    hexed = color.lstrip("#")
    return tuple(int(hexed[i : i + 2], 16) for i in (0, 2, 4))  # type: ignore[return-value]


def test_small_text_on_the_hero_is_at_least_four_and_a_half_to_one():
    """The hero's lightest blue is the gradient's first stop, #2A4C86 (journal.css); every small
    text colour on it is read from journal.css and measured against it (WCAG's formula)."""
    css = CSS.read_text(encoding="utf-8")
    assert "#2A4C86" in css
    background = (0x2A, 0x4C, 0x86)
    assert "opacity" not in css.split("*/", 1)[1], "no small text is faded with opacity"
    rules = {
        ".jx-hero2 .jx-kpi__basis": None,
        ".jx-hero2 .jx-kpi__k": None,
        ".jx-hero2 .jx-kpi__of": None,
        ".jx-kpi__soon": None,
        ".jx-up2": None,
        ".jx-down2": None,
    }
    for selector in rules:
        found = re.search(re.escape(selector) + r"[^{]*\{[^}]*?color:\s*([^;]+);", css)
        assert found, selector
        rules[selector] = found.group(1).strip()
    for selector, color in rules.items():
        fg = _luminance(_over(color, background))
        bg = _luminance(background)
        ratio = (max(fg, bg) + 0.05) / (min(fg, bg) + 0.05)
        assert ratio >= 4.5, (selector, color, round(ratio, 2))
