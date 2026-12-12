"""TICKET-1161: a Journal trade card says how the minute before his entry moved, in one line.

Gate (approved by rikk, 3 Dec 2026):
1. Each Journal trade card whose instrument has stored bars for that minute says, in one line, how
   the minute before his entry moved: "The minute before this, the market moved {n} points your
   way" (or "against you", or "level"). The count and the direction come from the one function
   899's page reads. No second copy.
2. "Your way" means the trade's direction: up for a long, down for a short, with an option's side
   mapped as 899 maps it. A card without bars for that minute says nothing (not "no data").
3. The prior minute is 899's: the bar that closed before the entry minute opened. The entry minute
   is never used.
4. A made-up trade over a made-up bar file with a hand-worked move written before the run, plus a
   test that no figure on the card reads a bar after the entry.
5. A rendered Journal day with and without bars.

The card reads 899's own pieces through ``journal.prior_minute_hook.of``: the trade's direction
from ``bar_figures.direction`` and the minute before from 891's ``read_trip`` (close of the bar two
minutes before the entry minute to the close of the bar one minute before it). Nothing is stubbed.

Every trade and bar here is made up. The expected lines are worked by hand from the bar file below,
before the run, and typed here; they are not read back from the module that renders them.

Hand-worked moves (closes typed in BARS_BY_HAND):
* r1, bought at 10:30: 10:28 closed 20500.00, 10:29 closed 20506.50, so the minute before rose
  6.50 points: a long's way. The entry minute (10:30, close 20490.00) would have said 16.50
  against: the card must not read it.
* r2, sold at 10:30: the same minute, 6.50 points, against a short.
* r3, bought at 11:00: 10:58 and 10:59 both closed 20800.25: level.
* r4, bought on a day with no stored bars: nothing on its card.
* Option side, as 899 maps it (hook only, same 10:30 entry): a bought put is short the
  underlying, so 6.50 up is 6.50 against; a sold put is long it, so 6.50 your way.
"""

from __future__ import annotations

import html as htmllib
import importlib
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
from services.production.market import bar_figures as bf
from services.production.mirror import loader
from services.production.mirror import prior_minute as pm
from services.production.prices import layer
from services.shared.market import day_store as ds
from services.shared.market import series as ms
from services.shared.schemas import scope_v1 as s
from tests.helpers.contracts import give_trips_their_contracts
from tests.helpers.journals import CSRF, PASSWORD, _sign_in, journals_engine

HOOK = "services.production.journal.prior_minute_hook"
IST = timezone(timedelta(hours=5, minutes=30))
HEADER = b"timestamp,open,high,low,close,volume\n"
DAY, NO_BARS_DAY = date(2026, 3, 2), date(2026, 3, 3)
TODAY = date(2026, 12, 4)
OPEN = time(9, 15)
BARS_IN_DAY = 375  # 09:15 to 15:29

BARS_BY_HAND = {  # minute: close, typed by hand; every other bar closes at 20003 + 10i
    time(10, 28): Decimal("20500.00"),
    time(10, 29): Decimal("20506.50"),
    time(10, 30): Decimal("20490.00"),  # r1's and r2's entry minute: never read
    time(10, 58): Decimal("20800.25"),
    time(10, 59): Decimal("20800.25"),
}

TRADES = (  # trip id, day, direction, opened, closed, net
    ("r1", DAY, "LONG", time(10, 30), time(10, 37), 500),
    ("r2", DAY, "SHORT", time(10, 30), time(10, 40), -300),
    ("r3", DAY, "LONG", time(11, 0), time(11, 5), 100),
    ("r4", NO_BARS_DAY, "LONG", time(10, 30), time(10, 45), -200),
)

EXPECTED = {  # worked by hand from BARS_BY_HAND, before the run
    "r1": "The minute before this, the market moved 6.50 points your way.",
    "r2": "The minute before this, the market moved 6.50 points against you.",
    "r3": "The minute before this, the market was level.",
}
LEAD = "The minute before this"


def _rows(day: date) -> list[bytes]:
    out, start = [], datetime.combine(day, OPEN)
    for i in range(BARS_IN_DAY):
        t = start + timedelta(minutes=i)
        c = BARS_BY_HAND.get(t.time())
        if c is None:
            o = 20000 + 10 * i
            h, low, c = o + 6, o - 2, o + 3
        else:
            o, h, low = c, c + 1, c - 1
        out.append(f"{t:%Y-%m-%d %H:%M:%S},{o},{h},{low},{c},10\n".encode())
    return out


def _at(day: date, clock: time) -> datetime:
    return datetime.combine(day, clock, tzinfo=IST).astimezone(UTC)


@pytest.fixture()
def market(tmp_path: Path, monkeypatch):
    root = tmp_path / "market"
    store = ds.DayStore(root / "NIFTY", "NIFTY")
    store.put(DAY, HEADER, _rows(DAY))
    store.save(serves=("NIFTY",), source="made up for a test", roll="", clock=ms.CLOCK,
               interval="1 minute", built=date(2026, 3, 20))
    monkeypatch.setenv("SCOPE_MARKET_DIR", str(root))
    monkeypatch.setattr(recency, "today", lambda: TODAY)
    return root


@pytest.fixture()
def engine(market):
    engine = journals_engine()
    with make_session(engine) as sess:
        trader = m.Trader(display_name="Fixture", login_id="minutebefore", created_at=datetime.now(UTC),
                          password_hash=auth.hash_password(PASSWORD), development_data=True)
        sess.add(trader)
        sess.flush()
        raw = m.RawFile(trader_id=trader.id, sha256="f" * 64, original_name="f.csv", size=1,
                        stored_path="/tmp/f", uploaded_at=datetime.now(UTC))
        sess.add(raw)
        sess.flush()
        imp = m.Import(trader_id=trader.id, raw_file_id=raw.id, source_account="A",
                       adapter_id="dhan_tradebook_v1", adapter_version="1", filemap_version="1",
                       code_version="fixturesha", outcome=s.ImportOutcome.ACCEPTED_PARTIAL_FIELDS,
                       rows_in=4, rows_parsed=4, rows_excluded=0, fees_available=False,
                       version_no=1, trips_reconstructed=4, density_default_unit="day",
                       export_date="2026-03-10", created_at=datetime.now(UTC))
        sess.add(imp)
        sess.flush()
        for trip_id, day, direction, opened, closed, net in TRADES:
            sess.add(m.Trip(
                import_id=imp.id, trip_id=trip_id, trading_day=day.isoformat(), exchange="NSE",
                symbol="NIFTY", segment="OPT", direction=direction, option_type="CE",
                strike=Decimal(22000), entry_ts=_at(day, opened), exit_ts=_at(day, closed),
                quantity=65, entry_price=Decimal(100), exit_price=Decimal(100), gross=Decimal(net),
                fees=Decimal(0), net=Decimal(net), fees_available=False,
                risk_unit_source=s.RiskUnitSourceV1.PREMIUM_PAID))
        give_trips_their_contracts(sess, imp)
        sess.add(m.ConsentEvent(trader_id=trader.id, purpose=s.ConsentPurpose.DIAGNOSIS, scope="v1",
                                terms_version=CONSENT_TEXT.version, granted=True,
                                at=datetime.now(UTC), method="web", wording_shown="x" * 100))
        sess.commit()
        trips, current = loader.load_for(sess, trader)
        gen.generate(sess, trader=trader, imp=current, trips=trips, preference=s.JournalUnit.DAY)
        sess.commit()
    return engine


@pytest.fixture()
def client(engine):
    return _sign_in("minutebefore")


@pytest.fixture()
def hook():
    return importlib.import_module(HOOK)


def _position(trip_id: str, direction: str, option_type: str, opened: time) -> bf.Position:
    leg = bf.Leg(exchange="NSE", symbol="NIFTY", segment="OPT", direction=direction,
                 option_type=option_type, strike=Decimal(22000), quantity=65, expiry=None,
                 entry_ts=_at(DAY, opened), exit_ts=_at(DAY, time(10, 45)))
    return bf.Position(trip_id=trip_id, legs=(leg,))


def _journal_id(engine, day: date) -> int:
    with make_session(engine) as sess:
        return sess.scalars(select(m.Journal.id).where(m.Journal.period_start == day.isoformat(),
                                                       m.Journal.period_end == day.isoformat())).one()


def _day_page(client, journal_id: int) -> str:
    """The Journal day with its cards. A day not new asks "Do you remember this day?" first (906)."""
    html = client.get(f"/journals/{journal_id}").text
    if "Do you remember this day?" in html:
        token = CSRF.search(html).group(1)
        client.post(f"/journals/{journal_id}/remember", data={"answer": "yes", "csrf_token": token})
        html = client.get(f"/journals/{journal_id}").text
    return html


def _readable(fragment: str) -> str:
    return htmllib.unescape(" ".join(re.sub(r"<[^>]+>", " ", fragment).split())).replace(" .", ".")


def _cards(html: str) -> dict[str, str]:
    """Each trade card's readable text, by the trip its re-live link names."""
    main = html.split("<main", 1)[1].split("</main>", 1)[0]
    out = {}
    for chunk in main.split('class="card journal-trade"')[1:]:
        found = re.search(r"/relive/(r\d)", chunk)
        if found:
            out[found.group(1)] = _readable(chunk)
    return out


def _all_text(html: str) -> str:
    return _readable(html.split("<main", 1)[1].split("</main>", 1)[0])


# ---------- gate 1: 899's function, no second copy ----------


def test_the_hook_reads_899s_read_trip_and_direction(hook, market, monkeypatch):
    """The card's direction is 891's read_trip sign times 899's trade direction: change either
    and the line follows, so nothing else is working it out."""
    position = _position("p", "LONG", "CE", time(10, 30))
    assert hook.of(layer.Prices(), position) == hook.PriorMinute(Decimal("6.50"), "your way")
    monkeypatch.setattr(bf, "direction", lambda _p: -1)
    assert hook.of(layer.Prices(), position).direction == "against you"
    monkeypatch.setattr(pm, "read_trip", lambda e, _s: pm.TripRead(e.trip_id, e.direction, None, 0, {}))
    assert hook.of(layer.Prices(), position).direction == "level"


@pytest.mark.parametrize(("direction", "option_type", "expected"), [
    ("LONG", "CE", ("6.50", "your way")),
    ("SHORT", "CE", ("6.50", "against you")),
    ("LONG", "PE", ("6.50", "against you")),
    ("SHORT", "PE", ("6.50", "your way")),
])
def test_an_options_side_maps_as_899_maps_it(hook, market, direction, option_type, expected):
    got = hook.of(layer.Prices(), _position("p", direction, option_type, time(10, 30)))
    assert (f"{got.points:f}", got.direction) == expected


# ---------- gates 1, 2 and 4: the line, worked by hand ----------


def test_each_card_says_how_the_minute_before_moved(engine, client):
    cards = _cards(_day_page(client, _journal_id(engine, DAY)))
    assert set(cards) == {"r1", "r2", "r3"}, cards
    for trip_id, line in EXPECTED.items():
        assert line in cards[trip_id], (trip_id, cards[trip_id])


def test_your_way_is_up_for_a_long_and_down_for_a_short(engine, client):
    cards = _cards(_day_page(client, _journal_id(engine, DAY)))
    assert "6.50 points your way" in cards["r1"]
    assert "6.50 points against you" in cards["r2"]
    assert "your way" not in cards["r2"]


def test_one_line_per_card(engine, client):
    cards = _cards(_day_page(client, _journal_id(engine, DAY)))
    for trip_id, text in cards.items():
        assert text.count(LEAD) == 1, (trip_id, text)


# ---------- gate 2 and 5: a day with no stored bars says nothing ----------


def test_a_day_without_bars_says_nothing_and_never_no_data(engine, client):
    html = _day_page(client, _journal_id(engine, NO_BARS_DAY))
    text = _all_text(html)
    assert "<main" in html
    assert "journal-trade" in html
    assert LEAD not in text
    assert "no data" not in text.lower()


# ---------- gate 3 and 4: no bar at or after the entry is read ----------


def test_no_figure_on_the_card_reads_a_bar_at_or_after_the_entry(hook, market, tmp_path, monkeypatch):
    """Every bar from the entry minute on is rewritten wildly; the line must not move. Every bar
    before it is nudged by a point; the line must move (so the test can see a change at all)."""
    position = _position("p", "LONG", "CE", time(10, 30))
    before = hook.of(layer.Prices(), position)
    entry = f"{datetime.combine(DAY, time(10, 30)):%Y-%m-%d %H:%M:%S}"

    def rewritten(after_entry: bool) -> layer.Prices:
        rows = []
        for row in _rows(DAY):
            stamp, o, h, low, c, v = row.decode().strip().split(",")
            if (stamp >= entry) == after_entry:  # the side being changed
                shift = 9999 if after_entry else int(stamp[15]) % 2  # odd minutes up a point
                o, h, low, c = (str(Decimal(x) + shift) for x in (o, h, low, c))
            rows.append(f"{stamp},{o},{h},{low},{c},{v}\n".encode())
        root = tmp_path / ("after" if after_entry else "before")
        store = ds.DayStore(root / "NIFTY", "NIFTY")
        store.put(DAY, HEADER, rows)
        store.save(serves=("NIFTY",), source="made up for a test", roll="", clock=ms.CLOCK,
                   interval="1 minute", built=date(2026, 3, 20))
        monkeypatch.setenv("SCOPE_MARKET_DIR", str(root))
        return layer.Prices()

    assert hook.of(rewritten(after_entry=True), position) == before
    assert hook.of(rewritten(after_entry=False), position) != before


def test_the_entry_minutes_move_is_not_on_the_card(engine, client):
    """Read from the entry minute, r1 would say 16.50 against (20506.50 to 20490.00)."""
    cards = _cards(_day_page(client, _journal_id(engine, DAY)))
    assert "16.50" not in cards["r1"]
    assert "16.50" not in cards["r2"]
