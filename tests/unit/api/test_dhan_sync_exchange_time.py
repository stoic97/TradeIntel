"""Dhan's live Trade History writes ``exchangeTime`` as "YYYY-MM-DDTHH:MM:SS", not with the space
its docs show. Every fetched row must still be read: after a Global Transactions upload, in a
first sync and in the fuller one after it, and on a record with no Global file, Dhan's own charges
kept.

Every file, fill and token here is made up; a fake Dhan stands in for Dhan. The arithmetic of each
fixture is worked in its comment.
"""

from __future__ import annotations

from decimal import Decimal
from zoneinfo import ZoneInfo

from sqlalchemy import select

from services.production.db import models as m
from services.production.db.session import make_session
from tests.helpers.dhan_fake import FakeDhan, a_year_of_pages, made_up_token
from tests.helpers.dhan_joined_files import global_file
from tests.helpers.form_token import token_for
from tests.helpers.upload import upload

DHAN_ID = "1000000001"
IST = ZoneInfo("Asia/Kolkata")

# One Global row on 16 Sep 2026, a day the fuller sync covers: WIDGETOIL 5000 CE (19 Nov), 100
# units bought 5200.00 and sold 5215.00, Dhan's charges 5.00 + 0.90 + 2.00 + 0.01 + 0.09 + 2.00 +
# 0.00 = 10.00.
GLOBAL = global_file(
    [
        ("16 Sep 2026 00:00:00", "OPT WIDGETOIL 19 Nov 2026 5000 CE", "MCX", "700001", "100",
         "5200.00", "100", "5215.00", "5.00", "0.90", "2.00", "0.01", "0.09", "2.00", "0.00",
         "5.00"),
    ]
)  # fmt: skip


def _as_live(trades: list[dict]) -> list[dict]:
    """The trades as Dhan's live answer writes them: ``exchangeTime`` T-separated, the other two
    times "NA"."""
    out = []
    for t in trades:
        live = dict(t, createTime="NA", updateTime="NA")
        live["exchangeTime"] = t["exchangeTime"].replace(" ", "T")
        out.append(live)
    return out


# a_year_of_pages: 60 days from 15 Sep 2026, 20 fills a day. The first sync brings the last 20
# days (400 fills), the fuller one all 60 (1,200 fills).
PAGES = a_year_of_pages(days=60)
RECENT = _as_live([t for page in PAGES[40:] for t in page])
HISTORY = _as_live([t for page in PAGES for t in page])


def _connect_and_sync(client, fake: FakeDhan) -> None:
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
    client.get("/connect/dhan/sync", follow_redirects=False)


def _sync_again(client, engine, fake: FakeDhan) -> None:
    """A later sync that reaches back over the whole history: the since-point cleared, then
    Scope opened."""
    with make_session(engine) as sess:
        sess.query(m.BrokerConnection).update({"last_fetched_at": None})
        sess.commit()
    client.app.state.dhan_transport = fake
    client.get("/")


def _latest(engine) -> tuple[int, int, list[str]]:
    """The latest import: rows in, rows read, and the reasons of the rows it couldn't read."""
    with make_session(engine) as sess:
        imp = sess.scalars(select(m.Import).order_by(m.Import.id.desc())).first()
        assert imp is not None
        refused = sess.scalars(
            select(m.ImportRow.reason).where(
                m.ImportRow.import_id == imp.id, m.ImportRow.status == "REJECTED"
            )
        ).all()
        return imp.rows_in, imp.rows_parsed, [r or "" for r in refused]


def _trips(engine) -> list[m.Trip]:
    with make_session(engine) as sess:
        latest = sess.scalars(
            select(m.Import)
            .join(m.Trip, m.Trip.import_id == m.Import.id)
            .order_by(m.Import.id.desc())
        ).first()
        assert latest is not None
        return list(sess.scalars(select(m.Trip).where(m.Trip.import_id == latest.id)).all())


def test_both_syncs_after_a_global_upload_read_every_fetched_row(client, engine):
    """First sync: 400 fetched rows (25 Oct to 13 Nov) and the Global row, 16 Sep, which the
    fetch doesn't cover: 401 rows, all read, plus the summary line. Fuller sync: 1,200 fetched
    rows from 15 Sep; 16 Sep is now fetched, so its Global row is set aside as covered: 1,202
    rows, 1,200 read. 600 round trips, every one timed."""
    upload(client, content=GLOBAL.encode(), name="global.csv")
    _connect_and_sync(client, FakeDhan(RECENT))
    assert _latest(engine) == (402, 401, [])
    _sync_again(client, engine, FakeDhan(HISTORY))
    assert _latest(engine) == (1202, 1200, [])
    trips = _trips(engine)
    assert len(trips) == 600
    assert all(t.entry_ts.astimezone(IST).hour == 9 for t in trips), "a trip lost its time"


def test_a_sync_with_no_global_upload_reads_every_row_and_keeps_dhans_charges(client, engine):
    """No upload first. The first sync brings the first 40 days (800 fills, 15 Sep to 24 Oct);
    the later one reaches back to the last day held, 24 Oct, and brings it and the 19 days after
    (420 fills): 780 kept + 420 = 1,200 rows. Each fill states brokerage 10.00 and STT 0.50, so
    each round trip (two fills) carries Dhan's own 2 x 10.50 = 21.00."""
    charged = [dict(t, brokerageCharges=10.0, stt=0.5) for t in HISTORY]
    _connect_and_sync(client, FakeDhan(charged[:800]))
    assert _latest(engine) == (800, 800, [])
    _sync_again(client, engine, FakeDhan(charged[780:]))
    assert _latest(engine) == (1200, 1200, [])
    fees = {Decimal(t.fees) for t in _trips(engine)}
    assert fees == {Decimal("21.00")}
