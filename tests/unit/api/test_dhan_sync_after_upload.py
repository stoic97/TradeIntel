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
