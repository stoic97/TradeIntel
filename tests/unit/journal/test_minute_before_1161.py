"""TICKET-1161: a Journal trade card says how the minute before his entry moved, in one line.

Gate (approved by rikk, 3 Dec 2026):
1. Each Journal trade card with a stored reading for that minute says, in one line, how the minute
   before his entry moved: "The minute before this, the market moved {n} points your way" (or
   "against you", or "was level"). The move comes from 899's stored reading. No second copy.
2. "Your way" means the trade's direction, as 899's job stored it ("d"). A card with no stored
   reading says nothing (not "no data").
3. The prior minute is 899's, as its job stored it. The Journal never reads a bar.
4. Made-up trades with hand-worked stored readings, written before the run.
5. A rendered Journal day with and without readings.

The card reads ``bar_trade_figure.prior_minute`` the way 899's page does (``after_clicked.load``
and ``before_clicked``'s own read of a stored reading) and prints the stored move "p" (two
decimals, signed, up positive) against the stored direction "d" and sign "b". Nothing under
services/production/api/ names the bar-figure worker or works a move out of bars (the two repo
guards, and the last test here).

Every trade and reading here is made up. The expected lines are worked by hand from READINGS below,
before the run, and typed here; they are not read back from the module that renders them.

Hand-worked readings (d: the trade's direction, b: the market's sign in the minute before, p: the
market's move in points, up positive):
* r1 a long, the market up 6.50: 6.50 your way (a part move keeps two decimals).
* r2 a short, the market up 6.50: 6.50 against you.
* r3 a long, the market flat (b 0, p 0.00): level.
* r4 no stored reading at all: no line.
* r5 a long, the market up exactly 1.00: "1 point your way", singular, written whole.
* r6 a short, the market up 1.00: "1 point against you".
* r7 a short, the market down 12.00: 12 points your way (a whole move prints whole).
* r8 a contract month the series doesn't follow (stored "m"): no line.
* r9 no single direction (stored "x"): no line.
* r10 a reading stored before "p" was kept: no line.
* r11 a reading whose minute before had no bar (b is a reason, no "p"): no line.
"""

from __future__ import annotations

import html as htmllib
import json
import re
from datetime import UTC, date, datetime, time, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import select

from services.production.accounts import auth
from services.production.accounts.consent import CURRENT as CONSENT_TEXT
from services.production.api import after_clicked as AC
from services.production.api import before_clicked as BC
from services.production.db import models as m
from services.production.db.session import make_session
from services.production.journal import generate as gen
from services.production.journal import recency
from services.production.market import bar_figures as bf
from services.production.mirror import loader
from services.production.mirror import prior_minute as pm
from services.production.prices import layer
from services.shared.schemas import scope_v1 as s
from tests.helpers.bar_days import day_rows, seed
from tests.helpers.contracts import give_trips_their_contracts
from tests.helpers.journals import CSRF, PASSWORD, _sign_in, journals_engine

IST = timezone(timedelta(hours=5, minutes=30))
DAY, NO_READINGS_DAY = date(2026, 3, 2), date(2026, 3, 3)
TODAY = date(2026, 12, 4)
AFTER = {"5": 1, "15": 1, "30": -1, "60": 0}

TRADES = (  # trip id, day, direction, opened, closed, net; each opened at its own minute
    # (a card that asks nothing carries no trip id, so the tests find a card by its time)
    ("r1", DAY, "LONG", time(10, 30), time(10, 37), 500),
    ("r2", DAY, "SHORT", time(10, 45), time(10, 50), -300),
    ("r3", DAY, "LONG", time(11, 0), time(11, 5), 100),
    ("r4", DAY, "LONG", time(11, 10), time(11, 15), -200),
    ("r5", DAY, "LONG", time(11, 30), time(11, 36), 150),
    ("r6", DAY, "SHORT", time(11, 45), time(11, 50), -50),
    ("r7", DAY, "SHORT", time(12, 0), time(12, 6), 75),
    ("r8", DAY, "LONG", time(12, 30), time(12, 35), 20),
    ("r9", DAY, "LONG", time(13, 0), time(13, 5), 30),
    ("r10", DAY, "LONG", time(13, 30), time(13, 35), 40),
    ("r11", DAY, "LONG", time(14, 0), time(14, 5), 50),
    ("n1", NO_READINGS_DAY, "LONG", time(10, 30), time(10, 45), -200),
)


def _sign(d, b, p=None) -> dict:
    out = {"v": 1, "d": d, "x": None, "b": b}
    if p is not None:
        out["p"] = p
    out["a"] = AFTER
    return out


READINGS = {  # stored_of-shaped, typed by hand
    "r1": _sign(1, 1, "6.50"),
    "r2": _sign(-1, 1, "6.50"),
    "r3": _sign(1, 0, "0.00"),
    "r5": _sign(1, 1, "1.00"),
    "r6": _sign(-1, 1, "1.00"),
    "r7": _sign(-1, -1, "-12.00"),
    "r8": {"v": 1, "d": 1, "m": pm.Reason.MONTH.value},
    "r9": {"v": 1, "d": None, "x": pm.Reason.NO_DIRECTION.value},
    "r10": _sign(1, 1),
    "r11": _sign(1, pm.Reason.NO_PRIOR_BAR.value),
}

EXPECTED = {  # worked by hand from READINGS, before the run
    "r1": "The minute before this, the market moved 6.50 points your way.",
    "r2": "The minute before this, the market moved 6.50 points against you.",
    "r3": "The minute before this, the market was level.",
    "r5": "The minute before this, the market moved 1 point your way.",
    "r6": "The minute before this, the market moved 1 point against you.",
    "r7": "The minute before this, the market moved 12 points your way.",
}
NO_LINE = ("r4", "r8", "r9", "r10", "r11")
LEAD = "The minute before this"


def _at(day: date, clock: time) -> datetime:
    return datetime.combine(day, clock, tzinfo=IST).astimezone(UTC)


@pytest.fixture()
def engine(monkeypatch):
    monkeypatch.setattr(recency, "today", lambda: TODAY)
    engine = journals_engine()
    with make_session(engine) as sess:
        trader = m.Trader(
            display_name="Fixture",
            login_id="minutebefore",
            created_at=datetime.now(UTC),
            password_hash=auth.hash_password(PASSWORD),
            development_data=True,
        )
        sess.add(trader)
        sess.flush()
        raw = m.RawFile(
            trader_id=trader.id,
            sha256="f" * 64,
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
            rows_in=len(TRADES),
            rows_parsed=len(TRADES),
            rows_excluded=0,
            fees_available=False,
            version_no=1,
            trips_reconstructed=len(TRADES),
            density_default_unit="day",
            export_date="2026-03-10",
            created_at=datetime.now(UTC),
        )
        sess.add(imp)
        sess.flush()
        for trip_id, day, direction, opened, closed, net in TRADES:
            sess.add(
                m.Trip(
                    import_id=imp.id,
                    trip_id=trip_id,
                    trading_day=day.isoformat(),
                    exchange="NSE",
                    symbol="NIFTY",
                    segment="OPT",
                    direction=direction,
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
            if trip_id in READINGS:
                sess.add(
                    m.BarTradeFigure(
                        import_id=imp.id,
                        trip_id=trip_id,
                        underlying="NIFTY",
                        reason=None,
                        path=None,
                        short=False,
                        prior_minute=json.dumps(READINGS[trip_id]),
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
def client(engine):
    return _sign_in("minutebefore")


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


def _readable(fragment: str) -> str:
    return htmllib.unescape(" ".join(re.sub(r"<[^>]+>", " ", fragment).split())).replace(" .", ".")


BY_TIME = {f"{opened:%H:%M}": trip_id for trip_id, day, _, opened, _, _ in TRADES if day == DAY}


def _cards(html: str) -> dict[str, str]:
    """Each trade's readable text on the day's timeline (TICKET-1390), by the trip its time names."""
    main = html.split("<main", 1)[1].split("</main>", 1)[0]
    out = {}
    for chunk in main.split('class="jx-tl__trade"')[1:]:
        text = _readable(chunk.split(">", 1)[1].split("</li>", 1)[0])
        found = re.search(r"(\d\d:\d\d) NIFTY", text)
        if found:
            out[BY_TIME[found.group(1)]] = text
    return out


def _all_text(html: str) -> str:
    return _readable(html.split("<main", 1)[1].split("</main>", 1)[0])


def _line(reading: dict | None) -> tuple[str, int] | None:
    got = BC.minute_before("t", None if reading is None else {"prior": reading})
    return None if got is None else (f"{got['points']:f}", got["your_way"])


# ---------- gates 1, 2 and 4: the line, worked by hand, on the rendered day ----------


@pytest.fixture()
def day_cards(engine, client):
    return _cards(_day_page(client, _journal_id(engine, DAY)))


def test_each_card_says_how_the_minute_before_moved(day_cards):
    for trip_id, line in EXPECTED.items():
        assert line in day_cards[trip_id], (trip_id, day_cards.get(trip_id))


@pytest.mark.parametrize("trip_id", NO_LINE)
def test_no_reading_a_month_reason_no_direction_or_no_points_gives_no_line(day_cards, trip_id):
    assert LEAD not in day_cards[trip_id], day_cards[trip_id]
    assert "no data" not in day_cards[trip_id].lower()


def test_your_way_and_against_you_follow_the_stored_direction(day_cards):
    assert "6.50 points your way" in day_cards["r1"]
    assert "6.50 points against you" in day_cards["r2"]
    assert "your way" not in day_cards["r2"]
    assert "12 points your way" in day_cards["r7"]  # a short, the market down


def test_one_point_is_singular_and_whole(day_cards):
    assert "1 point your way" in day_cards["r5"]
    assert "1.00" not in day_cards["r5"] and "1 points" not in day_cards["r5"]


def test_one_line_per_card(day_cards):
    for trip_id, text in day_cards.items():
        assert text.count(LEAD) <= 1, (trip_id, text)


def test_a_day_without_readings_says_nothing_and_never_no_data(engine, client):
    html = _day_page(client, _journal_id(engine, NO_READINGS_DAY))
    text = _all_text(html)
    assert "jx-tl__trade" in html
    assert LEAD not in text
    assert "no data" not in text.lower()


# ---------- the card's figure from one stored reading ----------


@pytest.mark.parametrize(
    ("reading", "expected"),
    [
        (_sign(1, 1, "6.50"), ("6.50", 1)),
        (_sign(-1, 1, "6.50"), ("6.50", -1)),
        (_sign(-1, -1, "-6.50"), ("6.50", 1)),
        (_sign(1, -1, "-6.50"), ("6.50", -1)),
        (_sign(1, 0, "0.00"), ("0.00", 0)),
        (_sign(-1, 0, "0.00"), ("0.00", 0)),
    ],
)
def test_the_figure_is_the_stored_points_in_the_stored_direction(reading, expected):
    assert _line(reading) == expected


@pytest.mark.parametrize(
    "reading",
    [
        None,
        {"v": 1, "d": 1, "m": pm.Reason.MONTH.value},
        {"v": 1, "d": 1, "m": pm.Reason.NO_MONTH.value},
        {"v": 1, "d": None, "x": pm.Reason.NO_DIRECTION.value},
        {"v": 1, "d": 1, "x": pm.Reason.NO_SERIES.value},
        _sign(1, 1),
        _sign(1, pm.Reason.NO_BAR_TWO_BEFORE.value),
    ],
)
def test_nothing_to_read_is_no_line(reading):
    assert _line(reading) is None


def test_a_trade_row_with_no_prior_reading_is_no_line():
    assert BC.minute_before("t", {"prior": None}) is None


# ---------- futures, and the card and the 899 page on the same stored reading ----------


@pytest.fixture()
def nifty(tmp_path: Path) -> layer.Prices:
    root = tmp_path / "market"
    seed(
        root,
        "NIFTY",
        {
            DAY: day_rows(
                DAY,
                time(9, 15),
                time(15, 30),
                20000,
                {
                    time(10, 28): (20000, 20000, 20000, "20000.00"),
                    time(10, 29): (
                        20000,
                        "20006.50",
                        20000,
                        "20006.50",
                    ),  # the minute before: up 6.50
                    time(10, 30): (
                        20006,
                        20006,
                        "19990.00",
                        "19990.00",
                    ),  # the entry minute: never read
                },
            )
        },
    )
    return layer.Prices(data_dir=root)


def _future(direction: str) -> bf.Position:
    opened = _at(DAY, time(10, 30))
    return bf.Position(
        trip_id="f",
        legs=(
            bf.Leg(
                exchange="NSE",
                symbol="NIFTY",
                segment="FUT",
                direction=direction,
                option_type=None,
                strike=None,
                quantity=65,
                expiry=None,
                entry_ts=opened,
                exit_ts=opened + timedelta(minutes=15),
            ),
        ),
    )


def _stored_by_the_job(position: bf.Position, prices: layer.Prices) -> dict:
    return json.loads(bf.prior_minute_json(position, bf.measure(position, prices), prices))


@pytest.mark.parametrize(
    ("direction", "expected"), [("LONG", ("6.50", 1)), ("SHORT", ("6.50", -1))]
)
def test_a_futures_card_reads_what_899s_job_stored(nifty, direction, expected):
    stored = _stored_by_the_job(_future(direction), nifty)
    assert stored["p"] == "6.50"  # worked by hand: 20006.50 - 20000.00
    assert _line(stored) == expected


@pytest.mark.parametrize("direction", ["LONG", "SHORT"])
def test_the_card_and_the_899_page_read_the_same_trip_the_same_way(nifty, direction):
    """The same stored reading on the page (its tally of the minute before) and on the card: the
    page counts the trip as agreeing exactly when the card says "your way"."""
    stored = _stored_by_the_job(_future(direction), nifty)
    row = {"prior": stored}
    card = BC.minute_before("f", row)
    tallied = pm.tally([BC._read("f", row)], draws=10)
    assert tallied.before.measured == 1
    assert tallied.before.agreed == (1 if card["your_way"] == 1 else 0)


def test_the_route_reads_the_rows_the_page_loads(engine):
    """The Journal loads the readings with the page's own ``after_clicked.load``."""
    with make_session(engine) as sess:
        imp = sess.scalars(select(m.Import)).one()
        trades = AC.load(sess, imp)["trades"]
    assert BC.minute_before("r1", trades["r1"]) == {"points": Decimal("6.50"), "your_way": 1}
    assert "r4" not in trades


# ---------- gate 3: the Journal never reads a bar ----------


def test_no_page_under_api_works_the_minute_out_of_bars():
    for path in Path("services/production/api").rglob("*.py"):
        if path.name == "cli.py":
            continue
        text = path.read_text(encoding="utf-8")
        assert "bar_figures" not in text, path
        assert "prior_minute_move" not in text, path
    for name in ("routes_journal.py", "before_clicked.py"):
        text = (Path("services/production/api") / name).read_text(encoding="utf-8")
        assert "prices import layer" not in text, name
