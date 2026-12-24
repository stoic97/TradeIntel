"""TICKET-1414: index closes from 1 Jan 2019, so an older file's option held to expiry settles.

TICKET-1285 settles an index option no row closed at its underlying's close on expiry day, and
kept closes from 1 Jan 2025. A 2019 file's held option therefore read "settlement not known
yet". Closes now start on 1 Jan 2019, and a table that already holds later days is filled
backwards by the same market sync, from the same source (the broker's daily candle).

A fake broker answers here: every close, price and trade is made up, and every figure is worked
by hand in the comment beside it, before the run.
"""

from __future__ import annotations

import json
import re
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import func, select

from scripts import make_zerodha_fixture as zfix
from services.production.db import models as m
from services.production.db.session import make_session
from services.production.market import fyers, sync, token
from services.shared.market import closures
from tests.helpers.market_sync import FakeFyers, db
from tests.helpers.upload import upload

FROM, LAST = date(2019, 1, 1), date(2024, 12, 31)
JOINS = date(2025, 1, 1)  # the first day the server already holds
TODAY = date(2025, 1, 3)
SYMBOLS = {
    "NIFTY": "NSE:NIFTY50-INDEX",
    "BANKNIFTY": "NSE:NIFTYBANK-INDEX",
    "SENSEX": "BSE:SENSEX-INDEX",
}
EXPIRY = date(2019, 5, 30)
MADE_UP_CLOSE = 11960.0  # NIFTY's on 30 May 2019, made up
SETTLED_AT = datetime.fromisoformat("2019-05-30T15:30:00+05:30")


def trading_days(underlying: str, start: date, end: date) -> list[date]:
    calendar = closures.calendars()[SYMBOLS[underlying].split(":")[0]]
    days = [start + timedelta(days=n) for n in range((end - start).days + 1)]
    return [d for d in days if calendar.is_open(d)]


def candle(day: date, close: float) -> tuple:
    return (datetime(day.year, day.month, day.day), close, close, close, close, 0)  # noqa: DTZ001


def broker(leave_out: dict[str, set[date]] | None = None, to: date = TODAY) -> FakeFyers:
    """A daily candle for every trading day from FROM to ``to``, all closing at 10000 but
    NIFTY's on 30 May 2019; ``leave_out`` names days it has no candle for."""
    bars = {}
    for underlying, symbol in SYMBOLS.items():
        without = (leave_out or {}).get(underlying, set())
        bars[symbol] = [
            candle(d, MADE_UP_CLOSE if (underlying, d) == ("NIFTY", EXPIRY) else 10000.0)
            for d in trading_days(underlying, FROM, to)
            if d not in without
        ]
    return FakeFyers(bars)


def already_held(sess) -> None:
    """The server as it is: closes from 1 Jan 2025, none before."""
    for underlying in SYMBOLS:
        sess.add(
            m.UnderlyingClose(
                underlying=underlying,
                day=JOINS.isoformat(),
                close="20000",
                source="held before",
                fetched_on="2025-01-02",
            )
        )
    sess.flush()


def held_days(sess, underlying: str) -> list[date]:
    rows = sess.scalars(
        select(m.UnderlyingClose.day)
        .where(m.UnderlyingClose.underlying == underlying)
        .order_by(m.UnderlyingClose.day)
    )
    return [date.fromisoformat(d) for d in rows]


def missing(sess, **kw) -> dict[str, list[date]]:
    assert hasattr(sync, "closes_missing"), "the sync cannot say which trading day has no close yet"
    return sync.closes_missing(sess, **kw)


# ---------- gate 1: every trading day from 1 Jan 2019, joining what is held ----------


def test_the_calendar_these_tests_count_by_has_the_days_counted_by_hand():
    # Weekdays less the exchange's weekday closures plus its weekend sessions, year by year:
    # 245 + 252 + 248 + 248 + 246 + 249 = 1488.
    by_year = [
        len(trading_days("NIFTY", date(y, 1, 1), date(y, 12, 31))) for y in range(2019, 2025)
    ]
    assert by_year == [245, 252, 248, 248, 246, 249]
    assert len(trading_days("NIFTY", FROM, LAST)) == 1488
    assert len(trading_days("SENSEX", FROM, LAST)) == 1488


@pytest.mark.parametrize("underlying", sorted(SYMBOLS))
def test_a_table_held_from_2025_is_filled_back_to_every_trading_day_from_2019(underlying):
    with db() as sess:
        already_held(sess)
        sync.keep_closes(sess, broker(), today=TODAY)
        days = held_days(sess, underlying)
        joined = sess.scalar(
            select(m.UnderlyingClose.close).where(
                m.UnderlyingClose.underlying == underlying,
                m.UnderlyingClose.day == JOINS.isoformat(),
            )
        )
        sources = set(
            sess.scalars(
                select(m.UnderlyingClose.source).where(
                    m.UnderlyingClose.underlying == underlying,
                    m.UnderlyingClose.day < JOINS.isoformat(),
                )
            )
        )
    assert [d for d in days if d <= LAST] == trading_days(underlying, FROM, LAST)
    assert [d for d in days if d > LAST] == [date(2025, 1, 1), date(2025, 1, 2)]
    assert joined == "20000", "a close already held is never written over"
    assert sources == {f"the Fyers history API, {SYMBOLS[underlying]}, one candle a day"}


def test_an_empty_table_starts_on_1_jan_2019():
    with db() as sess:
        sync.keep_closes(sess, broker(), today=TODAY)
        for underlying in SYMBOLS:
            assert held_days(sess, underlying) == trading_days(
                underlying, FROM, TODAY - timedelta(days=1)
            )


def test_once_filled_the_sync_asks_the_broker_for_nothing_more():
    with db() as sess:
        already_held(sess)
        sync.keep_closes(sess, broker(), today=TODAY)
        assert held_days(sess, "NIFTY")[0] == FROM, "the first run fills the earlier days"
        again = broker()
        assert sync.keep_closes(sess, again, today=TODAY) == dict.fromkeys(SYMBOLS, 0)
        assert again.asked == []


class RefusesBefore2025(FakeFyers):
    def history(self, data):
        if (
            int(data["range_from"])
            < datetime.fromisoformat("2025-01-01T00:00:00+05:30").timestamp()
        ):
            self.asked.append(data)
            return {"s": "error", "message": "made-up refusal"}
        return super().history(data)


def test_a_refusal_for_the_earlier_days_never_costs_the_newest_ones():
    with db() as sess:
        already_held(sess)
        report = sync.keep_closes(sess, RefusesBefore2025(broker().bars), today=TODAY)
        assert held_days(sess, "NIFTY") == [date(2025, 1, 1), date(2025, 1, 2)]
    assert "made-up refusal" in str(report["NIFTY"]), "the reason is said, not swallowed"
    assert str(report["NIFTY"]).startswith("1 days kept"), report["NIFTY"]


def test_a_trading_day_the_broker_left_out_is_named_and_never_filled_in():
    gap = date(2021, 7, 14)
    with db() as sess:
        already_held(sess)
        sync.keep_closes(sess, broker({"SENSEX": {gap}}), today=TODAY)
        assert missing(sess, today=TODAY) == {"NIFTY": [], "BANKNIFTY": [], "SENSEX": [gap]}
        assert gap not in held_days(sess, "SENSEX")


def test_the_command_fills_the_closes_and_says_whether_any_trading_day_lacks_one(
    tmp_path, monkeypatch, capsys
):
    from services.production.api import cli

    url = f"sqlite:///{(tmp_path / 'scope.db').as_posix()}"
    monkeypatch.setenv("SCOPE_MARKET_DIR", str(tmp_path / "market"))
    monkeypatch.setenv("SCOPE_FILE_KEY", "unused: the login is read by a stand-in")
    monkeypatch.setattr(fyers, "from_env", lambda: object())
    monkeypatch.setattr(token, "read", lambda *a, **kw: "a stand-in")
    gap = date(2021, 7, 14)
    seen = closures.load()["NSE"].through  # the last day the exchange calendar has read
    stand_in = broker({"SENSEX": {gap}}, to=seen)
    monkeypatch.setattr(fyers, "history_client", lambda *a: stand_in)
    monkeypatch.setattr(fyers, "Paced", lambda client, **kw: client)
    cli.main(["--db", url, "init-db"])
    cli.main(["--db", url, "market-sync"])
    said = capsys.readouterr().out
    held = f"closes: every trading day held from 2019-01-01 to {seen}"
    assert f"  NIFTY {held}\n" in said and f"  BANKNIFTY {held}\n" in said, said
    assert "  SENSEX closes: trading days with no close: 1, first 2021-07-14\n" in said, said


# ---------- gate 2: the shape of an older file, bought on expiry day with no sell ----------


def row(symbol, day, clock, side, qty, price, n, expiry) -> tuple[str, ...]:
    return (
        symbol, "", day, "NFO", "FO", "", side, "false", str(qty), price,
        f"4100000{n}", f"120000000000000{n}", f"{day}T{clock}", expiry,
    )  # fmt: skip


HELD = row("NIFTY19MAY11900CE", "2019-05-30", "10:05:00", "buy", 75, "20.00", 1, "2019-05-30")
OLDER_FILE = [
    # A round trip the day before, of its own.
    row("NIFTY19MAY11800CE", "2019-05-29", "10:00:00", "buy", 75, "60.00", 2, "2019-05-30"),
    row("NIFTY19MAY11800CE", "2019-05-29", "11:00:00", "sell", 75, "64.00", 3, "2019-05-30"),
    HELD,
    # The file's last day, 31 May: an option expiring 6 Jun, after the file ends.
    row("NIFTY1960612000CE", "2019-05-31", "10:00:00", "buy", 75, "80.00", 4, "2019-06-06"),
]


def send(client, rows) -> None:
    sent = upload(client, content=zfix.build_csv(rows))
    assert sent.status_code == 303, sent.text[:400]


def trips(engine) -> list[m.Trip]:
    with make_session(engine) as sess:
        return list(sess.scalars(select(m.Trip).order_by(m.Trip.entry_ts)))


def said_on_import_check(client, engine) -> str:
    with make_session(engine) as sess:
        latest = sess.scalar(select(func.max(m.Import.id)))
    html = client.get(f"/imports/{latest}").text
    return " ".join(re.sub(r"<[^>]+>", " ", html).split())


def test_an_option_bought_on_expiry_day_in_2019_settles_at_intrinsic_value(client, engine):
    # Bought 75 of the 11900 CE at 20.00 on 30 May 2019, its expiry day: 75 x 20 = 1500 paid.
    # NIFTY's (made-up) close that day is 11960, so a unit is worth 11960 - 11900 = 60, and
    # 60 x 75 = 4500 comes back. Gross 4500 - 1500 = 3000.
    with make_session(engine) as sess:
        already_held(sess)
        sync.keep_closes(sess, broker(), today=TODAY)
        sess.commit()
    send(client, OLDER_FILE)
    settled = [t for t in trips(engine) if t.held_to_expiry]
    assert len(settled) == 1, "the option bought on expiry day is a closed trade"
    [trip] = settled
    assert trip.symbol == "NIFTY" and trip.quantity == 75
    assert trip.exit_price == Decimal(60)
    assert trip.gross == Decimal(3000)
    assert trip.exit_ts == SETTLED_AT
    assert "settlement not known yet" not in said_on_import_check(client, engine)


# ---------- gate 3: 1285's rule is unchanged ----------


def test_an_expiry_on_or_after_the_files_last_day_stays_out_of_the_figures(client, engine):
    # Without the 31 May row the file ends on 30 May, the held option's own expiry day. Its
    # close is held, and it still is not settled: the file can't say it was not closed.
    with make_session(engine) as sess:
        already_held(sess)
        sync.keep_closes(sess, broker(), today=TODAY)
        sess.commit()
    send(client, OLDER_FILE[:3])
    assert [t.gross for t in trips(engine)] == [Decimal(300)]  # 75 x (64 - 60), the day before's
    with make_session(engine) as sess:
        [left] = sess.scalars(select(m.OpenPosition.description)).all()
    assert left != "held to expiry, settlement not known yet"


def test_a_2019_day_with_no_close_held_still_reads_settlement_not_known_yet(client, engine):
    with make_session(engine) as sess:
        already_held(sess)
        sync.keep_closes(sess, broker({"NIFTY": {EXPIRY}}), today=TODAY)
        sess.commit()
    send(client, OLDER_FILE)
    assert [t.gross for t in trips(engine)] == [Decimal(300)], "never settled at 0 or a guess"
    said = said_on_import_check(client, engine)
    assert "Held to expiry, settlement not known yet 1 position" in said


# ---------- gate 4: no golden holds a position held to expiry before 2025 ----------


def test_no_golden_holds_a_position_these_closes_could_settle():
    """So none changes. A golden that gains one must have its trip worked by hand here."""
    goldens = sorted(Path("data/golden").glob("*.ctr.json"))
    assert goldens
    found = [
        (path.name, held["contract_key"])
        for path in goldens
        for held in json.loads(path.read_text(encoding="utf-8"))["reconstruction"].get(
            "held_unsettled", []
        )
        if held["expiry"] < JOINS.isoformat()
    ]
    assert found == []
