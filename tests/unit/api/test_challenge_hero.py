"""TICKET-1398: the challenge hero, running and done (epic 1395).

Gate (from the ticket, numbered as it numbers them):
1. Running: "Your challenge · from {date}", "Day {n} of {length}", each rule on its own line
   (with "A day counts as broken if any of these is broken that day." when 2 or 3), the tally
   "{k} kept · {b} broken · {t} no trades" from ``challenge.progress`` (a no-trades day said as
   such, never folded into "kept"), "Next trading day" with its rules, "Your next upload fills
   day {n+1} ({date})", and "Stop the challenge" (``/challenge/stop``).
2. The track: one box per day, ✓ kept / × broken / – no trades / its number while not in a file
   yet, each with its date; a kept or broken day opens that day's Journal page; colour is never
   the only signal. A day whose Journal page asks before it shows the trades opens
   ``/mirror/day/<date>`` instead ("a figure opens its evidence", 1405 option (a)).
3. Done: "{k} of {k+b} trading days kept" (the tally under it only when a day had no trades);
   no broken day: "Not broken once. Ready for 20 days?" with "Go for 20 days ›"; else "Ten more
   days, and the number to beat is {k} kept." with "Try 10 days again · beat {k} ›"; "Add a
   second/third rule" under three; "Change the rule"; "Share your card" (``/challenge/share``).
4. Starting again from done starts a new challenge on the same rules (or 20 days) in one tap,
   through the one-tap start's path (``/challenge/begin``).
5. (phone and desktop on staging, by someone who did not build it: not a test.)

The record is tests.helpers.read_again (made up): FILE has two NIFTY option trades a day on Tue
02, Wed 03 and Thu 04 Jan 2024; A_LATER_FILE adds a third on Thu 04 Jan. Every count below is
worked by hand from those rows and the NSE calendar (Mon 25 Dec 2023 closed).
"""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime

import pytest
from sqlalchemy import select

from services.production.api import routes_challenge, routes_journal
from services.production.db import models as m
from services.production.db.session import make_session
from tests.helpers.challenge import token
from tests.helpers.read_again import A_LATER_FILE, send
from tests.helpers.read_again import words as _words


def words(page: str) -> str:
    return re.sub(r"\s+", " ", _words(page)).replace(" .", ".").strip()


def _add(engine, kind: str, value: int) -> int:
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader)).one()
        row = m.RuleDeclaration(
            trader_id=trader.id,
            text="x",
            declared_at=datetime(2023, 12, 1, tzinfo=UTC),
            factor=kind,
            value=value,
            applies_from="2023-12-01",
            applies_to=None,
            screen="standing",
        )
        sess.add(row)
        sess.commit()
        return row.id


def _challenge(engine, rule_ids: list[int], start: str) -> None:
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader)).one()
        cal = routes_challenge._Calendar.at_start(sess, trader)
        sess.add(
            m.Challenge(
                trader_id=trader.id,
                rule_ids=json.dumps(rule_ids),
                length=10,
                start_day=start,
                started_at=datetime(2023, 11, 30, tzinfo=UTC),
                main_exchange=cal.exchange,
                main_sessions=cal.stored_sessions,
            )
        )
        sess.commit()


def _hero(page: str) -> str:
    found = re.search(r'<section[^>]*class="[^"]*rx-hero[^"]*".*?</section>', page, re.DOTALL)
    assert found, "no hero"
    return found.group(0)


def _boxes(hero: str) -> list[str]:
    return re.findall(r'<li class="rx-track__day[^"]*">.*?</li>', hero, re.DOTALL)


def _challenges(engine) -> list[m.Challenge]:
    with make_session(engine) as sess:
        return list(sess.scalars(select(m.Challenge).order_by(m.Challenge.id)))


BANNED = ("streak", "score", "grade", "rank", "badge", "level", "perfect", "failed", "₹")


# ---------- gate 1: running ----------
# From Mon 01 Jan 2024 his file runs to Thu 04 Jan: four days in a file. 01 Jan: no trades.
# 02, 03, 04 Jan: two trades each. "At most 1 trade in a day" broke on each; "at most 2" kept.


@pytest.fixture()
def running_one(client, engine):
    send(client)
    _challenge(engine, [_add(engine, "most_trades", 1)], "2024-01-01")
    return _hero(client.get("/rules").text)


def test_running_says_its_start_its_day_its_rule_and_the_honest_tally(running_one):
    said = words(running_one)
    assert "Your challenge · from 01 Jan 2024" in said
    assert "Day 4 of 10" in said
    assert "0 kept · 3 broken · 1 no trades" in said
    assert "At most 1 trade in a day" in said
    # one rule: no "any of these" line
    assert "A day counts as broken if any of these is broken that day." not in said


def test_before_its_first_day_is_in_a_file_it_says_when_it_starts_never_day_0(client, engine):
    """A new challenge never reads "Day 0 of 10": until a day of it is in a file, the count line
    says its first trading day. The file ends Thu 04 Jan 2024; this one starts Fri 05 Jan."""
    send(client)
    _challenge(engine, [_add(engine, "most_trades", 2)], "2024-01-05")
    hero = _hero(client.get("/rules").text)
    said = words(hero)
    assert "Starts 05 Jan 2024" in said
    assert "Day 0" not in said and not re.search(r"Day \d+ of", said)
    # the rest of the running state stays
    assert "Your challenge · from 05 Jan 2024" in said
    assert "Next trading day At most 2 trades in a day" in said
    assert "Your next upload fills day 1 (05 Jan 2024)." in said
    assert "Stop the challenge" in said


def test_from_the_first_filed_day_it_counts_days(client, engine):
    """Started Thu 04 Jan 2024, the file's last day: one day in a file, "Day 1 of 10"."""
    send(client)
    _challenge(engine, [_add(engine, "most_trades", 2)], "2024-01-04")
    said = words(_hero(client.get("/rules").text))
    assert "Day 1 of 10" in said and "Starts" not in said


def test_a_no_trades_day_is_never_folded_into_kept(client, engine):
    send(client)
    _challenge(engine, [_add(engine, "most_trades", 2)], "2024-01-01")
    said = words(_hero(client.get("/rules").text))
    # 02, 03, 04 Jan kept; 01 Jan no trades: 3 kept, not 4
    assert "3 kept · 0 broken · 1 no trades" in said
    assert "4 kept" not in said


def test_next_trading_day_its_rules_the_day_the_next_upload_fills_and_stop(running_one):
    said = words(running_one)
    assert re.search(r"Next trading day At most 1 trade in a day", said)
    # day 5 is Fri 05 Jan 2024
    assert "Your next upload fills day 5 (05 Jan 2024)." in said
    form = re.search(r'<form[^>]*action="/challenge/stop".*?</form>', running_one, re.DOTALL)
    assert form and 'name="csrf_token"' in form.group(0)
    assert "Stop the challenge" in words(form.group(0))


def test_two_rules_each_on_its_own_line_with_the_any_of_these_line(client, engine):
    send(client)
    one, two = _add(engine, "most_trades", 2), _add(engine, "most_lots", 4)
    _challenge(engine, [one, two], "2024-01-01")
    hero = _hero(client.get("/rules").text)
    rules = re.search(r'<ul class="rx-rule">(.*?)</ul>', hero, re.DOTALL)
    assert rules and len(re.findall(r"<li>", rules.group(1))) == 2
    assert "A day counts as broken if any of these is broken that day." in words(hero)


def test_running_prints_no_grade_no_streak_and_no_rupee(running_one):
    said = words(running_one).lower()
    for word in BANNED:
        assert not re.search(rf"\b{re.escape(word)}" if word != "₹" else "₹", said), word


# ---------- gate 2: the track ----------


def test_the_track_has_a_box_per_day_each_said_in_words_not_only_colour(running_one):
    boxes = _boxes(running_one)
    assert len(boxes) == 10
    marks = [re.search(r'rx-track__mark"[^>]*>([^<]*)<', b).group(1) for b in boxes]
    # 01 Jan no trades, 02-04 broken, then days 5..10 not in a file yet
    assert marks == ["–", "×", "×", "×", "5", "6", "7", "8", "9", "10"]
    dates = [re.search(r'rx-track__date"[^>]*>([^<]*)<', b).group(1) for b in boxes]
    assert dates[:5] == ["01 Jan", "02 Jan", "03 Jan", "04 Jan", "05 Jan"]
    labels = [re.search(r'aria-label="([^"]*)"', b).group(1) for b in boxes]
    assert labels[0] == "01 Jan 2024: no trades"
    assert labels[1].startswith("02 Jan 2024: broken")
    assert labels[4] == "05 Jan 2024: not in a file yet"
    assert "✓ kept · × broken · – no trades · tap a day to see its trades" in words(running_one)


def test_a_kept_or_broken_day_opens_its_journal_day_and_no_other_day_links(
    client, engine, monkeypatch
):
    """02 and 03 Jan have their own Journal day (made on upload); with none asking before its
    trades, each of those boxes opens its Journal day. 04 Jan, his file's last day, has no
    Journal of its own on this record: its box opens the day page, which shows its trades."""
    send(client)
    _challenge(engine, [_add(engine, "most_trades", 1)], "2024-01-01")
    monkeypatch.setattr(routes_journal, "_at_the_door", lambda *a: False)
    with make_session(engine) as sess:
        days = {
            j.period_start: j.id
            for j in sess.scalars(select(m.Journal))
            if j.period_start == j.period_end
        }
    assert {"2024-01-02", "2024-01-03"} <= set(days)
    boxes = _boxes(_hero(client.get("/rules").text))
    hrefs = [re.search(r'<a[^>]*href="([^"]*)"', b) for b in boxes]
    assert hrefs[0] is None and all(h is None for h in hrefs[4:])
    for day, h in zip(("2024-01-02", "2024-01-03", "2024-01-04"), hrefs[1:4], strict=True):
        want = f"/journals/{days[day]}" if day in days else f"/mirror/day/{day}"
        assert h is not None and h.group(1) == want, day
        assert client.get(h.group(1)).status_code == 200, day


def test_a_day_whose_journal_asks_first_opens_the_day_page(client, engine, monkeypatch):
    """1405 option (a): a Journal day that asks before it shows the trades is not where a box
    sends him; the day page, which always shows them, is."""
    send(client)
    _challenge(engine, [_add(engine, "most_trades", 1)], "2024-01-01")
    monkeypatch.setattr(routes_journal, "_at_the_door", lambda *a: True)
    boxes = _boxes(_hero(client.get("/rules").text))
    hrefs = [re.search(r'<a[^>]*href="([^"]*)"', b).group(1) for b in boxes[1:4]]
    assert hrefs == ["/mirror/day/2024-01-02", "/mirror/day/2024-01-03", "/mirror/day/2024-01-04"]
    for h in hrefs:
        assert "NIFTY" in client.get(h).text, h


# ---------- gate 3: done ----------
# From Thu 21 Dec 2023: 21, 22, 26, 27, 28, 29 Dec, 01, 02, 03, 04 Jan (25 Dec closed): ten
# days, all in the file, so it is finished. Trades on 02, 03, 04 Jan only: seven days with none.


def test_done_with_no_broken_day_offers_twenty_days(client, engine):
    send(client)
    rid = _add(engine, "most_trades", 2)
    _challenge(engine, [rid], "2023-12-21")
    hero = _hero(client.get("/rules").text)
    said = words(hero)
    assert 'data-state="done"' in hero
    assert "Your challenge · done" in said
    assert "3 of 3 trading days kept" in said
    assert "3 kept · 0 broken · 7 no trades" in said  # a day had no trades: the tally shows
    assert "Not broken once. Ready for 20 days?" in said
    assert "Go for 20 days ›" in said
    assert "Try 10 days again" not in said
    assert "Add a second rule" in said and "Change the rule" in said
    assert "Share your card" in said
    share = re.search(r'<form[^>]*action="/challenge/share".*?</form>', hero, re.DOTALL)
    assert share and "Share your card" in words(share.group(0))


def test_done_with_a_broken_day_names_the_number_to_beat(client, engine):
    send(client, A_LATER_FILE)
    rid = _add(engine, "most_trades", 2)
    _challenge(engine, [rid], "2023-12-21")
    said = words(_hero(client.get("/rules").text))
    # 02, 03 Jan: two trades, kept; 04 Jan: three trades, broken
    assert "2 of 3 trading days kept" in said
    assert "2 kept · 1 broken · 7 no trades" in said
    assert "Ten more days, and the number to beat is 2 kept." in said
    assert "Try 10 days again · beat 2 ›" in said
    assert "Go for 20 days" not in said and "Not broken once" not in said


def test_done_with_no_day_without_trades_shows_no_tally(client, engine, monkeypatch):
    """The tally under "{k} of {m}" shows only when a day had no trades: with every day traded
    the line alone says it."""
    send(client)
    rid = _add(engine, "most_trades", 2)
    _challenge(engine, [rid], "2023-12-21")
    from services.production.rules import challenge as C

    real = C.progress

    def every_day_traded(days, rules, trips, last, length=None):
        p = real(days, rules, trips, last, length)
        return C.Progress(
            p.length,
            [C.Day(d.day, C.KEPT if d.state == C.NO_TRADES else d.state) for d in p.days],
            p.rules,
        )

    monkeypatch.setattr(C, "progress", every_day_traded)
    hero = _hero(client.get("/rules").text)
    assert "10 of 10 trading days kept" in words(hero)
    assert "data-tally" not in hero


def test_done_with_three_rules_offers_no_more_rules(client, engine):
    send(client)
    ids = [
        _add(engine, "most_trades", 2),
        _add(engine, "most_lots", 4),
        _add(engine, "most_lots", 5),
    ]
    _challenge(engine, ids, "2023-12-21")
    said = words(_hero(client.get("/rules").text))
    assert "Add a" not in said
    assert "A day counts as broken if any of these is broken that day." in said


def test_done_with_two_rules_offers_a_third(client, engine):
    send(client)
    _challenge(engine, [_add(engine, "most_trades", 2), _add(engine, "most_lots", 4)], "2023-12-21")
    said = words(_hero(client.get("/rules").text))
    assert "Add a third rule" in said and "Add a second rule" not in said


def test_done_prints_no_grade_no_streak_and_no_rupee(client, engine):
    send(client, A_LATER_FILE)
    _challenge(engine, [_add(engine, "most_trades", 2)], "2023-12-21")
    said = words(_hero(client.get("/rules").text)).lower()
    for word in BANNED:
        assert not re.search(rf"\b{re.escape(word)}" if word != "₹" else "₹", said), word


def test_a_stopped_challenge_leaves_the_hero_to_the_start(client, engine):
    send(client)
    _challenge(engine, [_add(engine, "most_trades", 2)], "2024-01-01")
    client.post("/challenge/stop", data={"csrf_token": token(client)})
    hero = _hero(client.get("/rules").text)
    assert 'data-state="start"' in hero


# ---------- gate 4: again, in one tap ----------


def _again(client, engine) -> None:
    form = re.search(
        r'<form[^>]*action="/challenge/begin"[^>]*class="rx-again".*?</form>',
        _hero(client.get("/rules").text),
        re.DOTALL,
    )
    assert form, "no one-tap again"
    data: dict = {"rule": re.findall(r'name="rule" value="(\d+)"', form.group(0))}
    for name in ("csrf_token", "length"):
        data[name] = re.search(rf'name="{name}" value="([^"]+)"', form.group(0)).group(1)
    r = client.post("/challenge/begin", data=data, follow_redirects=False)
    assert r.status_code == 303


def test_go_for_20_days_starts_20_on_the_same_rules_in_one_tap(client, engine):
    send(client)
    one, two = _add(engine, "most_trades", 2), _add(engine, "most_lots", 4)
    _challenge(engine, [one, two], "2023-12-21")
    assert "Not broken once" in words(_hero(client.get("/rules").text))
    rules_before = _rules(engine)
    _again(client, engine)
    first, new = _challenges(engine)
    assert first.ended_how == "finished"
    assert json.loads(new.rule_ids) == [one, two]
    assert new.length == 20 and new.ended_at is None
    assert _rules(engine) == rules_before  # nothing saved but the challenge
    assert 'data-state="running"' in _hero(client.get("/rules").text)


def test_try_again_starts_ten_more_days_on_the_same_rule(client, engine):
    send(client, A_LATER_FILE)
    rid = _add(engine, "most_trades", 2)
    _challenge(engine, [rid], "2023-12-21")
    _again(client, engine)
    _first, new = _challenges(engine)
    assert json.loads(new.rule_ids) == [rid] and new.length == 10


def test_again_with_someone_elses_or_no_rule_is_refused(client, engine):
    send(client)
    rid = _add(engine, "most_trades", 2)
    _challenge(engine, [rid], "2023-12-21")
    client.get("/rules")  # finishes it
    csrf = token(client, "/rules")
    # (a rule named twice counts once, as on the challenge page)
    for rules in (["999"], ["x"], ["1", "2", "3", "4"]):
        r = client.post(
            "/challenge/begin", data={"rule": rules, "length": "10", "csrf_token": csrf}
        )
        assert r.status_code == 400, rules
    assert len(_challenges(engine)) == 1


def _rules(engine) -> list[int]:
    with make_session(engine) as sess:
        return list(sess.scalars(select(m.RuleDeclaration.id).order_by(m.RuleDeclaration.id)))
