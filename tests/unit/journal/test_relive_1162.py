"""TICKET-1162: re-live one of his own trades, bar by bar with the future hidden, then one tap.

Gate (approved by rikk, 3 Dec 2026):
1. From a Journal trade card whose underlying has stored 1-minute bars for that day, "Re-live
   this trade" opens the underlying's bars up to his entry minute, with his entry marked. Each
   "Next bar" shows one more closed bar. Nothing after the bar on screen is sent to the page: a
   test reads the response at each step and finds no later bar.
2. His exit is marked when its bar is reached. After that, the rest of the day can be shown.
3. At the end, one question, three chips: "Would you take it again?" Yes · No · Not sure. Kept as
   a Journal answer on that trade (a new field in fields.CHOICES), stamped after_close, never
   counted against the trade's result.
4. It works with JavaScript off: each step is a plain link or form post. The bars are drawn with
   the one day chart component (the market chart, 1000), not a second one.
5. A test on a made-up trade over a made-up bar file walks it from the entry to the end.

Every trade and bar here is made up. The words are typed from the gate, not read back from the
module that renders them. Bar i of the day (09:15 + i minutes) opens at 20000 + 10i, so every
bar's prices are its own and a later bar's can be looked for on the page.
"""

from __future__ import annotations

import html as htmllib
import re
from datetime import UTC, date, datetime, time, timedelta, timezone
from decimal import Decimal
from itertools import pairwise
from pathlib import Path

import pytest
from sqlalchemy import select

from services.production.accounts import auth
from services.production.accounts.consent import CURRENT as CONSENT_TEXT
from services.production.api import formatting
from services.production.db import models as m
from services.production.db.session import make_session
from services.production.journal import fields as fl
from services.production.journal import generate as gen
from services.production.journal import recency, taps
from services.production.mirror import loader
from services.shared.market import day_store as ds
from services.shared.market import series as ms
from services.shared.schemas import scope_v1 as s
from tests.helpers.contracts import give_trips_their_contracts
from tests.helpers.journals import CSRF, PASSWORD, _sign_in, journals_engine

IST = timezone(timedelta(hours=5, minutes=30))
HEADER = b"timestamp,open,high,low,close,volume\n"
DAY, NO_BARS_DAY = date(2026, 3, 2), date(2026, 3, 3)
TODAY = date(2026, 12, 4)
OPEN, CLOSE = time(9, 15), time(15, 30)
ENTRY, EXIT = time(10, 30), time(10, 37)
BARS_BEFORE_ENTRY = 75  # 09:15 to 10:29
BARS_TO_EXIT = 83  # 09:15 to 10:37, the exit's own bar included
WINDOW = 60
"""While stepping, only the latest 60 bars are drawn (rikk, 4 Dec 2026: a whole day of one-minute
candles is about a pixel each at 390 px). Typed from the ruling, not read from the module."""
BARS_IN_DAY = 375  # 09:15 to 15:29


def _bar(i: int) -> tuple[int, int, int, int]:
    o = 20000 + 10 * i
    # Ends in 0, 6, 8 and 3: no two bars share a price, and the chart's middle axis label (ends
    # in 2 or 7) is never one either.
    return o, o + 6, o - 2, o + 3


def _rows(day: date) -> list[bytes]:
    out, t = [], datetime.combine(day, OPEN)
    for i in range(BARS_IN_DAY):
        o, h, low, c = _bar(i)
        out.append(f"{t + timedelta(minutes=i):%Y-%m-%d %H:%M:%S},{o},{h},{low},{c},10\n".encode())
    return out


def _at(day: date, clock: time) -> datetime:
    return datetime.combine(day, clock, tzinfo=IST).astimezone(UTC)


TRADES = (  # trip id, day, opened, closed, net
    ("r1", DAY, ENTRY, EXIT, 500),
    ("r2", NO_BARS_DAY, ENTRY, time(9, 40), -200),
)


@pytest.fixture()
def market(tmp_path: Path, monkeypatch):
    root = tmp_path / "market"
    store = ds.DayStore(root / "NIFTY", "NIFTY")
    store.put(DAY, HEADER, _rows(DAY))
    store.save(
        serves=("NIFTY",),
        source="made up for a test",
        roll="",
        clock=ms.CLOCK,
        interval="1 minute",
        built=date(2026, 3, 20),
    )
    monkeypatch.setenv("SCOPE_MARKET_DIR", str(root))
    monkeypatch.setattr(recency, "today", lambda: TODAY)
    return root


@pytest.fixture()
def engine(market):
    engine = journals_engine()
    with make_session(engine) as sess:
        trader = m.Trader(
            display_name="Fixture",
            login_id="relive",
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
            rows_in=2,
            rows_parsed=2,
            rows_excluded=0,
            fees_available=False,
            version_no=1,
            trips_reconstructed=2,
            density_default_unit="day",
            export_date="2026-03-10",
            created_at=datetime.now(UTC),
        )
        sess.add(imp)
        sess.flush()
        for trip_id, day, opened, closed, net in TRADES:
            sess.add(
                m.Trip(
                    import_id=imp.id,
                    trip_id=trip_id,
                    trading_day=day.isoformat(),
                    exchange="NSE",
                    symbol="NIFTY",
                    segment="OPT",
                    direction="LONG",
                    option_type="CE",
                    strike=Decimal(22000),
                    entry_ts=_at(day, opened),
                    exit_ts=_at(day, closed),
                    quantity=65,
                    entry_price=Decimal(100),
                    exit_price=Decimal(100),
                    gross=Decimal(net),
                    fees=Decimal(0),
                    net=Decimal(net),
                    fees_available=False,
                    risk_unit_source=s.RiskUnitSourceV1.PREMIUM_PAID,
                )
            )
        # A real upload keeps the row each trade was read from, and a NIFTY lot is read from the
        # expiry on it (TICKET-966); a hand-built trip gets the opening row it would have had.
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
def client(engine):
    return _sign_in("relive")


def _journal_id(engine, day: date) -> int:
    with make_session(engine) as sess:
        return sess.scalars(
            select(m.Journal.id).where(
                m.Journal.period_start == day.isoformat(), m.Journal.period_end == day.isoformat()
            )
        ).one()


def _day_page(client, journal_id: int) -> str:
    """The Journal day with its trades. A day not new asks "Do you remember this day?" first (906);
    the day's trades show once its taps are answered or skipped (TICKET-1390: skipped here)."""
    html = client.get(f"/journals/{journal_id}").text
    if "Do you remember this day?" in html:
        token = CSRF.search(html).group(1)
        client.post(f"/journals/{journal_id}/remember", data={"answer": "yes", "csrf_token": token})
    return client.get(f"/journals/{journal_id}?then=day").text


def _main(html: str) -> str:
    return html.split("<main", 1)[1].split("</main>", 1)[0]


def _readable(html: str) -> str:
    return htmllib.unescape(" ".join(re.sub(r"<[^>]+>", " ", _main(html)).split()))


def _relive_href(html: str) -> str | None:
    found = re.search(r'<a[^>]*href="([^"]+)"[^>]*>\s*Re-live this trade( ›)?\s*</a>', html)
    return htmllib.unescape(found.group(1)) if found else None


def _link(html: str, words: str) -> str | None:
    found = re.search(
        r'<a[^>]*href="([^"]+)"[^>]*>\s*' + re.escape(words) + r"\s*</a>", _main(html)
    )
    return htmllib.unescape(found.group(1)) if found else None


def _candles(html: str) -> int:
    return len(re.findall(r'class="dc-body dc-body--', html))


def _clock(i: int) -> str:
    return (datetime.combine(DAY, OPEN) + timedelta(minutes=i)).strftime("%H:%M")


def _axis_clocks() -> set[str]:
    """The time axis labels the hour from the open (the market chart's own axis): not bars."""
    return {_clock(i) for i in range(0, BARS_IN_DAY + 1, 60)}


def _drawn(shown: int) -> int:
    return min(WINDOW, shown)


def _earlier_bars_absent(html: str, shown: int) -> list[str]:
    """Any price of a bar before the drawn window: the window is real, not a crop."""
    body = _main(html)
    return [
        f"bar {_clock(i)} price {price}"
        for i in range(shown - _drawn(shown))
        for price in _bar(i)
        if formatting.count(price) in body or f'"{price}"' in body
    ]


def _later_bars_absent(html: str, shown: int) -> list[str]:
    """Anything of a bar after the ones on screen that the response carries: its time or a price."""
    body = _main(html)
    leaks = []
    for i in range(shown, BARS_IN_DAY):
        clock = _clock(i)
        if clock not in _axis_clocks() and clock != ENTRY.strftime("%H:%M") and clock in body:
            leaks.append(f"time {clock}")
        for price in _bar(i):
            if formatting.count(price) in body or f'"{price}"' in body:
                leaks.append(f"bar {clock} price {price}")
    return leaks


# ---------- Gate 1: the link, and the bars up to his entry ----------


def test_a_card_whose_day_has_stored_bars_links_to_re_live_it(engine, client):
    jid = _journal_id(engine, DAY)
    href = _relive_href(_day_page(client, jid))
    assert href == f"/journals/{jid}/relive/r1", href


def test_no_link_when_the_underlying_has_no_stored_bars_for_that_day(engine, client):
    html = _day_page(client, _journal_id(engine, NO_BARS_DAY))
    assert "<main" in html
    assert _relive_href(html) is None


def test_it_opens_on_the_bars_before_his_entry_with_his_entry_marked(engine, client):
    jid = _journal_id(engine, DAY)
    html = client.get(f"/journals/{jid}/relive/r1").text
    assert _candles(html) == _drawn(BARS_BEFORE_ENTRY) == WINDOW
    assert not _earlier_bars_absent(html, BARS_BEFORE_ENTRY)
    assert 'data-mark="1-in"' in html
    assert 'data-mark="1-out"' not in html
    page = _readable(html)
    assert "Re-live this trade" in page
    assert "Your entry 10:30" in page, page
    assert "NIFTY, one-minute bars" in page
    assert not _later_bars_absent(html, BARS_BEFORE_ENTRY)


def test_a_trade_from_the_last_30_days_is_not_re_lived_and_the_page_says_why(
    engine, client, monkeypatch
):
    monkeypatch.setattr(recency, "today", lambda: DAY + timedelta(days=30))
    jid = _journal_id(engine, DAY)
    assert _relive_href(_day_page(client, jid)) is None
    html = client.get(f"/journals/{jid}/relive/r1").text
    page = _readable(html)
    assert "more than 30 days old" in page, page
    assert _candles(html) == 0
    # a day later it is old enough
    monkeypatch.setattr(recency, "today", lambda: DAY + timedelta(days=31))
    assert _candles(client.get(f"/journals/{jid}/relive/r1").text) == _drawn(BARS_BEFORE_ENTRY)


def test_the_page_states_the_30_day_cutoff(engine, client):
    page = _readable(client.get(f"/journals/{_journal_id(engine, DAY)}/relive/r1").text)
    assert (
        "Only trades more than 30 days old can be re-lived: a recent chart is remembered, "
        "and memory would decide for you."
    ) in page, page


def test_a_trade_not_on_that_journal_is_not_found(engine, client):
    jid = _journal_id(engine, DAY)
    assert client.get(f"/journals/{jid}/relive/r2").status_code == 404
    assert client.get(f"/journals/{jid}/relive/nope").status_code == 404


# ---------- Gates 1, 2, 3 and 5: the walk, from his entry to the end ----------


def test_the_walk_from_entry_to_the_end_never_sends_a_later_bar(engine, client):
    jid = _journal_id(engine, DAY)
    url = _relive_href(_day_page(client, jid))
    assert url is not None
    shown = BARS_BEFORE_ENTRY
    while True:
        html = client.get(url).text
        assert "<script" not in _main(html).lower()  # the layout's own scripts are not the page's
        assert _candles(html) == _drawn(shown), (url, _candles(html), shown)
        assert not _earlier_bars_absent(html, shown), (url, _earlier_bars_absent(html, shown)[:5])
        assert not _later_bars_absent(html, shown), (url, _later_bars_absent(html, shown)[:5])
        page = _readable(html)
        assert f"Last bar {_clock(shown - 1)}" in page, page
        reached = shown >= BARS_TO_EXIT
        assert ('data-mark="1-out"' in html) is reached, shown
        assert ("Your exit 10:37" in page) is reached, shown
        assert ("Would you take it again?" in page) is reached, shown
        assert "₹" not in page and not re.search(r"(?<![\d,])500(?![\d,])", page), (
            shown
        )  # no rupee result, before or after
        if reached:
            break
        url = _link(html, "Next bar")
        assert url is not None, shown
        shown += 1
    # Gate 2: after the exit, the rest of the day can be shown.
    rest = _link(html, "Show the rest of the day")
    assert rest is not None
    whole = client.get(rest).text
    assert _candles(whole) == BARS_IN_DAY
    assert 'data-mark="1-out"' in whole
    assert _link(whole, "Next bar") is None
    assert "Would you take it again?" in _readable(whole)


@pytest.mark.parametrize("bar", [0, 3, BARS_TO_EXIT - BARS_BEFORE_ENTRY - 1])
def test_whole_typed_into_the_address_before_his_exit_draws_no_later_bar(engine, client, bar):
    """Gate 1 holds against a hand-edited address: ``&whole=1`` before his exit is on screen is
    ignored, and the step is drawn exactly as without it."""
    jid = _journal_id(engine, DAY)
    shown = BARS_BEFORE_ENTRY + bar
    plain = client.get(f"/journals/{jid}/relive/r1?bar={bar}").text
    typed = client.get(f"/journals/{jid}/relive/r1?bar={bar}&whole=1").text
    assert _candles(typed) == _candles(plain) == _drawn(shown), (bar, _candles(typed))
    assert not _later_bars_absent(typed, shown), (bar, _later_bars_absent(typed, shown)[:5])
    assert 'data-mark="1-out"' not in typed
    assert f"Last bar {_clock(shown - 1)}" in _readable(typed)
    assert _link(typed, "Show the rest of the day") is None
    assert _link(typed, "Next bar") == f"/journals/{jid}/relive/r1?bar={bar + 1}"


@pytest.mark.parametrize(
    "bar", [BARS_TO_EXIT - BARS_BEFORE_ENTRY, BARS_TO_EXIT - BARS_BEFORE_ENTRY + 5]
)
def test_whole_once_his_exit_is_on_screen_still_draws_the_whole_day(engine, client, bar):
    jid = _journal_id(engine, DAY)
    whole = client.get(f"/journals/{jid}/relive/r1?bar={bar}&whole=1").text
    assert _candles(whole) == BARS_IN_DAY
    assert 'data-mark="1-out"' in whole
    assert _link(whole, "Next bar") is None
    assert "Would you take it again?" in _readable(whole)


def test_the_answer_is_kept_on_that_trade_stamped_after_close(engine, client):
    jid = _journal_id(engine, DAY)
    html = client.get(f"/journals/{jid}/relive/r1?bar=8").text
    form = re.search(r'<form[^>]*method="post"[^>]*action="([^"]+)"', _main(html))
    assert form is not None, "no chips form on the re-live page"
    chips = re.findall(
        r'<button[^>]*type="submit"[^>]*name="again"[^>]*value="([^"]+)"[^>]*>([^<]+)<', _main(html)
    )
    assert [label for _, label in chips] == ["Yes", "No", "Not sure"]
    value = {label: v for v, label in chips}["Not sure"]
    token = CSRF.search(html).group(1)
    done = client.post(
        form.group(1),
        data={"again": value, "bar": "8", "csrf_token": token},
        follow_redirects=False,
    )
    assert done.status_code == 303
    assert done.headers["location"].startswith(f"/journals/{jid}/relive/r1")
    with make_session(engine) as sess:
        rows = sess.scalars(
            select(m.JournalFieldEntry).where(m.JournalFieldEntry.field == "again")
        ).all()
        assert [(r.trip_id, r.value, r.journal_id) for r in rows] == [("r1", value, jid)]
        assert rows[0].capture_phase == s.CapturePhase.AFTER_CLOSE
    again = client.get(done.headers["location"]).text
    assert re.search(r'value="' + value + r'"[^>]*aria-pressed="true"', again)


def test_take_it_again_is_a_journal_field_and_never_counted():
    choices = fl.CHOICES.get("again")
    assert choices is not None
    assert [label for _, label in choices] == ["Yes", "No", "Not sure"]
    assert fl.QUESTIONS["again"] == "Would you take it again?"
    assert "again" in fl.PER_TRIP_FIELDS
    assert "again" not in fl.COUNTED


def test_your_journals_never_counts_it_against_the_result(engine, client):
    jid = _journal_id(engine, DAY)
    html = client.get(f"/journals/{jid}/relive/r1?bar=8").text
    assert "Would you take it again?" in _readable(html)
    token = CSRF.search(html).group(1)
    client.post(
        f"/journals/{jid}/relive/r1/again", data={"again": "yes", "bar": "8", "csrf_token": token}
    )
    with make_session(engine) as sess:
        assert (
            sess.scalars(
                select(m.JournalFieldEntry).where(m.JournalFieldEntry.field == "again")
            ).first()
            is not None
        )
    assert "Would you take it again?" not in _readable(client.get("/journals").text)


# ---------- 1151: the field adds no tap to the day's three ----------


def test_the_new_field_is_never_one_of_the_days_three_taps(engine, client):
    assert "again" in fl.CHOICES
    assert "again" not in taps.ORDER
    for n in range(1, 8):
        assert all(name != "again" for _, name in taps.pick([f"t{i}" for i in range(n)]))
    html = _day_page(client, _journal_id(engine, DAY))
    assert "<main" in html
    assert 'name="again"' not in html
    assert len(re.findall(r'<fieldset class="journal-chips">', _main(html))) <= taps.MAX_A_DAY


# ---------- Gate 4: no script, one chart ----------


def test_each_step_is_a_plain_link_and_the_bars_are_the_market_charts(engine, client):
    jid = _journal_id(engine, DAY)
    html = client.get(f"/journals/{jid}/relive/r1").text
    assert "<script" not in _main(html).lower()  # the layout's own scripts are not the page's
    assert _link(html, "Next bar") == f"/journals/{jid}/relive/r1?bar=1"
    # The one day chart on the market (1000's): its svg class, its candles, its marks.
    assert len(re.findall(r'<svg class="dc-chart"', html)) == 1


# ---------- rikk's 390 px check, 4 Dec 2026: what the chart draws must not sit on itself ----------

MARK = re.compile(
    r'<a href="#trade-1" data-mark="1-(in|out)"[^>]*>'
    r'<circle cx="([\d.]+)" cy="([\d.]+)" r="([\d.]+)" class="dc-tap"/>'
    r'<circle cx="[\d.]+" cy="[\d.]+" r="([\d.]+)"[^>]*/>'
    r'<text x="([\d.]+)" y="([\d.]+)"[^>]*>1</text></a>'
)
PRICE_LABEL = re.compile(r'<text x="([\d.]+)" y="([\d.]+)" class="ch-axis">([^<]+)</text>')
DIGIT_W, TEXT_H = 5.5, 9  # the chart's 9 px numbers, a digit at most this wide


def _marks(html: str) -> dict[str, dict]:
    out = {}
    for side, cx, cy, tap, dot, tx, ty in MARK.findall(html):
        cx, cy, tap, dot, tx, ty = map(float, (cx, cy, tap, dot, tx, ty))
        out[side] = {
            "tap": (cx - tap, cy - tap, cx + tap, cy + tap),
            "dot": (cx - dot, cy - dot, cx + dot, cy + dot),
            "number": (tx - DIGIT_W / 2, ty - TEXT_H, tx + DIGIT_W / 2, ty),
        }
    return out


def _price_labels(html: str) -> list[tuple[float, float, float, float]]:
    return [
        (float(x), float(y) - TEXT_H, float(x) + DIGIT_W * len(text), float(y))
        for x, y, text in PRICE_LABEL.findall(html)
    ]


def _overlap(a, b) -> bool:
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def test_a_mark_on_the_latest_bar_never_sits_on_a_price_label(engine, client):
    """Fix 1: while stepping, the bar on screen is at the right edge; its mark and its number keep
    clear of the price labels at every step from the entry to the exit."""
    jid = _journal_id(engine, DAY)
    for bar in range(BARS_TO_EXIT - BARS_BEFORE_ENTRY + 1):
        html = client.get(f"/journals/{jid}/relive/r1?bar={bar}").text
        marks, labels = _marks(html), _price_labels(html)
        assert marks and len(labels) == 3, bar
        for side, boxes in marks.items():
            for label in labels:
                assert not _overlap(boxes["tap"], label), (bar, side, boxes["tap"], label)
                assert not _overlap(boxes["number"], label), (bar, side, boxes["number"], label)


def test_in_the_whole_day_the_two_numbers_both_read(engine, client):
    """Fix 2: a whole day of one-minute candles puts his entry and exit a few px apart; neither
    number sits on the other, or on the other's mark."""
    jid = _journal_id(engine, DAY)
    html = client.get(f"/journals/{jid}/relive/r1?bar=8").text
    whole = client.get(_link(html, "Show the rest of the day")).text
    marks = _marks(whole)
    assert set(marks) == {"in", "out"}
    assert abs(marks["in"]["dot"][0] - marks["out"]["dot"][0]) < 16  # the case: closer than a tap
    assert not _overlap(marks["in"]["number"], marks["out"]["number"])
    assert not _overlap(marks["in"]["number"], marks["out"]["dot"])
    assert not _overlap(marks["out"]["number"], marks["in"]["dot"])


def test_show_the_rest_of_the_day_is_a_full_size_tap(engine, client):
    """Fix 3: a button of the kit's (``.btn``, 48 px tall), not a 17 px text link."""
    jid = _journal_id(engine, DAY)
    html = client.get(f"/journals/{jid}/relive/r1?bar=8").text
    found = re.search(r'<a class="([^"]+)"[^>]*>\s*Show the rest of the day\s*</a>', _main(html))
    assert found is not None
    assert {"btn", "btn--secondary"} <= set(found.group(1).split()), found.group(1)


TIME_LABEL = re.compile(
    r'<text x="([\d.]+)" y="[\d.]+" class="ch-axis ch-axis--x"( text-anchor="start")?>'
    r"([^<]+)</text>"
)


def _time_label_boxes(html: str) -> list[tuple[str, float, float]]:
    """Each time label's text and its left and right edge, laid out as the chart lays it out: a
    label anchored at its start runs right from x, any other is centred on x."""
    out = []
    for x, start, text in TIME_LABEL.findall(html):
        x, width = float(x), DIGIT_W * len(text)
        out.append((text, x, x + width) if start else (text, x - width / 2, x + width / 2))
    return out


def test_in_the_whole_day_the_time_labels_never_run_together(engine, client):
    """rikk's 390 px check, 4 Dec 2026: "09:15" and "10:15" were drawn about a pixel apart and
    read "09:1510:15". At the chart's own width, any two time labels keep 8 px between them, and
    the session's open keeps its label."""
    jid = _journal_id(engine, DAY)
    html = client.get(f"/journals/{jid}/relive/r1?bar=8").text
    whole = client.get(_link(html, "Show the rest of the day")).text
    boxes = _time_label_boxes(whole)
    assert boxes and boxes[0][0] == "09:15", boxes
    for (a, _, a_right), (b, b_left, _) in pairwise(boxes):
        assert b_left - a_right >= 8, (a, b, round(b_left - a_right, 1))
