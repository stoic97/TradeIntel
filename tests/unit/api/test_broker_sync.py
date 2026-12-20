"""TICKET-1338: after each trading day a server job fetches every live broker connection, with
nobody signed in, as opening Scope would.

Gate 1 of the ticket, line by line: the job fetches every live connection; it skips an ended key
and marks it; it records a failure; it never runs two fetches at once for one trader; it does
nothing on a holiday. The founder's change of 20 Dec on the PR: the job runs on every weekday,
skips only a day NSE's calendar knows was shut, and runs anyway on a weekday the calendar has no
data for, recording no missed day there, so a calendar that runs out never stops it. Beside
the gate: consent version 4 says the job exists, and no key, token or account number reaches the
log.

The expected words are typed here from the D9 request on the ticket, not read back from the
module. The holiday and trading days are NSE's own (25 Dec 2026 is in NSE's holiday circular;
18 Dec 2026 is a Friday the exchange traded). Every key, token, secret and client id is made up;
fake transports stand in for Dhan and Kite. No live call is made.
"""

from __future__ import annotations

import logging
import os
import threading
from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from services.production.accounts import broker_connection as bc
from services.production.accounts import consent as cs
from services.production.api import broker_fetch as bf
from services.production.api import broker_sync as bs
from services.production.api import cli, fetch_gaps
from services.production.db import models as m
from services.production.db.session import make_session
from services.shared.schemas import scope_v1 as s
from tests.helpers import worlds
from tests.helpers.dhan_fake import CLEAN_AS_API, FakeDhan, made_up_token
from tests.helpers.kite_fake import (
    ACCESS_TOKEN,
    API_KEY,
    API_SECRET,
    CLIENT_ID,
    SAME_DAY_AS_KITE,
    FakeKite,
)
from tests.helpers.kite_fake import connect as kite_connect

TRADING_DAY = date(2026, 12, 18)  # a Friday NSE traded
HOLIDAY = date(2026, 12, 25)  # Christmas, in NSE's holiday circular
SATURDAY = date(2026, 12, 19)
NO_DATA = date(2027, 3, 1)  # a Monday past the last day the kept calendar speaks for
NO_DATA_SATURDAY = date(2027, 3, 6)
DHAN_ACCOUNT = "1000000001"  # the made-up client id inside made_up_token()

HOW_OFTEN_V4 = (
    "After each trading day, and when you open Scope, we fetch the trades you've made since the "
    "last time."
)
HOW_OFTEN_V3 = "When you open Scope, we fetch the trades you've made since the last time."
LETS_US_V4 = (
    "You let us fetch your trades from your broker after each trading day, and when you open "
    "Scope, until you disconnect."
)
LETS_US_V3 = (
    "You let us fetch your trades from your broker each time you open Scope, until you disconnect."
)
NEEDS_RECONNECT = "Needs reconnect"
SYNC_FAILED = "Sync failed: {reason}"


def _trader(sess, login_id: str) -> m.Trader:
    return sess.scalars(select(m.Trader).where(m.Trader.login_id == login_id)).one()


def _keep_dhan(engine, login_id: str, token: str, *, ended: bool = False) -> None:
    with make_session(engine) as sess:
        trader = _trader(sess, login_id)
        bc.grant(sess, trader)
        bc.store_key(
            sess,
            trader,
            "dhan",
            token,
            os.environ["SCOPE_FILE_KEY"],
            expires_at=datetime.now(UTC) + timedelta(hours=20),
            account=DHAN_ACCOUNT,
        )
        sess.commit()
    if ended:
        _end_key(engine, login_id, "dhan")


def _end_key(engine, login_id: str, broker: str) -> None:
    """The broker's key ended an hour ago (store_key refuses an ended key, so it is moved)."""
    with make_session(engine) as sess:
        row = _row(sess, login_id, broker)
        assert row is not None
        row.key_expires_at = datetime.now(UTC) - timedelta(hours=1)
        sess.commit()


def _row(sess, login_id: str, broker: str) -> m.BrokerConnection | None:
    trader = _trader(sess, login_id)
    return sess.scalars(
        select(m.BrokerConnection).where(
            m.BrokerConnection.trader_id == trader.id, m.BrokerConnection.broker == broker
        )
    ).first()


def _two_connected(engine):
    """rikk with a Dhan key, "other" with Zerodha connected through Kite's sign-in."""
    rikk = worlds.client_of(worlds.TWO_TRADERS, engine)
    other = worlds.log_in(rikk.app, "other")
    assert kite_connect(other).status_code == 303
    _keep_dhan(engine, worlds.LOGIN_ID, made_up_token())
    dhan, kite = FakeDhan(CLEAN_AS_API), FakeKite(SAME_DAY_AS_KITE)
    rikk.app.state.dhan_transport = dhan
    rikk.app.state.kite_transport = kite
    return rikk, dhan, kite


def _run(app, engine, *, today: date = TRADING_DAY, **kw) -> list[bs.Outcome]:
    with make_session(engine) as sess:
        return bs.run(sess, SimpleNamespace(app=app), today=today, **kw)


def _trades_calls(fake) -> list:
    return [c for c in fake.calls if "/trades" in c[1]]


# ---------- consent version 4 says the job exists; every other sentence is version 3's ----------


def test_version_4_is_in_force_and_reviewed_by_the_founders_ruling():
    """TICKET-1269 comment 18773, rikk as founder, 20 Dec 2026: v4 is reviewed when it merges."""
    assert cs.BROKER_PULL.version == "broker-4"
    assert cs.version_in_force(s.ConsentPurpose.BROKER_PULL) == "broker-4"
    assert cs.BROKER_PULL.reviewed is True
    cs.require_reviewed(cs.BROKER_PULL, development_data=False)


def test_version_4_says_after_each_trading_day_and_when_he_opens_scope():
    assert cs.BROKER_PULL.how_often == HOW_OFTEN_V4
    assert LETS_US_V4 in cs.BROKER_PULL.purpose.body
    assert "each time you open Scope" not in cs.broker_pull_wording()
    assert "How often: " + HOW_OFTEN_V4 in cs.broker_pull_wording()
    assert cs.BROKER_PULL.after_close is True


def test_every_other_sentence_of_version_4_is_version_3s():
    v3 = cs.broker_text("broker-3-draft")
    v4 = cs.BROKER_PULL
    assert v3 is not None and v3.how_often == HOW_OFTEN_V3 and v3.after_close is False
    assert v4.purpose.title == v3.purpose.title
    assert v4.purpose.key == v3.purpose.key and v4.purpose.enum == v3.purpose.enum
    assert v4.purpose.body == v3.purpose.body.replace(LETS_US_V3, LETS_US_V4)
    assert LETS_US_V3 in v3.purpose.body and LETS_US_V4 in v4.purpose.body
    assert v4.what_we_fetch == v3.what_we_fetch
    assert v4.how_long == v3.how_long
    assert v4.how_to_stop == v3.how_to_stop
    assert v4.what_stopping_keeps == v3.what_stopping_keeps
    assert v4.brokers == v3.brokers
    assert v4.promise == v3.promise
    v3_words = cs.broker_pull_wording(v3).replace("[broker-3-draft]", "[broker-4]")
    assert cs.broker_pull_wording(v4) == v3_words.replace(HOW_OFTEN_V3, HOW_OFTEN_V4).replace(
        LETS_US_V3, LETS_US_V4
    )


def test_a_grant_on_version_3_is_asked_again(engine):
    worlds.client_of(worlds.TWO_TRADERS, engine)
    with make_session(engine) as sess:
        trader = _trader(sess, worlds.LOGIN_ID)
        sess.add(
            m.ConsentEvent(
                trader_id=trader.id,
                purpose=s.ConsentPurpose.BROKER_PULL,
                scope="v1",
                terms_version="broker-3-draft",
                granted=True,
                at=datetime.now(UTC),
                method="web",
                wording_shown=cs.broker_pull_wording(cs.broker_text("broker-3-draft")),
            )
        )
        sess.commit()
        assert bc.has_grant_in_force(sess, trader) is False


@pytest.mark.parametrize("broker", ["dhan", "zerodha"])
def test_the_connect_page_shows_the_version_4_sentence_before_he_agrees(client, broker):
    """The sentence that says the job exists is on the page he agrees on, not only on the row."""
    page = client.get(f"/connect/{broker}").text.replace("&#39;", "'")
    assert 'name="agree"' in page
    assert HOW_OFTEN_V4 in page
    assert HOW_OFTEN_V3 not in page.replace(HOW_OFTEN_V4, "")


# ---------- trading days: every weekday but a holiday the calendar knows ----------


def test_a_day_nse_traded_is_a_trading_day():
    assert bs.trading_day(TRADING_DAY) == bs.TRADING


@pytest.mark.parametrize("day", [HOLIDAY, SATURDAY, NO_DATA_SATURDAY])
def test_a_holiday_or_a_weekend_is_not(day):
    assert bs.trading_day(day) == bs.CLOSED


def test_a_day_the_calendar_has_no_data_for_is_unknown():
    assert bs.trading_day(NO_DATA) == bs.UNKNOWN


def test_the_job_skips_a_known_holiday(engine):
    rikk, dhan, kite = _two_connected(engine)
    _end_key(engine, "other", "zerodha")
    assert _run(rikk.app, engine, today=HOLIDAY) == []
    assert dhan.calls == [] and _trades_calls(kite) == []
    with make_session(engine) as sess:
        assert fetch_gaps.missed(sess, _trader(sess, "other"), "zerodha") == []


@pytest.mark.parametrize("day", [SATURDAY, NO_DATA_SATURDAY])
def test_the_job_skips_a_weekend(engine, day):
    rikk, dhan, kite = _two_connected(engine)
    assert _run(rikk.app, engine, today=day) == []
    assert dhan.calls == [] and _trades_calls(kite) == []


def test_the_job_runs_on_an_unknown_weekday_and_records_no_missed_day(engine, caplog):
    rikk, dhan, kite = _two_connected(engine)
    _end_key(engine, "other", "zerodha")
    caplog.set_level(logging.INFO)
    outcomes = {o.broker: o.word for o in _run(rikk.app, engine, today=NO_DATA)}
    assert outcomes == {"dhan": "done", "zerodha": "reconnect"}
    assert _trades_calls(dhan) and _trades_calls(kite) == []
    assert "calendar has no data for 2027-03-01; syncing anyway" in caplog.text
    with make_session(engine) as sess:
        assert _row(sess, "other", "zerodha").sync_state == bs.RECONNECT
        assert bc.missed_days(sess, _trader(sess, "other"), "zerodha") == []


# ---------- gate 1: every live connection is fetched, through each broker's own fetcher ----------


def test_the_registry_holds_a_fetcher_for_each_connected_broker():
    assert set(bs.FETCHERS) == {"dhan", "zerodha"}


def test_the_job_fetches_every_live_connection(engine):
    rikk, dhan, kite = _two_connected(engine)
    outcomes = _run(rikk.app, engine)
    assert sorted((o.broker, o.word) for o in outcomes) == [("dhan", "done"), ("zerodha", "done")]
    assert _trades_calls(dhan) and _trades_calls(kite)
    with make_session(engine) as sess:
        for login_id, broker in ((worlds.LOGIN_ID, "dhan"), ("other", "zerodha")):
            row = _row(sess, login_id, broker)
            assert row is not None and row.last_fetched_at is not None, broker
            assert row.sync_state is None and row.fetch_started_at is None, broker


def test_the_job_fetches_even_right_after_a_visit(engine):
    """A visit within 15 minutes does not call Dhan again; the job after the close always does."""
    rikk, dhan, _ = _two_connected(engine)
    rikk.get("/", follow_redirects=False)
    before = len(_trades_calls(dhan))
    assert before > 0
    _run(rikk.app, engine)
    assert len(_trades_calls(dhan)) > before


def test_a_trader_whose_grant_is_not_on_version_4_is_not_fetched(engine):
    rikk, dhan, _ = _two_connected(engine)
    with make_session(engine) as sess:  # a later grant, on version 3: the ledger is insert-only
        sess.add(
            m.ConsentEvent(
                trader_id=_trader(sess, worlds.LOGIN_ID).id,
                purpose=s.ConsentPurpose.BROKER_PULL,
                scope="v1",
                terms_version="broker-3-draft",
                granted=True,
                at=datetime.now(UTC),
                method="web",
                wording_shown="[broker-3-draft] x",
            )
        )
        sess.commit()
    outcomes = {o.broker: o for o in _run(rikk.app, engine)}
    assert (outcomes["dhan"].word, outcomes["dhan"].reason) == ("skipped", "consent")
    assert dhan.calls == []


# ---------- an ended key is never called: marked, and the day recorded as missed ----------


def test_an_ended_dhan_key_is_not_called_and_is_marked_needs_reconnect(engine):
    rikk, dhan, _ = _two_connected(engine)
    _end_key(engine, worlds.LOGIN_ID, "dhan")
    outcomes = {o.broker: o for o in _run(rikk.app, engine)}
    assert outcomes["dhan"].word == "reconnect"
    assert dhan.calls == []
    with make_session(engine) as sess:
        row = _row(sess, worlds.LOGIN_ID, "dhan")
        assert row is not None, "the job keeps the row, so the chip and his accounts can say so"
        assert row.sync_state == bs.RECONNECT
    assert bs.label(bs.RECONNECT, None, "Dhan") == NEEDS_RECONNECT


def test_an_ended_zerodha_key_is_not_called_and_the_day_is_recorded_as_missed(engine):
    rikk, _, kite = _two_connected(engine)
    _end_key(engine, "other", "zerodha")
    outcomes = {o.broker: o for o in _run(rikk.app, engine)}
    assert outcomes["zerodha"].word == "reconnect"
    assert _trades_calls(kite) == []
    with make_session(engine) as sess:
        trader = _trader(sess, "other")
        assert TRADING_DAY in fetch_gaps.missed(sess, trader, "zerodha")
        assert _row(sess, "other", "zerodha").sync_state == bs.RECONNECT


def test_a_zerodha_app_with_no_days_key_left_records_the_day_as_missed(engine):
    """A visit deletes an ended day's key; his app stays, and the job still records the day."""
    rikk, _, kite = _two_connected(engine)
    with make_session(engine) as sess:
        sess.delete(_row(sess, "other", "zerodha"))
        sess.commit()
    outcomes = {o.broker: o for o in _run(rikk.app, engine)}
    assert outcomes["zerodha"].word == "reconnect"
    assert _trades_calls(kite) == []
    with make_session(engine) as sess:
        assert TRADING_DAY in fetch_gaps.missed(sess, _trader(sess, "other"), "zerodha")


def test_a_missed_day_fetched_later_is_no_longer_named(engine):
    rikk, _, _ = _two_connected(engine)
    _end_key(engine, "other", "zerodha")
    _run(rikk.app, engine)
    with make_session(engine) as sess:
        trader = _trader(sess, "other")
        bc.note_fetch_day(sess, trader, "zerodha", TRADING_DAY)
        sess.commit()
        assert TRADING_DAY not in fetch_gaps.missed(sess, trader, "zerodha")


def test_a_new_key_clears_the_mark(engine):
    rikk, _, _ = _two_connected(engine)
    _end_key(engine, worlds.LOGIN_ID, "dhan")
    _run(rikk.app, engine)
    _keep_dhan(engine, worlds.LOGIN_ID, made_up_token())
    with make_session(engine) as sess:
        assert _row(sess, worlds.LOGIN_ID, "dhan").sync_state is None


# ---------- failures: recorded per connection with a short reason, never retried in a loop ----------


def test_a_failure_is_recorded_with_its_reason_and_not_retried(engine):
    rikk, dhan, kite = _two_connected(engine)
    rikk.app.state.dhan_transport = down = FakeDhan(status=500, error={"errorCode": "DH-905"})
    outcomes = {o.broker: o for o in _run(rikk.app, engine)}
    assert (outcomes["dhan"].word, outcomes["dhan"].reason) == ("failed", bs.NO_ANSWER)
    assert len(_trades_calls(down)) == 1, "one call, no retry loop"
    assert outcomes["zerodha"].word == "done", "one failure never stops the next connection"
    with make_session(engine) as sess:
        row = _row(sess, worlds.LOGIN_ID, "dhan")
        assert (row.sync_state, row.sync_reason) == (bs.FAILED, bs.NO_ANSWER)
        assert row.last_fetched_at is None and row.fetch_started_at is None
    assert bs.label(bs.FAILED, bs.NO_ANSWER, "Dhan") == SYNC_FAILED.format(
        reason="Dhan didn't answer"
    )


def test_a_kite_failure_is_recorded_too(engine):
    rikk, _, _ = _two_connected(engine)
    rikk.app.state.kite_transport = FakeKite(status=502, error={"status": "error"})
    outcomes = {o.broker: o for o in _run(rikk.app, engine)}
    assert (outcomes["zerodha"].word, outcomes["zerodha"].reason) == ("failed", bs.NO_ANSWER)


def test_a_fetch_that_works_after_a_failure_clears_it(engine):
    rikk, _, _ = _two_connected(engine)
    rikk.app.state.dhan_transport = FakeDhan(status=500, error={"errorCode": "DH-905"})
    _run(rikk.app, engine)
    rikk.app.state.dhan_transport = FakeDhan(CLEAN_AS_API)
    rikk.get("/", follow_redirects=False)  # a visit, as it always was
    with make_session(engine) as sess:
        row = _row(sess, worlds.LOGIN_ID, "dhan")
        assert row.sync_state is None and row.sync_reason is None
        assert row.last_fetched_at is not None


# ---------- one fetch at a time for a trader ----------


def test_a_fetch_already_running_for_him_is_not_joined(engine):
    rikk, dhan, kite = _two_connected(engine)
    with make_session(engine) as sess:
        for login_id, broker in ((worlds.LOGIN_ID, "dhan"), ("other", "zerodha")):
            assert bc.claim_fetch(sess, _trader(sess, login_id), broker, datetime.now(UTC))
    outcomes = {o.broker: o.word for o in _run(rikk.app, engine)}
    assert outcomes == {"dhan": "busy", "zerodha": "busy"}
    assert dhan.calls == [] and _trades_calls(kite) == []


def test_a_zerodha_visit_while_the_job_holds_the_run_does_not_call_kite(engine):
    rikk, _, kite = _two_connected(engine)
    other = worlds.log_in(rikk.app, "other")
    with make_session(engine) as sess:
        assert bc.claim_fetch(sess, _trader(sess, "other"), "zerodha", datetime.now(UTC))
    assert other.get("/", follow_redirects=False).status_code in (200, 303)
    assert _trades_calls(kite) == []


def test_the_job_runs_one_fetch_at_a_time(engine):
    rikk, _, _ = _two_connected(engine)
    _keep_dhan(engine, "other", made_up_token())  # "other" now has Dhan and Zerodha
    running: list[int] = []
    overlap: list[int] = []
    lock = threading.Lock()

    def watch(request, sess, trader):
        with lock:
            if trader.id in running:
                overlap.append(trader.id)
            running.append(trader.id)
        with lock:
            running.remove(trader.id)
        return bf.DONE, None

    outcomes = _run(rikk.app, engine, fetchers={"dhan": watch, "zerodha": watch})
    assert len(outcomes) == 3 and overlap == []


# ---------- the log: counts, words and ids, never a key, token or account ----------


def test_no_key_token_secret_or_account_number_reaches_the_log(engine, caplog):
    rikk = worlds.client_of(worlds.TWO_TRADERS, engine)
    other = worlds.log_in(rikk.app, "other")
    assert kite_connect(other).status_code == 303
    token = made_up_token()
    _keep_dhan(engine, worlds.LOGIN_ID, token)
    rikk.app.state.dhan_transport = FakeDhan(status=500, error={"errorCode": "DH-905"})
    rikk.app.state.kite_transport = FakeKite(SAME_DAY_AS_KITE)
    caplog.set_level(logging.DEBUG)
    _run(rikk.app, engine)
    _end_key(engine, "other", "zerodha")
    _run(rikk.app, engine)
    assert caplog.records, "the job says what it did"
    logged = caplog.text
    for secret in (token, DHAN_ACCOUNT, API_KEY, API_SECRET, ACCESS_TOKEN, CLIENT_ID):
        assert secret not in logged
    assert "broker-sync" in logged


# ---------- the command the timer runs ----------


def test_the_command_on_a_holiday_says_so_and_exits_cleanly(capsys):
    cli.main(["--db", os.environ["SCOPE_DB"], "broker-sync", "--today", HOLIDAY.isoformat()])
    assert "not a trading day" in capsys.readouterr().out


def test_the_command_on_a_weekday_with_no_calendar_data_runs_and_exits_cleanly(capsys, tmp_path):
    # A new, empty database and one named login with no connection: the run reaches no broker.
    db = f"sqlite:///{tmp_path}/scope.db"
    cli.main(["--db", db, "init-db"])
    cli.main(
        [
            "--db",
            db,
            "broker-sync",
            "--today",
            NO_DATA.isoformat(),
            "--login-id",
            "nobody-connected",
        ]
    )
    out = capsys.readouterr().out
    assert "calendar has no data for 2027-03-01; syncing anyway" in out
    assert "broker-sync: 2027-03-01: 0 connections" in out
