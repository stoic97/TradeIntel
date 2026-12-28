"""TICKET-1411 gate 2: the Market data card on /admin says in words when the market sync has not
run in the last hour.

Train 3's timer sat disabled for 13 days and the card showed only "Last run: no run yet", which
reads the same on the first morning as on the thirteenth. The card now says so in one plain
sentence. The time is frozen (``admin_view``'s clock), so nothing here depends on when it runs;
every run row is made up. The two sentences are typed from the PR body's D9 list (pending, rikk
signs on 1411), not read from the code.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from services.production.api import admin_view
from services.production.db import models as m
from services.production.db.session import make_session
from tests.helpers.admin_page import (
    add_trader,
    admin_client,
    admin_page_app,
    admin_page_engine,
    signed_in,
)

NOT_IN_THE_HOUR = "The market sync has not run in the last hour."
NOT_YET = "The market sync has not run yet."

NOW = datetime(2099, 1, 5, 10, 0, tzinfo=UTC)


class _Frozen(datetime):
    @classmethod
    def now(cls, tz=None):
        return NOW if tz is not None else NOW.replace(tzinfo=None)


@pytest.fixture()
def app(monkeypatch, tmp_path):
    monkeypatch.setenv("SCOPE_MARKET_DIR", str(tmp_path / "market"))
    monkeypatch.setattr(admin_view, "datetime", _Frozen)
    return admin_page_app(monkeypatch)


@pytest.fixture()
def engine(app):
    return admin_page_engine(app)


def ran(engine, minutes_ago: int, result: str = "ok") -> None:
    at = NOW - timedelta(minutes=minutes_ago)
    with make_session(engine) as sess:
        sess.add(m.MarketSyncRun(started_at=at, finished_at=at, result=result, summary="{}"))
        sess.commit()


def card(app, engine) -> str:
    page = admin_client(app, engine).get("/admin")
    assert page.status_code == 200
    start = page.text.index('id="market"')
    return page.text[start : page.text.index("<h2", start)]


def test_a_last_run_over_an_hour_ago_is_said_in_words(app, engine):
    ran(engine, minutes_ago=61)
    got = card(app, engine)
    assert NOT_IN_THE_HOUR in got and NOT_YET not in got


def test_a_run_ten_minutes_ago_says_nothing_more(app, engine):
    ran(engine, minutes_ago=10)
    got = card(app, engine)
    assert NOT_IN_THE_HOUR not in got and NOT_YET not in got


def test_a_run_exactly_an_hour_ago_is_still_within_the_last_hour(app, engine):
    ran(engine, minutes_ago=60)
    assert NOT_IN_THE_HOUR not in card(app, engine)


def test_the_newest_run_decides_not_an_older_one(app, engine):
    ran(engine, minutes_ago=300)
    ran(engine, minutes_ago=5)
    assert NOT_IN_THE_HOUR not in card(app, engine)


def test_a_run_that_found_no_login_is_still_a_run_of_the_timer(app, engine):
    # the timer fired; the Fyers line says the login is missing, this sentence is about the timer
    ran(engine, minutes_ago=5, result="needs login")
    got = card(app, engine)
    assert NOT_IN_THE_HOUR not in got and NOT_YET not in got


def test_never_run_has_its_own_words(app, engine):
    got = card(app, engine)
    assert NOT_YET in got and NOT_IN_THE_HOUR not in got


def test_a_server_with_no_fyers_keys_and_no_run_still_says_it_never_ran(app, engine, monkeypatch):
    # train 3's production: the three Fyers settings missing and the timer never run
    for k in ("FYERS_APP_ID", "FYERS_SECRET_KEY", "FYERS_REDIRECT_URI"):
        monkeypatch.delenv(k, raising=False)
    got = card(app, engine)
    assert "not set up on this server" in got and NOT_YET in got


def test_the_words_are_on_the_admin_page_only(app, engine):
    ran(engine, minutes_ago=61)
    trader = signed_in(app, add_trader(engine, "someone"))
    for path in ("/", "/account", "/admin"):
        text = trader.get(path).text
        assert NOT_IN_THE_HOUR not in text and NOT_YET not in text, path
