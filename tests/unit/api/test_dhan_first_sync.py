"""TICKET-1453: Dhan's first sync brings his whole history, however long Dhan takes over it.

Found on rikk's end-to-end Dhan UAT on staging: the read-only check passed, then pulling his trades
stopped with "Sync failed: Dhan didn't answer". Dhan had answered every page (20 fills a page,
0.3 to 1.3 s each); the whole history had to come back within one visit's 10 seconds.

Gate 1: a first sync of 60 pages at 0.5 s a page (30 s in all, on a made-up clock) completes and
writes every trade. Gate 2: it runs as the Syncing page's background job, its checklist moves
through "Pulling your trades" page by page, and a later top-up on a visit keeps the visit's limit.
Gate 3: a real outage still reads "didn't answer", a rejected token still asks him to connect
again, and running out of time is its own kind, never "didn't answer". Gate 4: Home, opened
while the sync runs, shows the sync's progress. Gate 5 is the staging check on the ticket.

Every trade, token and clock below is made up; a fake Dhan stands in for Dhan, so no broker is
called. The arithmetic of each fixture is worked by hand in its comment.
"""

from __future__ import annotations

import html as html_lib
import logging
import re
from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import func, select, update

from services.production.accounts import broker_connection as bc
from services.production.accounts import dhan_client as dc
from services.production.api import broker_fetch as bf
from services.production.api import connect_sync as cy
from services.production.db import models as m
from services.production.db.session import make_session
from tests.helpers.dhan_fake import (
    CLEAN_AS_API,
    Clock,
    FakeDhan,
    PagedDhan,
    a_year_of_pages,
    made_up_token,
)
from tests.helpers.form_token import token_for

DHAN_ID = "1000000001"
DIDNT_ANSWER = "Sync failed: Dhan didn't answer"


def _text(page: str) -> str:
    return re.sub(r"\s+", " ", html_lib.unescape(re.sub(r"<[^>]+>", " ", page))).strip()


def _on_clock(monkeypatch, clock: Clock) -> None:
    """The client's budget reads this made-up clock, so no test waits on a real one."""
    monkeypatch.setattr(dc, "time", SimpleNamespace(monotonic=clock.monotonic))


def _connect(client, transport, token: str | None = None):
    """Connect Dhan (the profile check answers from the fake), stopping at the Syncing page."""
    client.app.state.dhan_transport = transport
    answer = client.post(
        "/connect/dhan",
        data={
            "csrf_token": token_for(client),
            "client_id": DHAN_ID,
            "token": token or made_up_token(DHAN_ID),
            "agree": "yes",
        },
        follow_redirects=False,
    )
    assert answer.status_code == 303 and answer.headers["location"] == "/connect/dhan/sync"
    return answer


def _row(engine) -> m.BrokerConnection:
    with make_session(engine) as sess:
        return sess.scalars(
            select(m.BrokerConnection).where(m.BrokerConnection.broker == "dhan")
        ).one()


def _set(engine, **values) -> None:
    with make_session(engine) as sess:
        sess.execute(
            update(m.BrokerConnection).where(m.BrokerConnection.broker == "dhan").values(**values)
        )
        sess.commit()


def _trips_by_day(engine) -> dict[str, int]:
    with make_session(engine) as sess:
        rows = sess.execute(
            select(m.Trip.trading_day, func.count(m.Trip.id)).group_by(m.Trip.trading_day)
        ).all()
    return {day: n for day, n in rows}


def _trader_id(engine) -> int:
    with make_session(engine) as sess:
        return sess.scalars(select(m.BrokerConnection.trader_id)).one()


# ---------- gate 1: the whole history comes back, with no visit's limit on it ----------


def test_a_first_sync_of_60_pages_at_half_a_second_each_writes_every_trade(
    client, engine, monkeypatch
):
    """60 pages x 0.5 s = 30 s of Dhan, three times one visit's 10 s. Each page is one day of 10
    round trips (20 fills): 60 days, 1,200 fills, 600 trips, 10 on each day. Under the visit's
    limit the run stopped after page 19 (pages 0..19 asked at t = 0.0 .. 9.5 s; at t = 10.0 none
    is left), holding 400 fills, and wrote nothing."""
    clock = Clock()
    _on_clock(monkeypatch, clock)
    fake = PagedDhan(a_year_of_pages(), clock=clock, seconds=0.5)
    _connect(client, fake)
    client.get("/connect/dhan/sync", follow_redirects=False)  # runs the job, then he is gone

    days = _trips_by_day(engine)
    assert sum(days.values()) == 600
    assert len(days) == 60 and set(days.values()) == {10}
    assert min(days) == "2026-09-15" and max(days) == "2026-11-13"  # 15 Sep + 59 days
    trades_pages = [url for _, url, _ in fake.calls if "/v2/trades/" in url]
    assert len(trades_pages) == 61  # pages 0..59, and the empty page 60 that ends it
    assert clock.at - 1000.0 == pytest.approx(30.5)  # 61 pages x 0.5 s
    row = _row(engine)
    assert row.last_fetched_at is not None and row.fetch_failed is None
    onward = client.get("/connect/dhan/sync", follow_redirects=False)
    assert onward.headers["location"] == "/?connected=dhan"


def test_the_first_sync_has_its_own_limit_inside_the_runs_claim():
    """A first sync is bounded too, but by minutes, not a visit's seconds; and it ends before the
    claim on his connection goes stale, so a visit never starts a second run beside it."""
    first = getattr(bf, "FIRST_SYNC_BUDGET_SECONDS", None)
    assert first is not None, "the first sync has a limit of its own"
    assert first > 10 * bf.VISIT_BUDGET_SECONDS
    assert first < bc.FETCH_RUN_STALE.total_seconds()
    # 20 fills a page at Dhan's slowest page seen (1.3 s): the limit holds far more than a year
    # of an active account (48 pages on the UAT), and the page guard never cuts it short first.
    assert first / 1.3 > 300
    assert dc.MAX_PAGES * 1.3 > first


# ---------- gate 2: a background job, ticked page by page; a top-up keeps the visit's limit ----------


def test_the_checklist_moves_through_pulling_your_trades_page_by_page(client, engine, monkeypatch):
    """As each page is asked for, the Syncing card reads the fills that have come so far: 20 a
    page, so at page n it has 20 x n. Page 0 has none yet, so it shows no count."""
    clock = Clock()
    _on_clock(monkeypatch, clock)
    seen: list[tuple[str, str]] = []

    def look(page: int) -> None:
        state = client.app.state.connect_syncs[(_trader_id(engine), "dhan")]
        pulling = next(
            i
            for i in cy._syncing_card("dhan", state)["items"]
            if i["label"] == "Pulling your trades"
        )
        seen.append((pulling["state"], pulling["detail"]))

    fake = PagedDhan(a_year_of_pages(days=5), clock=clock, seconds=0.5, on_page=look)
    _connect(client, fake)
    client.get("/connect/dhan/sync", follow_redirects=False)
    assert seen == [
        ("now", ""),
        ("now", "20 fills so far"),
        ("now", "40 fills so far"),
        ("now", "60 fills so far"),
        ("now", "80 fills so far"),
        ("now", "100 fills so far"),  # page 5, the empty one that ends the history
    ]


def test_leaving_the_page_does_not_stop_the_job(client, engine, monkeypatch):
    """He opens the Syncing page once and never asks again: the job pulls all 3 pages (3 days x
    10 trips = 30 trips) and writes them."""
    clock = Clock()
    _on_clock(monkeypatch, clock)
    _connect(client, PagedDhan(a_year_of_pages(days=3), clock=clock, seconds=1.3))
    client.get("/connect/dhan/sync", follow_redirects=False)
    assert sum(_trips_by_day(engine).values()) == 30


def _top_up_due(client, engine, monkeypatch, *, seconds: float):
    """Connected and synced once, a day ago: the next visit fetches from that day, a top-up."""
    clock = Clock()
    _on_clock(monkeypatch, clock)
    _connect(client, FakeDhan(CLEAN_AS_API))
    client.get("/connect/dhan/sync", follow_redirects=False)
    synced = datetime.now(UTC) - timedelta(days=1)
    _set(engine, last_fetched_at=synced)
    fake = PagedDhan(clock=clock, seconds=seconds, endless=CLEAN_AS_API)
    client.app.state.dhan_transport = fake
    return fake, synced


def test_a_daily_top_up_on_a_visit_stays_within_the_visits_limit(client, engine, monkeypatch):
    """2 s a page, never ending: pages 0..4 are asked at t = 0, 2, 4, 6, 8 s; at t = 10 s the
    visit's 10 s are spent and no sixth page is asked. The since-point stays where it was."""
    fake, synced = _top_up_due(client, engine, monkeypatch, seconds=2.0)
    answer = client.get("/", follow_redirects=False)
    assert answer.status_code in (200, 303)
    assert len([url for _, url, _ in fake.calls if "/v2/trades/" in url]) == 5
    row = _row(engine)
    assert row.last_fetched_at is not None
    assert abs((row.last_fetched_at.replace(tzinfo=UTC) - synced).total_seconds()) < 1


# ---------- gate 3: what each failure is kept as ----------


def test_running_out_of_time_is_never_kept_as_dhan_didnt_answer(client, engine, monkeypatch):
    fake, _ = _top_up_due(client, engine, monkeypatch, seconds=2.0)
    client.get("/", follow_redirects=False)
    assert _row(engine).fetch_failed == "out_of_time"
    account = _text(client.get("/account").text)
    assert "Sync failed" in account and DIDNT_ANSWER not in account


def test_a_first_sync_past_its_own_limit_is_out_of_time_too(client, engine, monkeypatch):
    """5 s a page, never ending: the first sync's limit runs out long before Dhan stops. The
    card says it couldn't pull his trades; the kind kept is out_of_time, not no_answer."""
    clock = Clock()
    _on_clock(monkeypatch, clock)
    _connect(client, PagedDhan(clock=clock, seconds=5.0, endless=CLEAN_AS_API))
    client.get("/connect/dhan/sync", follow_redirects=False)
    assert _row(engine).fetch_failed == "out_of_time"
    page = _text(client.get("/connect/dhan/sync", follow_redirects=False).text)
    assert "The sync couldn't pull your trades" in page


def test_a_sync_now_that_runs_out_of_time_never_says_dhan_didnt_answer(client, engine, monkeypatch):
    """Sync now waits as a visit does (10 s): at 2 s a page it runs out after page 4, and the
    sentence after the tap names the time, not Dhan."""
    _top_up_due(client, engine, monkeypatch, seconds=2.0)
    answer = client.post(
        "/connect/dhan/fetch",
        data={"csrf_token": token_for(client), "back": "/account"},
        follow_redirects=False,
    )
    assert "fetch=out_of_time" in answer.headers["location"]
    page = _text(client.get(answer.headers["location"]).text)
    assert "Dhan took longer to send your trades than the sync could wait." in page
    assert "didn't answer" not in page


def test_a_page_cut_short_by_the_limit_is_out_of_time_not_dhan_failing():
    """10 s in all: page 0 takes 9 s, so page 1 may wait 1 s, and it times out at t = 10 s. That
    is the limit running out (Dhan was answering), not Dhan failing to answer."""
    clock = Clock()
    waits: list[float] = []

    def slow(method, url, headers, timeout):
        waits.append(timeout)
        clock.at += 9.0 if not waits[:-1] else timeout
        if len(waits) == 1:
            return 200, b'[{"exchangeTradeId": "1", "orderId": "1"}]'
        raise TimeoutError("timed out")

    client = dc.DhanClient(made_up_token(), transport=slow)
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(dc, "time", SimpleNamespace(monotonic=clock.monotonic))
        with pytest.raises(dc.DhanUnavailable) as raised:
            client.trades(date(2026, 10, 1), date(2026, 10, 31), budget=10.0)
    assert waits == [10.0, 1.0]
    assert type(raised.value).__name__ == "OutOfTime"


def test_a_page_that_fails_with_time_left_is_dhan_failing():
    """Page 0 breaks at once (t = 0 s of 10 s): Dhan failing, not the limit."""
    clock = Clock()

    def broken(method, url, headers, timeout):
        raise TimeoutError("timed out")

    client = dc.DhanClient(made_up_token(), transport=broken)
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(dc, "time", SimpleNamespace(monotonic=clock.monotonic))
        with pytest.raises(dc.DhanUnavailable) as raised:
            client.trades(date(2026, 10, 1), date(2026, 10, 31), budget=10.0)
    assert type(raised.value).__name__ == "DhanUnavailable"


@pytest.mark.parametrize("status", [500, 502, 503])
def test_dhan_answering_5xx_still_reads_dhan_didnt_answer(client, engine, monkeypatch, status):
    _top_up_due(client, engine, monkeypatch, seconds=0.5)
    client.app.state.dhan_transport = FakeDhan(status=status, error={"errorCode": "DH-908"})
    client.get("/", follow_redirects=False)
    assert _row(engine).fetch_failed == "no_answer"
    assert DIDNT_ANSWER in _text(client.get("/account").text)


def test_dhan_timing_out_still_reads_dhan_didnt_answer(client, engine, monkeypatch):
    _top_up_due(client, engine, monkeypatch, seconds=0.5)

    def times_out(method, url, headers, timeout):
        if url.endswith("/v2/profile"):
            return FakeDhan()(method, url, headers, timeout)
        raise TimeoutError("timed out")

    client.app.state.dhan_transport = times_out
    client.get("/", follow_redirects=False)
    assert _row(engine).fetch_failed == "no_answer"
    assert DIDNT_ANSWER in _text(client.get("/account").text)


def test_a_first_sync_dhan_cant_answer_is_still_didnt_answer(client, engine):
    _connect(client, FakeDhan(CLEAN_AS_API))
    client.app.state.dhan_transport = FakeDhan(status=503, error={"errorCode": "DH-908"})
    client.get("/connect/dhan/sync", follow_redirects=False)
    assert _row(engine).fetch_failed == "no_answer"


def test_a_token_dhan_rejects_mid_history_still_asks_him_to_connect_again(
    client, engine, monkeypatch
):
    clock = Clock()
    _on_clock(monkeypatch, clock)
    _connect(client, PagedDhan(a_year_of_pages(), clock=clock, seconds=0.5, reject_at=30))
    client.get("/connect/dhan/sync", follow_redirects=False)
    onward = client.get("/connect/dhan/sync", follow_redirects=False)
    assert onward.headers.get("location") == "/connect/dhan?again=1"
    assert _row(engine).token_ciphertext == ""
    assert _trips_by_day(engine) == {}


def test_no_token_in_the_log_or_on_a_page_through_a_long_sync(client, engine, monkeypatch, caplog):
    clock = Clock()
    _on_clock(monkeypatch, clock)
    token = made_up_token(DHAN_ID)
    with caplog.at_level(logging.DEBUG):
        _connect(client, PagedDhan(clock=clock, seconds=5.0, endless=CLEAN_AS_API), token=token)
        pages = [
            client.get("/connect/dhan/sync").text,
            client.get("/account").text,
            client.get("/", follow_redirects=True).text,
        ]
    assert all(token not in p for p in pages)
    assert token not in caplog.text


# ---------- gate 4: Home while the sync runs shows its progress ----------


def test_home_opened_while_the_sync_runs_shows_the_syncing_page(client, engine):
    """The job has started (its first page is being asked) and he opens Home in another tab: he
    sees the sync's progress, not an empty record or the upload page."""
    _connect(client, FakeDhan(CLEAN_AS_API))
    state = cy._syncs(_request_of(client))
    key = (_trader_id(engine), "dhan")
    with cy._LOCK:
        state[key].started = True
        state[key].parts.append(bf.OPENED)
    home = client.get("/", follow_redirects=False)
    assert home.status_code == 303 and home.headers["location"] == "/connect/dhan/sync"


def test_home_once_the_sync_is_over_is_home_again(client, engine):
    _connect(client, FakeDhan(CLEAN_AS_API))
    client.get("/connect/dhan/sync", follow_redirects=False)
    home = client.get("/", follow_redirects=False)
    assert home.headers.get("location") != "/connect/dhan/sync"


def _request_of(client):
    """What connect_sync reads its state from: the app's state, as a request carries it."""
    return SimpleNamespace(app=client.app)
