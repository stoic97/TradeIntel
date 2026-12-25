"""TICKET-1454: connecting Dhan after uploading its Global Transactions file syncs, never refuses.

Found on rikk's end-to-end Dhan UAT on staging: Global Transactions and TRADE_HISTORY were
uploaded, then Dhan was connected, and Your accounts said "Sync failed: your record has a file
this sync can't add to". The fetch wrote its record as one TRADE_HISTORY-shaped file and refused
any earlier file in another shape, and a Global file never is.

Gate 1: a record from a Global upload, alone or joined with a TRADE_HISTORY file, takes a sync,
and the fetched fills join it through the join of the two files. Gate 2: on a day both cover the
fetched fills win; a Global day the fetch doesn't cover is kept as it was. Gate 3: the first
sync after a Global upload reaches back to the first day the files hold. Gate 4: a file in no
Dhan shape (one that can't be opened) still stops the sync and leaves his record as it was.
Gate 5 is the staging check on the ticket.

Every file, fill and token here is made up; a fake Dhan stands in for Dhan. The arithmetic of
each fixture is worked by hand in its comment.
"""

from __future__ import annotations

from datetime import time
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

from sqlalchemy import select

from services.production.db import models as m
from services.production.db.session import make_session
from tests.helpers.dhan_fake import FakeDhan, api_trade, made_up_token
from tests.helpers.dhan_joined_files import GLOBAL_TEXT, TRADE_TEXT, global_file
from tests.helpers.form_token import token_for
from tests.helpers.upload import upload

IST = ZoneInfo("Asia/Kolkata")
DHAN_ID = "1000000001"

# A Global Transactions file alone, two days. Each row: 65 units, Dhan's charges 5.00 + 0.90 +
# 2.00 + 0.01 + 0.09 + 2.00 + 0.00 = 10.00.
GLOBAL_ALONE = global_file(
    [
        # 6 Apr: NIFTY 23000 CE (9 Apr), bought 6500.00 and sold 7150.00, so 100.00 in and
        # 110.00 out. Gross (110.00 - 100.00) x 65 = 650.00. The fetch does not cover this day.
        ("06 Apr 2026 00:00:00", "OPT NIFTY 09 Apr 2026 23000 CE", "NSE", "700001", "65",
         "6500.00", "65", "7150.00", "5.00", "0.90", "2.00", "0.01", "0.09", "2.00", "0.00",
         "640.00"),
        # 7 Apr: NIFTY 23100 CE (9 Apr), bought 3250.00 and sold 3900.00, so 50.00 in and
        # 60.00 out. Gross (60.00 - 50.00) x 65 = 650.00. The fetch covers this day.
        ("07 Apr 2026 00:00:00", "OPT NIFTY 09 Apr 2026 23100 CE", "NSE", "700002", "65",
         "3250.00", "65", "3900.00", "5.00", "0.90", "2.00", "0.01", "0.09", "2.00", "0.00",
         "640.00"),
    ]
)  # fmt: skip


def _nifty_fill(n: int, ts: str, side: str, price: float) -> dict:
    """A made-up fill of NIFTY 09 APR 23100 CALL, 65 units, as Dhan's Trade History sends it."""
    fill = api_trade(n, ts, side, 65, price)
    fill.update(
        exchangeSegment="NSE_FNO",
        instrument="OPTIDX",
        customSymbol="NIFTY 09 APR 23100 CALL",
        securityId="434343",
        drvExpiryDate="2026-04-09",
        drvStrikePrice=23100.0,
    )
    return fill


# What Dhan's API sends for 7 Apr: the 23100 CALL bought 09:30 at 50.00 and sold 10:15 at 61.00.
# Gross (61.00 - 50.00) x 65 = 715.00, not Global's 650.00, so the day shows which one won.
FETCHED_7_APR = [
    _nifty_fill(71, "2026-04-07 09:30:00", "BUY", 50.00),
    _nifty_fill(72, "2026-04-07 10:15:00", "SELL", 61.00),
]


def _connect_and_sync(client, fake: FakeDhan):
    client.app.state.dhan_transport = fake
    answer = client.post(
        "/connect/dhan",
        data={
            "csrf_token": token_for(client),
            "client_id": DHAN_ID,
            "token": made_up_token(DHAN_ID),
            "agree": "yes",
        },
        follow_redirects=False,
    )
    assert answer.status_code == 303
    client.get("/connect/dhan/sync", follow_redirects=False)  # runs the job
    return client.get("/connect/dhan/sync", follow_redirects=False)  # where it ended


def _upload_both(client) -> None:
    answer = client.post(
        "/upload",
        data={"csrf_token": token_for(client), "broker": "dhan"},
        files=[
            ("file", ("TRADE_HISTORY_CSV_made_up.csv", TRADE_TEXT.encode(), "text/csv")),
            ("file", ("global.csv", GLOBAL_TEXT.encode(), "text/csv")),
        ],
        follow_redirects=False,
    )
    assert answer.status_code == 303, answer.text[:300]


def _record(engine) -> list[tuple[str, Decimal, time | None]]:
    """His current record's trips: day, gross, and entry time in IST (None for a day-level trip
    with no time, which Global's are, at midnight)."""
    with make_session(engine) as sess:
        latest = sess.scalars(
            select(m.Import)
            .join(m.Trip, m.Trip.import_id == m.Import.id)
            .order_by(m.Import.id.desc())
        ).first()
        assert latest is not None, "he has a record"
        trips = sess.scalars(select(m.Trip).where(m.Trip.import_id == latest.id)).all()
        out = []
        for t in trips:
            at = t.entry_ts.astimezone(IST).time() if t.entry_ts is not None else None
            out.append((t.trading_day, Decimal(t.gross), None if at == time(0, 0) else at))
        return sorted(out)


def _failed(engine) -> str | None:
    with make_session(engine) as sess:
        return sess.scalars(select(m.BrokerConnection.fetch_failed)).one()


def _history_urls(fake: FakeDhan) -> list[str]:
    return [url for _, url, _ in fake.calls if "/v2/trades/" in url]


# ---------- gates 1 and 2: a Global record takes a sync; the fetched fills win their day ----------


def test_a_global_upload_alone_takes_a_sync_and_the_fetched_day_wins(client, engine):
    """6 Apr stays Global's (650.00, no time); 7 Apr is the fetch's (715.00, from 09:30)."""
    assert upload(client, content=GLOBAL_ALONE.encode(), name="global.csv").status_code == 303
    assert _record(engine) == [
        ("2026-04-06", Decimal("650.00"), None),
        ("2026-04-07", Decimal("650.00"), None),
    ]
    onward = _connect_and_sync(client, FakeDhan(FETCHED_7_APR))
    assert _failed(engine) is None, "the sync was refused"
    assert onward.headers.get("location") == "/?connected=dhan"
    assert _record(engine) == [
        ("2026-04-06", Decimal("650.00"), None),
        ("2026-04-07", Decimal("715.00"), time(9, 30)),
    ]


def test_a_global_and_trade_history_record_takes_a_sync(client, engine):
    """The made-up pair (tests/helpers/dhan_joined_files.py): 6 Apr from the trade-level file
    (650.00, 10:00), 7 Apr only in Global (650.00), the 23500 CALL bought 8 Apr 14:00 in the
    trade-level file and sold 9 Apr in Global (650.00). The fetch brings 7 Apr: 715.00 from
    09:30. Every other day stays as it was."""
    _upload_both(client)
    before = _record(engine)
    assert before == [
        ("2026-04-06", Decimal("650.00"), time(10, 0)),
        ("2026-04-07", Decimal("650.00"), None),
        ("2026-04-08", Decimal("650.00"), time(14, 0)),
    ]
    _connect_and_sync(client, FakeDhan(FETCHED_7_APR))
    assert _failed(engine) is None, "the sync was refused"
    assert _record(engine) == [
        ("2026-04-06", Decimal("650.00"), time(10, 0)),
        ("2026-04-07", Decimal("715.00"), time(9, 30)),
        ("2026-04-08", Decimal("650.00"), time(14, 0)),
    ]


def test_a_sync_that_brings_nothing_leaves_a_joined_record_whole(client, engine):
    """The fetch reaches back to 6 Apr but Dhan sends no fills: no day of either file is lost."""
    _upload_both(client)
    before = _record(engine)
    _connect_and_sync(client, FakeDhan([]))
    assert _failed(engine) is None
    assert _record(engine) == before


# ---------- gate 3: the first sync reaches back to the first day the files hold ----------


def test_the_first_sync_after_a_global_upload_starts_on_its_first_day(client, engine):
    upload(client, content=GLOBAL_ALONE.encode(), name="global.csv")
    fake = FakeDhan(FETCHED_7_APR)
    _connect_and_sync(client, fake)
    urls = _history_urls(fake)
    assert urls and all("/v2/trades/2026-04-06/" in url for url in urls)


def test_the_first_sync_after_both_files_starts_on_their_first_day(client, engine):
    _upload_both(client)
    fake = FakeDhan([])
    _connect_and_sync(client, fake)
    urls = _history_urls(fake)
    assert urls and all("/v2/trades/2026-04-06/" in url for url in urls)


# ---------- gate 4: a file the sync can't open still stops it, his record as it was ----------


def test_a_global_file_that_cant_be_opened_still_stops_the_sync(client, engine):
    upload(client, content=GLOBAL_ALONE.encode(), name="global.csv")
    before = _record(engine)
    with make_session(engine) as sess:
        raw = sess.scalars(select(m.RawFile)).one()
        stored = Path(client.app.state.settings.file_store) / f"{raw.sha256}.enc"
    stored.unlink()
    fake = FakeDhan(FETCHED_7_APR)
    _connect_and_sync(client, fake)
    assert _failed(engine) == "not_carried"
    assert _record(engine) == before
    assert _history_urls(fake) == [], "Dhan was asked for trades"
    account = client.get("/account").text
    assert "your record has a file this sync can't add to" in account.replace("&#39;", "'")


# ---------- a day the Global file covers keeps Dhan's own charges ----------
#
# The fetched rows carry no charges (the trade-level shape has no charges column), so on a day
# the Global file also covers, the day takes the fetch's fills (times and prices) and keeps the
# Global row's charges, contract by contract. A day the Global file doesn't cover is charged as
# before, from the rate table.


def _fees(engine) -> dict[str, list[Decimal]]:
    """His current record's charges, trip by trip, by trading day."""
    with make_session(engine) as sess:
        latest = sess.scalars(
            select(m.Import)
            .join(m.Trip, m.Trip.import_id == m.Import.id)
            .order_by(m.Import.id.desc())
        ).first()
        assert latest is not None, "he has a record"
        trips = sess.scalars(select(m.Trip).where(m.Trip.import_id == latest.id)).all()
        out: dict[str, list[Decimal]] = {}
        for t in sorted(trips, key=lambda t: (t.trading_day, t.entry_ts)):
            out.setdefault(t.trading_day, []).append(Decimal(t.fees))
        return out


def test_a_synced_day_the_global_file_covers_keeps_its_charges(client, engine):
    """GLOBAL_ALONE's 7 Apr row states Dhan's charges for the 23100 CE: 5.00 + 0.90 + 2.00 +
    0.01 + 0.09 + 2.00 + 0.00 = 10.00. The fetch brings that day's fills (715.00 gross, from
    09:30) with no charges, so the day's one trip keeps 10.00 and nets 715.00 - 10.00 = 705.00.
    6 Apr, not fetched, stays Global's: 10.00."""
    upload(client, content=GLOBAL_ALONE.encode(), name="global.csv")
    _connect_and_sync(client, FakeDhan(FETCHED_7_APR))
    assert _failed(engine) is None
    assert _fees(engine) == {"2026-04-06": [Decimal("10.00")], "2026-04-07": [Decimal("10.00")]}
    with make_session(engine) as sess:
        newest = sess.scalars(select(m.Trip).order_by(m.Trip.import_id.desc())).first()
        assert newest is not None
        nets = sess.scalars(
            select(m.Trip.net).where(
                m.Trip.import_id == newest.import_id, m.Trip.trading_day == "2026-04-07"
            )
        ).all()
    assert [Decimal(n) for n in nets] == [Decimal("705.00")]


# 7 Apr, two trips of the 23100 CE in one Global row: 130 units, bought 6500.00 and sold
# 7800.00, Dhan's charges 8.00 + 1.44 + 3.00 + 0.02 + 0.14 + 1.40 + 0.00 = 14.00.
GLOBAL_TWO_TRIPS = global_file(
    [
        ("07 Apr 2026 00:00:00", "OPT NIFTY 09 Apr 2026 23100 CE", "NSE", "700003", "130",
         "6500.00", "130", "7800.00", "8.00", "1.44", "3.00", "0.02", "0.14", "1.40", "0.00",
         "1286.00"),
    ]
)  # fmt: skip

# The fetch: two trips of 65 units, each 50.00 in and 60.00 out (3250.00 and 3900.00 a fill).
# The row's 14.00 goes to the day's four fills by value, of 14300.00 in all:
#   9:30 BUY  14.00 x 3250 / 14300 = 3.1818 -> 3.18
#   9:45 SELL 14.00 x 3900 / 14300 = 3.8181 -> 3.82
#  10:00 BUY  3.18
#  10:15 SELL what is left, 14.00 - 3.18 - 3.82 - 3.18 = 3.82
# so each trip carries 3.18 + 3.82 = 7.00, and the day 14.00, Dhan's own figure.
FETCHED_7_APR_TWO_TRIPS = [
    _nifty_fill(73, "2026-04-07 09:30:00", "BUY", 50.00),
    _nifty_fill(74, "2026-04-07 09:45:00", "SELL", 60.00),
    _nifty_fill(75, "2026-04-07 10:00:00", "BUY", 50.00),
    _nifty_fill(76, "2026-04-07 10:15:00", "SELL", 60.00),
]


def test_a_covered_days_charges_are_shared_by_its_fills_value(client, engine):
    upload(client, content=GLOBAL_TWO_TRIPS.encode(), name="global.csv")
    assert _fees(engine) == {"2026-04-07": [Decimal("14.00")]}
    _connect_and_sync(client, FakeDhan(FETCHED_7_APR_TWO_TRIPS))
    assert _failed(engine) is None
    assert _fees(engine) == {"2026-04-07": [Decimal("7.00"), Decimal("7.00")]}


def test_the_joined_reader_keeps_charges_only_on_the_days_global_covers():
    """Read straight from the made-up pair (tests/helpers/dhan_joined_files.py). 6 Apr is in
    both files: its Global row's 10.00 goes to the trade-level fills by value, 6500.00 and
    7150.00 of 13650.00: BUY 10.00 x 6500 / 13650 = 4.7619 -> 4.76, SELL 10.00 - 4.76 = 5.24.
    8 Apr is only in the trade-level file: its BUY carries no charges from the file, so the
    rate table still prices it, as today. 7 Apr and 9 Apr stay Global's own: 10.00 and 6.00."""
    from services.production.ctr.adapters import dhan_joined
    from services.production.ctr.intake import pipeline as pl

    got = dhan_joined.parse(
        pl.combine([TRADE_TEXT, GLOBAL_TEXT]).splitlines(), trader_id="t", raw_hash="0" * 64
    )
    by_day: dict[str, list[Decimal]] = {}
    for f in got.fills:
        if f.fill_id in got.fill_charges:
            by_day.setdefault(str(f.ts.astimezone(IST).date()), []).append(
                got.fill_charges[f.fill_id]
            )
    assert sorted(by_day["2026-04-06"]) == [Decimal("4.76"), Decimal("5.24")]
    assert "2026-04-08" not in by_day
    assert sum(by_day["2026-04-07"]) == Decimal("10.00")
    assert sum(by_day["2026-04-09"]) == Decimal("6.00")
