"""TICKET-1277, Vishal's change request: an Upstox fetch goes through the upload's intake, which
refuses Upstox's unverified file map, so in production nothing fetched could be read while the page
said he was connected. The founder's ruling of 19 Dec: Upstox connect is not offered while Upstox's
map is unverified, the page says so, and it opens by itself once the map is verified. Both states
are held here, from the same registry flag (``outcomes.readable_brokers``).

The footer is the ruling's too: Upstox's Get Trades gives the day's trades only, so the footer says
that instead of "picks up where it left off". Words are typed here, not read from the module.
Every key and user id is made up; a fake transport stands in for Upstox, and in the closed state
the transport fails the test if it is ever called.
"""

from __future__ import annotations

import re
from datetime import UTC, date, datetime, timedelta
from html import unescape

import pytest
from sqlalchemy import select

from services.production.accounts import broker_connection as bc
from services.production.api import brokers, upstox_fetch
from services.production.api import routes_connect_upstox as ru
from services.production.ctr.intake import outcomes
from services.production.db import models as m
from services.production.db.session import make_session
from tests.helpers import worlds
from tests.helpers.form_token import token_for
from tests.helpers.upstox_fake import API_KEY, API_SECRET, USER_ID, as_if_read

NOT_READABLE = (
    "Connecting Upstox isn't open yet: Scope can't read Upstox's trades today. It opens here once "
    "it can."
)
FOOTER = (
    "Upstox ends this access each night around 3:30am. Upstox gives Scope only the trades of the "
    "day you sign in. Sign in on each day you trade, or upload your Upstox trade report for the "
    "days you missed."
)
MISSED = "Scope has no fetch for {days}. Upload your Upstox trade report to fill {them}."


class _NeverCalled:
    def __call__(self, *args, **kwargs):
        raise AssertionError("Upstox was called while its connect is closed")

    def __getattr__(self, name):
        raise AssertionError("Upstox was called while its connect is closed")


def _text(html: str) -> str:
    html = re.sub(r"<(script|style)\b.*?</\1>", " ", html, flags=re.DOTALL)
    return re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", " ", html))).strip()


def _trader(sess) -> m.Trader:
    return sess.scalars(select(m.Trader).where(m.Trader.login_id == worlds.LOGIN_ID)).one()


def _rows(engine) -> tuple[int, int]:
    with make_session(engine) as sess:
        t = _trader(sess)
        apps = sess.scalars(select(m.BrokerApp).where(m.BrokerApp.trader_id == t.id)).all()
        keys = sess.scalars(
            select(m.BrokerConnection).where(m.BrokerConnection.trader_id == t.id)
        ).all()
        return len(apps), len(keys)


def test_the_words_are_the_ruled_ones():
    assert ru.NOT_READABLE == NOT_READABLE
    assert ru.FOOTER == FOOTER and "picks up where it left off" not in ru.FOOTER
    assert ru.MISSED == MISSED


def test_the_state_is_the_registry_flag():
    verified = "Upstox" in outcomes.readable_brokers()
    assert brokers.BY_KEY["upstox"].reader is verified
    assert upstox_fetch.open_to_traders() is verified


# ---------- closed: Upstox's file map is unverified ----------


@pytest.fixture()
def closed(monkeypatch):
    monkeypatch.setattr(brokers, "READABLE", brokers.READABLE - {"Upstox"})


def test_closed_the_page_says_it_isnt_open_and_offers_the_upload(client, closed):
    client.app.state.upstox_transport = _NeverCalled()
    page = client.get("/connect/upstox")
    assert page.status_code == 200
    text = _text(page.text)
    assert NOT_READABLE in text
    assert 'href="/upload?broker=upstox"' in page.text and "Upload a file instead" in text
    assert 'name="api_secret"' not in page.text and "Continue to Upstox" not in text
    assert "Connected to Upstox" not in text and FOOTER not in text


def test_closed_nothing_is_kept_and_upstox_is_not_called(client, engine, closed):
    client.app.state.upstox_transport = _NeverCalled()
    answer = client.post(
        "/connect/upstox",
        data={
            "csrf_token": token_for(client),
            "user_id": USER_ID,
            "api_key": API_KEY,
            "api_secret": API_SECRET,
            "agree": "yes",
        },
        follow_redirects=False,
    )
    assert answer.status_code == 403 and NOT_READABLE in _text(answer.text)
    back = client.get(
        "/connect/upstox/callback",
        params={"code": "madeupcode01", "state": "x" * 32},
        follow_redirects=False,
    )
    assert back.status_code == 403
    signing = client.post(
        "/connect/upstox/sign-in", data={"csrf_token": token_for(client)}, follow_redirects=False
    )
    assert signing.status_code == 403
    assert _rows(engine) == (0, 0)


def test_closed_the_callback_with_nothing_from_upstox_opens_the_tab(client, engine, closed):
    """A walked or bookmarked callback is not a sign-in coming back: it opens the tab, which says
    connecting isn't open yet, rather than refusing. Nothing is asked of Upstox or kept."""
    client.app.state.upstox_transport = _NeverCalled()
    back = client.get("/connect/upstox/callback", follow_redirects=False)
    assert back.status_code == 303 and back.headers["location"] == "/connect/upstox"
    assert NOT_READABLE in _text(client.get("/connect/upstox/callback").text)
    assert _rows(engine) == (0, 0)


def test_closed_a_kept_token_is_never_shown_as_connected_or_fetched(client, engine, closed):
    """A token kept before the map was unverified (none can be in production) is not used."""
    with make_session(engine) as sess:
        t = _trader(sess)
        bc.grant(sess, t)
        file_key = client.app.state.settings.file_key
        bc.store_app(sess, t, "upstox", USER_ID, API_KEY, API_SECRET, file_key)
        bc.store_key(
            sess,
            t,
            "upstox",
            "madeupupstoxtoken0123456789",
            file_key,
            expires_at=datetime.now(UTC) + timedelta(hours=5),
            account=USER_ID,
        )
        sess.commit()
    client.app.state.upstox_transport = _NeverCalled()
    home = client.get("/", follow_redirects=False)
    assert home.headers.get("location") != upstox_fetch.RECONNECT
    text = _text(client.get("/connect/upstox").text)
    assert "Connected to Upstox" not in text and NOT_READABLE in text
    fetch = client.post(
        "/connect/upstox/fetch", data={"csrf_token": token_for(client)}, follow_redirects=False
    )
    assert fetch.headers["location"] == "/connect/upstox"


def test_closed_the_upload_tab_has_no_connect_upstox_tab(client, closed):
    page = client.get("/upload?broker=upstox")
    assert 'href="/connect/upstox"' not in page.text


# ---------- open: once Upstox's map is verified ----------


def test_open_the_tab_is_offered_with_the_new_footer(client, monkeypatch):
    as_if_read(monkeypatch)
    page = client.get("/connect/upstox")
    text = _text(page.text)
    assert NOT_READABLE not in text
    assert 'name="api_secret"' in page.text and "Continue to Upstox" in text
    assert FOOTER in text
    upload = client.get("/upload?broker=upstox")
    assert 'href="/connect/upstox"' in upload.text


def test_open_trading_days_between_two_fetches_are_named(client, engine, monkeypatch):
    as_if_read(monkeypatch)
    with make_session(engine) as sess:
        t = _trader(sess)
        bc.grant(sess, t)
        bc.store_app(
            sess, t, "upstox", USER_ID, API_KEY, API_SECRET, client.app.state.settings.file_key
        )
        bc.note_fetch_day(sess, t, "upstox", date(2026, 12, 14))
        bc.note_fetch_day(sess, t, "upstox", date(2026, 12, 17))
        sess.commit()
    text = _text(client.get("/connect/upstox").text)
    assert (
        "Scope has no fetch for 15 Dec 2026 and 16 Dec 2026. Upload your Upstox trade report to "
        "fill those days." in text
    )
