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

The card calls only 899's public ``prior_minute.prior_minute_move`` (from the route's
``_minute_before``): the move, its sign, and the contract-month check are all that function's. The
route hands it the trade as 899's bar-figure job does (``bar_figures.direction`` and
``bar_figures.contract_months``) and the stored bars. Nothing is stubbed.

Every trade and bar here is made up. The expected lines are worked by hand from the bar file below,
before the run, and typed here; they are not read back from the module that renders them.

Hand-worked moves (closes typed in BARS_BY_HAND):
* r1, bought at 10:30: 10:28 closed 20500.00, 10:29 closed 20506.50, so the minute before rose
  6.50 points: a long's way. The entry minute (10:30, close 20490.00) would have said 16.50
  against: the card must not read it.
* r2, sold at 10:30: the same minute, 6.50 points, against a short.
* r3, bought at 11:00: 10:58 and 10:59 both closed 20800.25: level.
* r4, bought on a day with no stored bars: nothing on its card.
* r5, a bought call at 11:30: 11:28 closed 20600.00, 11:29 closed 20601.00, so the minute
  before rose exactly 1 point: "1 point your way", singular, written whole.
* r6, a sold call at 11:30: the same minute, "1 point against you".
* Futures (the card's figure, from the route): a bought NIFTY future at 10:30 reads 6.50 your
  way, a sold one 6.50 against; at 11:30, 1.00 your way and against. A hand-built NIFTY future
  can't go through the rendered day: its lot is read from a contract expiry a hand-built trip
  has no row for (the reason test_journal_last_hour_1191 lays its index trades out as options).
* Option side, as 899 maps it (same 10:30 entry): a bought put is short the underlying, so 6.50
  up is 6.50 against; a sold put is long it, so 6.50 your way.
* One bar missing (10:28 or 10:29 gone from the file, same 10:30 entry): no line.
* A straddle (a bought call and a bought put, 10:30): no single direction, no line.
* CRUDEOIL, Tuesday 10 March 2026 (made up): flat at 5000 except 9:59, which closes 5010, so a
  bought future entered at 10:00 reads +10 your way on the near month (March, expiring the 19th).
  The same trade on April's contract is a month the series doesn't follow: no line.
"""

from __future__ import annotations

import html as htmllib
import inspect
import json
import re
from datetime import UTC, date, datetime, time, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import select

from services.production.accounts import auth
from services.production.accounts.consent import CURRENT as CONSENT_TEXT
from services.production.api import routes_journal as rj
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
    time(11, 28): Decimal("20600.00"),
    time(11, 29): Decimal("20601.00"),
}

TRADES = (  # trip id, day, segment, direction, opened, closed, net
    ("r1", DAY, "OPT", "LONG", time(10, 30), time(10, 37), 500),
    ("r2", DAY, "OPT", "SHORT", time(10, 30), time(10, 40), -300),
    ("r3", DAY, "OPT", "LONG", time(11, 0), time(11, 5), 100),
    ("r4", NO_BARS_DAY, "OPT", "LONG", time(10, 30), time(10, 45), -200),
    ("r5", DAY, "OPT", "LONG", time(11, 30), time(11, 36), 150),
    ("r6", DAY, "OPT", "SHORT", time(11, 30), time(11, 38), -50),
)

EXPECTED = {  # worked by hand from BARS_BY_HAND, before the run
    "r1": "The minute before this, the market moved 6.50 points your way.",
    "r2": "The minute before this, the market moved 6.50 points against you.",
    "r3": "The minute before this, the market was level.",
    "r5": "The minute before this, the market moved 1 point your way.",
    "r6": "The minute before this, the market moved 1 point against you.",
}
LEAD = "The minute before this"


def _rows(day: date, without: frozenset[time] = frozenset()) -> list[bytes]:
    out, start = [], datetime.combine(day, OPEN)
    for i in range(BARS_IN_DAY):
        t = start + timedelta(minutes=i)
        if t.time() in without:
            continue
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
                       rows_in=6, rows_parsed=6, rows_excluded=0, fees_available=False,
                       version_no=1, trips_reconstructed=6, density_default_unit="day",
                       export_date="2026-03-10", created_at=datetime.now(UTC))
        sess.add(imp)
        sess.flush()
        for trip_id, day, segment, direction, opened, closed, net in TRADES:
            sess.add(m.Trip(
                import_id=imp.id, trip_id=trip_id, trading_day=day.isoformat(), exchange="NSE",
                symbol="NIFTY", segment=segment, direction=direction, option_type="CE",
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


def _leg(direction: str, option_type: str | None, opened: time, *, symbol="NIFTY", exchange="NSE",
         segment="OPT", expiry: date | None = None, day: date = DAY) -> bf.Leg:
    return bf.Leg(exchange=exchange, symbol=symbol, segment=segment, direction=direction,
                  option_type=option_type, strike=Decimal(22000) if option_type else None,
                  quantity=65, expiry=expiry, entry_ts=_at(day, opened),
                  exit_ts=_at(day, opened) + timedelta(minutes=15))


def _position(trip_id: str, direction: str, option_type: str | None, opened: time,
              segment: str = "OPT") -> bf.Position:
    return bf.Position(trip_id=trip_id, legs=(_leg(direction, option_type, opened, segment=segment),))


def _line(prices: layer.Prices, position: bf.Position) -> tuple[str, int] | None:
    """The card's figure as the route hands it to the template: (points, your way), or None."""
    got = rj._minute_before(prices, position)
    return None if got is None else (f"{abs(got.points):f}", got.your_way)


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


# ---------- gate 1: 899's one public function, no second copy ----------


def test_the_card_reads_only_899s_prior_minute_move(market, monkeypatch):
    """Whatever prior_minute_move answers is the card's figure: swap its answer and the card
    follows, so nothing else is working the move out."""
    position = _position("p", "LONG", "CE", time(10, 30))
    assert _line(layer.Prices(), position) == ("6.50", 1)
    monkeypatch.setattr(pm, "prior_minute_move", lambda e, s, **_: pm.PriorMove(Decimal(-3), -1, -1))
    assert _line(layer.Prices(), position) == ("3", -1)
    monkeypatch.setattr(pm, "prior_minute_move", lambda e, s, **_: pm.Reason.MONTH)
    assert _line(layer.Prices(), position) is None


def test_no_private_prior_minute_piece_or_copied_month_rule_is_called():
    """Gate 1: the route calls prior_minute_move and none of 899's internals; the old hook is gone."""
    with pytest.raises(ImportError):
        __import__("services.production.journal.prior_minute_hook")
    source = inspect.getsource(rj._minute_before)
    assert "pm.prior_minute_move(" in source
    for private in ("read_trip", "_bar_before", "_minute(", "_prior_move", "month_reason",
                    "near_month", "mcx_closed", "MONTHLY_FUTURES", "NEAR_MONTH_SERIES", ".close"):
        assert private not in source, private


@pytest.mark.parametrize(("direction", "option_type", "expected"), [
    ("LONG", "CE", ("6.50", 1)),
    ("SHORT", "CE", ("6.50", -1)),
    ("LONG", "PE", ("6.50", -1)),
    ("SHORT", "PE", ("6.50", 1)),
])
def test_an_options_side_maps_as_899_maps_it(market, direction, option_type, expected):
    assert _line(layer.Prices(), _position("p", direction, option_type, time(10, 30))) == expected


@pytest.mark.parametrize(("direction", "opened", "expected"), [
    ("LONG", time(10, 30), ("6.50", 1)),
    ("SHORT", time(10, 30), ("6.50", -1)),
    ("LONG", time(11, 30), ("1.00", 1)),
    ("SHORT", time(11, 30), ("1.00", -1)),
])
def test_a_futures_card_reads_the_same_way(market, direction, opened, expected):
    assert _line(layer.Prices(), _position("f", direction, None, opened, segment="FUT")) == expected


# ---------- what has no line ----------


@pytest.mark.parametrize("gone", [time(10, 28), time(10, 29)])
def test_a_single_missing_bar_gives_no_line(tmp_path, monkeypatch, gone):
    root = tmp_path / "gap"
    store = ds.DayStore(root / "NIFTY", "NIFTY")
    store.put(DAY, HEADER, _rows(DAY, frozenset({gone})))
    store.save(serves=("NIFTY",), source="made up for a test", roll="", clock=ms.CLOCK,
               interval="1 minute", built=date(2026, 3, 20))
    monkeypatch.setenv("SCOPE_MARKET_DIR", str(root))
    assert _line(layer.Prices(), _position("g", "LONG", "CE", time(10, 30))) is None


def test_a_trade_with_no_direction_gives_no_line(market):
    """A bought call and a bought put on the same minute pull both ways: no line, though one leg
    alone reads 6.50 (so the bars are there)."""
    straddle = bf.Position(trip_id="s", legs=(_leg("LONG", "CE", time(10, 30)),
                                              _leg("LONG", "PE", time(10, 30))))
    assert _line(layer.Prices(), straddle) is None
    assert _line(layer.Prices(), _position("c", "LONG", "CE", time(10, 30))) == ("6.50", 1)


CRUDE_DAY = date(2026, 3, 10)


@pytest.fixture()
def crude(tmp_path, monkeypatch):
    from tests.helpers.bar_days import day_rows, seed

    root = tmp_path / "crude"
    seed(root, "CRUDEOIL", {CRUDE_DAY: day_rows(CRUDE_DAY, time(9, 0), time(23, 30), 5000,
                                                {time(9, 59): (5000, 5010, 5000, 5010)})})
    return layer.Prices(data_dir=root)


def _crude(expiry: date) -> bf.Position:
    return bf.Position(trip_id="k", legs=(_leg("LONG", None, time(10, 0), symbol="CRUDEOIL",
                                                exchange="MCX", segment="FUT", expiry=expiry,
                                                day=CRUDE_DAY),))


def test_an_off_month_crude_trade_gives_no_line_by_899s_month_check(crude):
    assert _line(crude, _crude(date(2026, 3, 19))) == ("10", 1)  # the near month: 5010 - 5000
    assert _line(crude, _crude(date(2026, 4, 17))) is None  # April's contract: not this series


# ---------- the card and the 899 page agree ----------


@pytest.mark.parametrize(("direction", "option_type", "opened", "segment"), [
    ("LONG", "CE", time(10, 30), "OPT"),
    ("LONG", "PE", time(10, 30), "OPT"),
    ("LONG", "CE", time(11, 0), "OPT"),
    ("SHORT", None, time(11, 30), "FUT"),
])
def test_the_card_and_the_899_page_read_the_same_trip_the_same_way(market, direction, option_type,
                                                                   opened, segment):
    """What 899's job stores for the page (its market sign in the minute before, and the trade's
    direction) is what the card says: the same sign, the same way."""
    prices = layer.Prices()
    position = _position("a", direction, option_type, opened, segment)
    stored = json.loads(bf.prior_minute_json(position, bf.measure(position, prices), prices))
    card = rj._minute_before(prices, position)
    assert (card.sign, card.your_way) == (stored["b"], stored["b"] * stored["d"])


# ---------- gates 1, 2 and 4: the line, worked by hand ----------


def test_each_card_says_how_the_minute_before_moved(engine, client):
    cards = _cards(_day_page(client, _journal_id(engine, DAY)))
    assert set(cards) == {"r1", "r2", "r3", "r5", "r6"}, cards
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


def test_no_figure_on_the_card_reads_a_bar_at_or_after_the_entry(market, tmp_path, monkeypatch):
    """Every bar from the entry minute on is rewritten wildly; the line must not move. Every bar
    before it is nudged by a point; the line must move (so the test can see a change at all)."""
    position = _position("p", "LONG", "CE", time(10, 30))
    before = _line(layer.Prices(), position)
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

    assert _line(rewritten(after_entry=True), position) == before
    assert _line(rewritten(after_entry=False), position) != before


def test_the_entry_minutes_move_is_not_on_the_card(engine, client):
    """Read from the entry minute, r1 would say 16.50 against (20506.50 to 20490.00)."""
    cards = _cards(_day_page(client, _journal_id(engine, DAY)))
    assert "16.50" not in cards["r1"]
    assert "16.50" not in cards["r2"]
