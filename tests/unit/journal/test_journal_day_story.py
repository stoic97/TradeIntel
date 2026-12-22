"""TICKET-1390: the Journal day as one story - three taps one at a time before the result, then
the day's story, every trade in a timeline, desktop in two columns.

Gate (approved by rikk, 22 Dec 2026):
1. A day with questions still to answer shows one question at a time: "Before you see how it
   ended", "{i} of {n}" with a progress bar, the trade's time, instrument, side, lots and hold
   (never its result), big answer buttons, and "Skip and see the day". The result, shape and
   trades stay hidden until every question is answered or skipped (as today, TICKET-915).
2. Once open, the day reads top to bottom: the day switcher and its worth-a-look flags; the
   result (net, "{n} trades · {m} made money", the day's shape, "This day / Your usual losing
   day" as two bars); "Your second loss in a row closed at {time}" with before/after net and
   trade counts, when the moment holds; "How the day went".
3. "How the day went" opens with the day's counts as chips, then every trade in opened order as a
   timeline: time, instrument, side, lots, held, net; tags only where it stood out (same side and
   same size never tagged; "closed within 5 min" said once in the chips when it is most of the
   day); his own answers as "You: {answer}"; "Re-live this trade ›" where relive gives one; the
   second-loss marker in place. Six trades show, the rest under "All {n} trades".
4. Below: one line to the tracker, and one primary button "Next day to look back at ›" to the
   newest day he hasn't answered.
5. Desktop: the story left and the timeline right, sticky; the taps one centred column.

Founder rulings: ask, never score (his reason never beside a result: only fields.COUNTED may
stand there); taps only; three taps a day at most; no score, grade or streak.

Every trade is made up. Expected values are worked by hand from the tables below.

DAY (Mon 2 Mar 2026), NIFTY 22000 options bought, 1 lot = 65, times IST:
  a1 09:20-09:23  CE 1 lot  -300   first trade: nothing before it; closed in 3 min (quick)
  a2 09:30-09:50  PE 2 lots -400   after a1 (closed 09:23): 7 min, CE->PE switched, 1->2 bigger
  a3 09:51-09:53  PE 2 lots +200   after a2 (closed 09:50): 1 min (back in within 2 min), PE->PE
                                   same side, 2->2 same size; closed in 2 min (quick)
  a4 10:00-10:30  CE 3 lots +100   after a3 (closed 09:53): 7 min, PE->CE switched, 2->3 bigger
  Day: 4 trades, 2 made money (a3, a4), net -300-400+200+100 = -400.
  Second loss in a row: a1 and a2 both lost, a2 closed 09:50. Before it a1+a2: 2 trades, -700;
  after it a3+a4: 2 trades, +300.
  Chips: switched side 2 (a2, a4); back in within 2 min 1 (a3); went bigger 2 (a2, a4); closed
  within 5 min 2 (a1, a3) - 2 of 4 is not most of the day, so a1 and a3 are each tagged.
TEN EARLIER DAYS (16-27 Feb 2026, weekdays): one trade each, 10:00-10:30 CE 1 lot -100.
  Losing days: the ten at -100 and DAY at -400: 11; their median -100. So "This day" -400 beside
  "Your usual losing day" -100, "Across your 11 losing days."
"""

from __future__ import annotations

import html as htmllib
import re
from datetime import UTC, date, datetime, time, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import select

from services.production.accounts import auth
from services.production.accounts.consent import CURRENT as CONSENT_TEXT
from services.production.db import models as m
from services.production.db.session import make_session
from services.production.journal import generate as gen
from services.production.journal import recency
from services.production.mirror import loader
from services.shared.schemas import scope_v1 as s
from tests.helpers.contracts import give_trips_their_contracts
from tests.helpers.journals import PASSWORD, _sign_in, journals_engine

IST = timezone(timedelta(hours=5, minutes=30))
DAY = date(2026, 3, 2)
TODAY = date(2026, 3, 6)
LOT = 65
MINUS = "\u2212"
EARLIER = [date(2026, 2, d) for d in (16, 17, 18, 19, 20, 23, 24, 25, 26, 27)]

TRADES = (  # trip id, day, opened, closed, option, lots, net
    ("a1", DAY, time(9, 20), time(9, 23), "CE", 1, -300),
    ("a2", DAY, time(9, 30), time(9, 50), "PE", 2, -400),
    ("a3", DAY, time(9, 51), time(9, 53), "PE", 2, 200),
    ("a4", DAY, time(10, 0), time(10, 30), "CE", 3, 100),
    *((f"e{i}", d, time(10, 0), time(10, 30), "CE", 1, -100) for i, d in enumerate(EARLIER)),
)

BUSY = tuple(  # 8 trades, each 2 min, 10 min apart, 1 lot CE: every one closed within 5 min
    (
        f"b{i}",
        DAY,
        time(9 + (20 + 10 * i) // 60, (20 + 10 * i) % 60),
        time(9 + (22 + 10 * i) // 60, (22 + 10 * i) % 60),
        "CE",
        1,
        50 if i % 2 else -50,
    )
    for i in range(8)
)
"""b0 09:20-09:22, b1 09:30-09:32, ... b7 10:30-10:32. Eight trades: six show, two fold."""

PAGE_CSS = Path("services/production/api/static/css/pages/journal.css")


def _at(day: date, clock: time) -> datetime:
    return datetime.combine(day, clock, tzinfo=IST).astimezone(UTC)


def _build(monkeypatch, login: str, trades) -> object:
    monkeypatch.setattr(recency, "today", lambda: TODAY)
    engine = journals_engine()
    with make_session(engine) as sess:
        trader = m.Trader(
            display_name="Fixture",
            login_id=login,
            created_at=datetime.now(UTC),
            password_hash=auth.hash_password(PASSWORD),
            development_data=True,
        )
        sess.add(trader)
        sess.flush()
        raw = m.RawFile(
            trader_id=trader.id,
            sha256="e" * 64,
            original_name="f.csv",
            size=1,
            stored_path="/tmp/f",
            uploaded_at=datetime.now(UTC),
        )
        sess.add(raw)
        sess.flush()
        imp = m.Import(
            trader_id=trader.id,
            raw_file_id=raw.id,
            source_account="A",
            adapter_id="dhan_tradebook_v1",
            adapter_version="1",
            filemap_version="1",
            code_version="fixturesha",
            outcome=s.ImportOutcome.ACCEPTED_PARTIAL_FIELDS,
            rows_in=len(trades) * 2,
            rows_parsed=len(trades) * 2,
            rows_excluded=0,
            fees_available=False,
            version_no=1,
            trips_reconstructed=len(trades),
            density_default_unit="day",
            export_date=TODAY.isoformat(),
            created_at=datetime.now(UTC),
        )
        sess.add(imp)
        sess.flush()
        for trip_id, day, opened, closed, kind, lots, net in trades:
            sess.add(
                m.Trip(
                    import_id=imp.id,
                    trip_id=trip_id,
                    trading_day=day.isoformat(),
                    exchange="NSE",
                    symbol="NIFTY",
                    segment="OPT",
                    direction="LONG",
                    option_type=kind,
                    strike=Decimal(22000),
                    entry_ts=_at(day, opened),
                    exit_ts=_at(day, closed),
                    quantity=lots * LOT,
                    entry_price=Decimal(100),
                    exit_price=Decimal(100),
                    gross=Decimal(net),
                    fees=Decimal(0),
                    net=Decimal(net),
                    fees_available=False,
                    risk_unit_source=s.RiskUnitSourceV1.PREMIUM_PAID,
                    held_to_expiry=False,
                )
            )
        give_trips_their_contracts(sess, imp)
        sess.add(
            m.ConsentEvent(
                trader_id=trader.id,
                purpose=s.ConsentPurpose.DIAGNOSIS,
                scope="v1",
                terms_version=CONSENT_TEXT.version,
                granted=True,
                at=datetime.now(UTC),
                method="web",
                wording_shown="x" * 100,
            )
        )
        sess.commit()
        trips, current = loader.load_for(sess, trader)
        gen.generate(sess, trader=trader, imp=current, trips=trips, preference=s.JournalUnit.DAY)
        sess.commit()
    return engine


@pytest.fixture()
def engine(monkeypatch):
    return _build(monkeypatch, "daystory", TRADES)


@pytest.fixture()
def client(engine):
    return _sign_in("daystory")


@pytest.fixture()
def busy(monkeypatch):
    engine = _build(monkeypatch, "daystorybusy", BUSY)
    return engine, _sign_in("daystorybusy")


def _journal(engine, day: date) -> m.Journal:
    with make_session(engine) as sess:
        return sess.scalars(
            select(m.Journal).where(
                m.Journal.period_start == day.isoformat(), m.Journal.period_end == day.isoformat()
            )
        ).one()


def _main(html: str) -> str:
    return html.split("<main", 1)[1].split("</main>", 1)[0]


def _text(fragment: str) -> str:
    return htmllib.unescape(" ".join(re.sub(r"<[^>]+>", " ", fragment).split()))


def _section(html: str, cls: str) -> str:
    found = re.search(rf'<section class="card {cls}"[^>]*>(.*?)</section>', _main(html), re.S)
    return found.group(1) if found else ""


def _step_form(html: str) -> tuple[str, dict[str, str]] | None:
    """The one step's form: its action and what its first chip posts, or None."""
    step = _section(html, "jx-step")
    form = re.search(r'<form[^>]*action="([^"]+)"[^>]*>(.*?)</form>', step, re.S)
    if not form:
        return None
    data = dict(re.findall(r'<input type="hidden" name="([^"]+)" value="([^"]*)"', form.group(2)))
    name, value = re.search(r'<button[^>]*name="([^"]+)" value="([^"]+)"', form.group(2)).groups()
    data[name] = value
    return form.group(1), data


def _answer_all(client, journal_id: int) -> list[dict[str, str]]:
    """Tap the first answer of each step until the day opens; what was posted, in order."""
    posted = []
    for _ in range(6):
        html = client.get(f"/journals/{journal_id}").text
        form = _step_form(html)
        if form is None:
            return posted
        action, data = form
        assert client.post(action, data=data, follow_redirects=False).status_code == 303
        posted.append(data)
    raise AssertionError("the day never opened")


def _timeline(html: str) -> list[str]:
    return [
        _text(row)
        for row in re.findall(r'<li class="jx-tl__trade"[^>]*>(.*?)</li>', _main(html), re.S)
    ]


# ---------- gate 1: one question at a time, the result hidden ----------


def test_a_day_with_questions_asks_one_at_a_time_before_the_result(engine, client):
    html = client.get(f"/journals/{_journal(engine, DAY).id}").text
    step = _text(_section(html, "jx-step"))
    assert step.startswith("Before you see how it ended")
    n = int(re.search(r"1 of (\d+)", step).group(1))
    assert 1 <= n <= 3, "three taps a day at most"
    assert 'role="progressbar"' in _section(html, "jx-step")
    assert len(re.findall(r"<form", _section(html, "jx-step"))) == 1, "one question at a time"
    assert "Skip and see the day" in step
    # the trade's time, instrument and hold, never its result
    assert re.search(r"\d\d:\d\d · NIFTY 22000 (CE|PE) .*held \d+ min", step)
    assert "₹" not in step


def test_the_result_shape_and_trades_stay_hidden_until_answered(engine, client):
    html = _main(client.get(f"/journals/{_journal(engine, DAY).id}").text)
    assert "The day" not in _text(html).split("Your day opens")[0].replace("Before you", "")
    for hidden in ("How the day went", "daychart", "jx-result", "jx-tl__trade", "Your tracker"):
        assert hidden not in html
    assert "₹" not in _text(html)
    assert "Your day opens after" in _text(html)


def test_skip_and_see_the_day_opens_it(engine, client):
    journal_id = _journal(engine, DAY).id
    html = client.get(f"/journals/{journal_id}").text
    href = htmllib.unescape(re.search(r'href="([^"]+)">Skip and see the day', _main(html)).group(1))
    opened = client.get(href).text
    assert "How the day went" in opened and "jx-step" not in _main(opened)


def test_each_tap_posts_without_javascript_and_comes_back_to_the_day(engine, client):
    journal_id = _journal(engine, DAY).id
    html = client.get(f"/journals/{journal_id}").text
    assert "<script" not in _main(html)
    action, data = _step_form(html)
    response = client.post(action, data=data, follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == f"/journals/{journal_id}"


def test_the_day_opens_after_at_most_three_taps(engine, client):
    journal_id = _journal(engine, DAY).id
    posted = _answer_all(client, journal_id)
    assert 1 <= len(posted) <= 3
    html = client.get(f"/journals/{journal_id}").text
    assert "jx-step" not in _main(html)
    assert "How the day went" in html


# ---------- gate 2: the day, top to bottom ----------


def test_the_open_day_reads_top_to_bottom(engine, client):
    journal_id = _journal(engine, DAY).id
    _answer_all(client, journal_id)
    main = _main(client.get(f"/journals/{journal_id}").text)
    order = [
        main.index('class="jx-days"'),
        main.index('class="jx-flags"'),
        main.index('class="card jx-result"'),
        main.index('class="card jx-split"'),
        main.index("How the day went"),
        main.index("jx-trackline"),
        main.index("Next day to look back at"),
    ]
    assert order == sorted(order)
    assert "Monday" in _text(main.split('class="jx-days"')[1].split("</nav>")[0])
    assert re.search(r'<a class="jx-flag" href="[^"]+">[^<]+</a>', main), "worth-a-look flag"


def test_the_result_is_the_days_net_count_shape_and_usual_losing_day(engine, client):
    journal_id = _journal(engine, DAY).id
    _answer_all(client, journal_id)
    result = _section(client.get(f"/journals/{journal_id}").text, "jx-result")
    text = _text(result)
    assert text.startswith(f"The day {MINUS}₹400 4 trades · 2 made money")
    assert "daychart" in result
    assert f"This day {MINUS}₹400" in text
    assert f"Your usual losing day {MINUS}₹100" in text
    assert "Across your 11 losing days." in text


def test_the_turn_after_the_second_loss_in_a_row(engine, client):
    journal_id = _journal(engine, DAY).id
    _answer_all(client, journal_id)
    text = _text(_section(client.get(f"/journals/{journal_id}").text, "jx-split"))
    assert text == (
        f"Your second loss in a row closed at 09:50 Before it {MINUS}₹700 2 trades"
        " After it +₹300 2 trades"
    )


# ---------- gate 3: how the day went ----------


def test_the_chips_count_the_day(engine, client):
    journal_id = _journal(engine, DAY).id
    _answer_all(client, journal_id)
    chips = re.search(
        r'<p class="jx-pchips">(.*?)</p>', client.get(f"/journals/{journal_id}").text, re.S
    )
    assert _text(chips.group(1)) == (
        "2× switched side 1× back in within 2 min 2× went bigger 2× closed within 5 min"
    )


def test_every_trade_in_opened_order_marked_only_where_it_stood_out(engine, client):
    journal_id = _journal(engine, DAY).id
    html = client.get(f"/journals/{journal_id}?then=day").text
    rows = _timeline(html)
    assert len(rows) == 4
    assert rows[0].startswith(f"09:20 NIFTY 22000 CE {MINUS}₹300")
    assert rows[1].startswith(f"09:30 NIFTY 22000 PE {MINUS}₹400")
    assert rows[2].startswith("09:51 NIFTY 22000 PE +₹200")
    assert rows[3].startswith("10:00 NIFTY 22000 CE +₹100")
    assert "1 lot · held 3 min" in rows[0] and "3 lots · held 30 min" in rows[3]
    assert "Closed within 5 min" in rows[0]
    for words in ("Switched side", "7 min after the last close", "Bigger size: 2 after 1"):
        assert words in rows[1]
    assert "1 min after the last close" in rows[2] and "Closed within 5 min" in rows[2]
    for words in ("Switched side", "7 min after the last close", "Bigger size: 3 after 2"):
        assert words in rows[3]
    for row in rows:
        assert "Same side" not in row and "Same size" not in row


def test_the_second_loss_marker_sits_before_the_first_trade_after_it(engine, client):
    html = _main(client.get(f"/journals/{_journal(engine, DAY).id}?then=day").text)
    marker = html.index("jx-tl__moment")
    assert html.index('id="trade-a2"') < marker < html.index('id="trade-a3"')


def test_his_answers_show_as_you_and_never_his_reason_beside_a_result(engine, client):
    journal_id = _journal(engine, DAY).id
    posted = _answer_all(client, journal_id)
    rows = dict(
        zip(
            ["a1", "a2", "a3", "a4"],
            _timeline(client.get(f"/journals/{journal_id}").text),
            strict=True,
        )
    )
    labels = {
        "stop": "At my stop",
        "price": "A price I set",
        "yes": "Yes",
    }  # first chips, fields.py
    for data in posted:
        trip = data.get("trip_id")
        if "exit_how" in data:
            assert f"You: {labels[data['exit_how']]}" in rows[trip]
    reasons = (
        "My setup",
        "Saw it moving",
        "Win back",
        "Someone's call",
        "Just wanted",
    )  # fields.py
    for row in rows.values():
        for said in re.findall(r"You: ([^·]+?)(?= You:|$)", row):
            assert not said.startswith(reasons), f"a reason beside a result: {said}"
    assert any("reason" in d for d in posted), "the fixture asks the reason, so the rule is walked"


def test_six_trades_show_and_the_rest_fold_under_all_n_trades(busy):
    engine, client = busy
    main = _main(client.get(f"/journals/{_journal(engine, DAY).id}?then=day").text)
    shown, fold = main.split('<details class="jx-more"', 1)
    assert shown.count('class="jx-tl__trade"') == 6
    assert re.search(r"<summary[^>]*>All 8 trades</summary>", fold)
    assert fold.count('class="jx-tl__trade"') == 2


def test_a_link_to_a_folded_trade_opens_the_fold(busy):
    """A link to a trade past the sixth (?trade=, as the old page's) opens "All 8 trades"."""
    engine, client = busy
    journal_id = _journal(engine, DAY).id
    fold = r'<details class="jx-more"( open)?>'
    shut = re.search(fold, client.get(f"/journals/{journal_id}?then=day").text)
    opened = re.search(fold, client.get(f"/journals/{journal_id}?then=day&trade=b7").text)
    assert shut.group(1) is None and opened.group(1) == " open"


def test_closed_within_5_min_is_said_once_when_it_is_most_of_the_day(busy):
    engine, client = busy
    html = client.get(f"/journals/{_journal(engine, DAY).id}?then=day").text
    chips = _text(re.search(r'<p class="jx-pchips">(.*?)</p>', html, re.S).group(1))
    assert "8× closed within 5 min" in chips
    assert not any("Closed within 5 min" in row for row in _timeline(html))


# ---------- gate 4: the tracker line and the next day ----------


def test_the_tracker_line_says_what_this_day_added_and_how_many_more(engine, client):
    journal_id = _journal(engine, DAY).id
    posted = _answer_all(client, journal_id)
    ended = sum(1 for d in posted if d.get("exit_how") in ("stop", "target", "closed"))
    html = client.get(f"/journals/{journal_id}").text
    line = _text(re.search(r'<a class="card jx-trackline"[^>]*>(.*?)</a>', html, re.S).group(1))
    assert f"This day added {len(posted)} answer" in line
    assert f"{10 - ended} more answer" in line and "your tracker starts" in line


def test_one_primary_button_to_the_newest_day_he_has_not_answered(engine, client):
    journal_id = _journal(engine, DAY).id
    _answer_all(client, journal_id)
    main = _main(client.get(f"/journals/{journal_id}").text)
    buttons = re.findall(r'<a class="btn btn--primary[^"]*" href="([^"]+)">([^<]+)</a>', main)
    assert buttons == [
        (f"/journals/{_journal(engine, EARLIER[-1]).id}", "Next day to look back at ›")
    ]


# ---------- gate 5: desktop in two columns, no sideways scroll ----------


def test_desktop_story_left_timeline_right_sticky(engine, client):
    main = _main(client.get(f"/journals/{_journal(engine, DAY).id}?then=day").text)
    left, right = main.split('<div class="jx-daygrid__side">', 1)
    assert 'class="card jx-result"' in left.split('<div class="jx-daygrid__main">', 1)[1]
    assert "How the day went" in right
    css = PAGE_CSS.read_text(encoding="utf-8")
    desktop = css.split("@media (min-width: 900px)", 1)[1]
    assert re.search(
        r"\.jx-daygrid \{ grid-template-columns: minmax\(0, [\d.]+fr\) minmax\(0, 1fr\)", desktop
    )
    assert re.search(r"\.jx-daygrid__side \{ position: sticky;", desktop)
    assert re.search(
        r"\.jx--day \.jx-step, \.jx--day \.jx-locked \{ max-width: 640px;[^}]*margin-inline: auto",
        css,
    )


# ---------- what must never be on the day ----------


def test_no_score_grade_streak_or_homes_last_session(engine, client):
    journal_id = _journal(engine, DAY).id
    for url in (f"/journals/{journal_id}", f"/journals/{journal_id}?then=day"):
        text = _text(_main(client.get(url).text)).lower()
        for word in ("score", "grade", "streak", "your last session", "<textarea"):
            assert word not in text
        assert "<textarea" not in client.get(url).text
