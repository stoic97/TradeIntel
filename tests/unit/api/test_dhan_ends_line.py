"""TICKET-1467: Dhan's token lasts 24 hours. Scope says when it ends, and reconnecting is one tap.

Gate 1: while his Dhan token has under 6 hours left, Home and Your accounts show one line, "Your
Dhan connection ends at {time}. Reconnect in one tap ›". It opens Connect Dhan with his Client ID
already filled in, so only a new token is needed (or, connected by his own API key, Dhan's
sign-in again). Not connected, or more than 6 hours left: no line.
Gate 2: after the token ends, every page that shows his record says once, in the page's one line
spot, that his trades stopped coming in, with the same one-tap reconnect. Never a stack.
Gate 3: the time is read from what Dhan gave at connect (the token's own ``exp``, or Dhan's
``expiryTime``), never guessed, and shown in IST.
Gate 4: the opt-in "Your day is in" email, where he switched it on, carries the same reconnect
line when the token has ended. No other email, no notification.

The words are typed from the ticket and the D9 request on it, not read back from the code. Every
token is made up; fake transports stand in for Dhan, so no broker is called.
"""

from __future__ import annotations

import html as html_lib
import re
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import select, update

from services.production.accounts import broker_connection as bc
from services.production.accounts import consent as cs
from services.production.db import models as m
from services.production.db.session import make_session
from services.production.notify import day_in
from tests.helpers import worlds
from tests.helpers.day_in import give_recovery_email, mail_on
from tests.helpers.dhan_fake import (
    CLEAN_AS_API,
    TOKEN_ID,
    FakeDhan,
    FakeDhanAuth,
    made_up_token,
)
from tests.helpers.form_token import token_for
from tests.helpers.upload import _two_days, upload

IST = ZoneInfo("Asia/Kolkata")
RIKK = worlds.LOGIN_ID
DHAN_ID = "1000000001"

# --- the words, from the ticket's gate and the D9 request on it -----------------------------
TAP = "Reconnect in one tap ›"
SOON = "Your Dhan connection ends at {time}. " + TAP
ENDED = "Your Dhan connection ended at {time}, so your new trades stopped coming in. " + TAP
ENDED_NO_TIME = "Your Dhan connection has ended, so your new trades stopped coming in. " + TAP


@pytest.fixture(autouse=True)
def send_inline(monkeypatch):
    monkeypatch.setattr(day_in, "DISPATCH", lambda work: work())


@pytest.fixture()
def switched_on(monkeypatch):
    """Version 3.2, which keeps Dhan's app key and secret, made the text in force (as in 1465)."""
    monkeypatch.setattr(cs, "BROKER_PULL", cs.BROKER_PULL_V3_2)


def _text(page: str) -> str:
    return re.sub(r"\s+", " ", html_lib.unescape(re.sub(r"<[^>]+>", " ", page))).strip()


def _lines(page: str) -> list[str]:
    return re.findall(r'<div class="demo-line dhan-ends[^"]*".*?</div>', page, flags=re.S)


def _at(when: datetime, now: datetime | None = None) -> str:
    """Typed from the rule on the ticket: the IST clock time, with the day when it isn't today."""
    local = when.astimezone(IST)
    today = (now or datetime.now(UTC)).astimezone(IST).date()
    clock = f"{local.hour % 12 or 12}:{local.minute:02d} {'am' if local.hour < 12 else 'pm'}"
    return clock if local.date() == today else f"{clock} on {local:%d} {local:%b} {local:%Y}"


def _connect(client, exp: datetime) -> None:
    client.app.state.dhan_transport = FakeDhan(CLEAN_AS_API)
    answer = client.post(
        "/connect/dhan",
        data={
            "csrf_token": token_for(client),
            "client_id": DHAN_ID,
            "token": made_up_token(DHAN_ID, exp=exp),
        },
        follow_redirects=False,
    )
    assert answer.status_code == 303, answer.text[:300]
    assert client.get(answer.headers["location"]).status_code == 200  # the first fetch


def _row(engine) -> m.BrokerConnection | None:
    with make_session(engine) as sess:
        return sess.scalars(
            select(m.BrokerConnection).where(m.BrokerConnection.broker == "dhan")
        ).first()


def _set(engine, **values) -> None:
    with make_session(engine) as sess:
        sess.execute(
            update(m.BrokerConnection).where(m.BrokerConnection.broker == "dhan").values(**values)
        )
        sess.commit()


def _exp(hours: float) -> datetime:
    return (datetime.now(UTC) + timedelta(hours=hours)).replace(microsecond=0)


# ---------- gate 1: under 6 hours left, one line on Home and Your accounts ----------


def test_under_six_hours_left_home_says_when_it_ends(client, engine):
    exp = _exp(3)
    _connect(client, exp)
    home = client.get("/").text
    (line,) = _lines(home)
    assert _text(line) == SOON.format(time=_at(exp))


def test_under_six_hours_left_your_accounts_says_when_it_ends(client, engine):
    exp = _exp(5.5)
    _connect(client, exp)
    (line,) = _lines(client.get("/account").text)
    assert _text(line) == SOON.format(time=_at(exp))


def test_the_line_opens_connect_dhan_again(client, engine):
    _connect(client, _exp(2))
    (line,) = _lines(client.get("/").text)
    assert 'href="/connect/dhan?again=1"' in line
    assert TAP in _text(line)


def test_more_than_six_hours_left_shows_no_line(client, engine):
    _connect(client, _exp(6.5))
    assert _lines(client.get("/").text) == []
    assert _lines(client.get("/account").text) == []


def test_a_trader_not_connected_never_sees_it(client, engine):
    upload(client, content=_two_days())
    assert _lines(client.get("/").text) == []
    assert _lines(client.get("/account").text) == []


def test_before_the_end_the_line_is_on_home_and_your_accounts_only(client, engine):
    _connect(client, _exp(2))
    assert _lines(client.get("/journals/catch-up").text) == []


def test_connect_again_fills_in_his_client_id_while_the_key_still_works(client, engine):
    _connect(client, _exp(2))
    page = client.get("/connect/dhan?again=1").text
    assert "Connected to Dhan" not in page, "the reconnect form, not the connected card"
    assert re.search(rf'<input[^>]*value="{DHAN_ID}"[^>]*readonly', page), "Client ID filled in"
    assert 'name="token"' in page
    assert re.search(r'<input type="hidden" name="again" value="1">', page)


def test_reconnecting_before_the_end_takes_one_new_token(client, engine):
    _connect(client, _exp(2))
    later = _exp(23)
    client.app.state.dhan_transport = FakeDhan(CLEAN_AS_API)
    answer = client.post(
        "/connect/dhan",
        data={
            "csrf_token": token_for(client),
            "again": "1",
            "client_id": DHAN_ID,
            "token": made_up_token(DHAN_ID, exp=later),
        },
        follow_redirects=False,
    )
    assert answer.status_code == 303, answer.text[:400]
    row = _row(engine)
    assert row is not None and row.key_expires_at == later
    assert _lines(client.get("/").text) == [], "a new 23-hour key: no line"


def _connected_by_api_key(client, engine) -> None:
    client.app.state.dhan_auth_transport = FakeDhanAuth()
    client.app.state.dhan_transport = FakeDhan(CLEAN_AS_API)
    started = client.post(
        "/connect/dhan/api-key",
        data={
            "csrf_token": token_for(client),
            "client_id": DHAN_ID,
            "api_key": "made-up-app-key",
            "api_secret": "made-up-app-secret",
        },
        follow_redirects=False,
    )
    assert started.status_code == 303, started.text[:300]
    back = client.get(f"/connect/dhan/callback?tokenId={TOKEN_ID}", follow_redirects=False)
    assert back.status_code == 303, back.text[:300]


def test_connected_by_api_key_the_line_is_dhans_sign_in_again(client, engine, switched_on):
    _connected_by_api_key(client, engine)
    exp = _exp(1)
    _set(engine, key_expires_at=exp)
    (line,) = _lines(client.get("/").text)
    assert _text(line) == SOON.format(time=_at(exp))
    assert 'action="/connect/dhan/sign-in"' in line and 'name="csrf_token"' in line
    assert "/connect/dhan?again=1" not in line


# ---------- gate 2: after the end, once, on every page with his record ----------


@pytest.mark.parametrize("path", ["/", "/account", "/journals/catch-up"])
def test_after_the_end_every_page_says_once_his_trades_stopped(client, engine, path):
    _connect(client, _exp(3))
    ended = (datetime.now(UTC) - timedelta(minutes=30)).replace(microsecond=0)
    _set(engine, key_expires_at=ended)
    client.get("/")  # opening Scope finds the ended key and deletes Scope's copy of it
    page = client.get(path).text
    (line,) = _lines(page)
    assert _text(line) == ENDED.format(time=_at(ended))
    assert 'href="/connect/dhan?again=1"' in line
    assert page.count('class="demo-line dhan-ends') == 1, "one line, never a stack"


def test_after_the_end_by_api_key_the_line_is_one_sign_in(client, engine, switched_on):
    _connected_by_api_key(client, engine)
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader).where(m.Trader.login_id == RIKK)).one()
        bc.lapse(sess, trader, "dhan")  # with his app kept, the day's key row goes
        sess.commit()
    (line,) = _lines(client.get("/journals/catch-up").text)
    assert _text(line) == ENDED_NO_TIME
    assert 'action="/connect/dhan/sign-in"' in line


def test_disconnected_there_is_no_line(client, engine):
    _connect(client, _exp(2))
    client.post("/connect/dhan/disconnect", data={"csrf_token": token_for(client)})
    assert _lines(client.get("/account").text) == []


# ---------- gate 3: Dhan's own end, stored at connect, shown in IST ----------


def test_the_time_is_the_tokens_own_end_in_ist(client, engine):
    exp = datetime.now(UTC).replace(microsecond=0) + timedelta(hours=4, minutes=7)
    _connect(client, exp)
    row = _row(engine)
    assert row is not None and row.key_expires_at == exp, "stored at connect, from the token"
    (line,) = _lines(client.get("/").text)
    local = exp.astimezone(IST)
    clock = f"{local.hour % 12 or 12}:{local.minute:02d}"
    assert clock in _text(line), "the IST clock, not UTC"


# ---------- gate 4: the opt-in email carries the line, only once the token has ended ----------


def _email_on(client, engine):
    resend = mail_on(client)
    give_recovery_email(engine)
    on = client.post(
        "/account/day-in-email",
        data={"on": "on", "csrf_token": token_for(client)},
        follow_redirects=False,
    )
    assert on.status_code == 303
    return resend


def test_the_day_in_email_carries_the_reconnect_once_dhan_ended(client, engine):
    _connect(client, _exp(3))
    ended = (datetime.now(UTC) - timedelta(hours=2)).replace(microsecond=0)
    _set(engine, key_expires_at=ended)
    resend = _email_on(client, engine)
    upload(client, content=_two_days())
    (email,) = resend.sent
    assert ENDED.format(time=_at(ended)) in email["text"]
    assert "/connect/dhan?again=1" in email["text"]


def test_the_day_in_email_says_nothing_of_dhan_while_it_works(client, engine):
    _connect(client, _exp(3))
    resend = _email_on(client, engine)
    upload(client, content=_two_days())
    (email,) = resend.sent
    assert "Dhan" not in email["text"] and "/connect/dhan" not in email["text"]


def test_with_the_email_off_nothing_is_sent_when_dhan_ends(client, engine):
    _connect(client, _exp(3))
    _set(engine, key_expires_at=datetime.now(UTC) - timedelta(hours=2))
    resend = mail_on(client)
    give_recovery_email(engine)
    upload(client, content=_two_days())
    client.get("/")
    assert resend.sent == []
