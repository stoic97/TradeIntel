"""The "Your day is in" email's tests (TICKET-1406): a fake Resend, mail turned on, and the made-up
addresses a trader can have. Nothing here reaches Resend, and every address is invented.
"""

from __future__ import annotations

import dataclasses
import json
import re
import threading
import urllib.parse
from datetime import UTC, datetime

from sqlalchemy import select

from services.production.db import models as m
from services.production.db.session import make_session

KEY = "re_test_key_never_shown"
PUBLIC = "https://scope.example.test"
RECOVERY = "recover.me@example.com"
GOOGLE = "made.up.trader@example.com"
GOOGLE_SUB = "made-up-google-sub"


class FakeResend:
    """Resend's send endpoint: keeps each email, answers as Resend does (or with ``status``)."""

    def __init__(self, status: int = 200, hold: threading.Event | None = None) -> None:
        self.sent: list[dict] = []
        self.status = status
        self.hold = hold  # when set, a send waits here: an upload must not wait with it
        self.done = threading.Event()

    def __call__(self, method, url, headers, body, timeout):
        assert method == "POST" and url == "https://api.resend.com/emails"
        if self.hold is not None:
            self.hold.wait(timeout=10)
        self.sent.append(json.loads(body))
        self.done.set()
        return self.status, b'{"id": "an-email-id"}'

    def link(self, path: str, n: int = -1) -> str:
        """The path and query of the link in email ``n`` that starts with ``path``."""
        found = re.search(r"https?://[^\s]+" + re.escape(path) + r"[^\s]*", self.sent[n]["text"])
        assert found, self.sent[n]["text"]
        where = urllib.parse.urlsplit(found.group(0))
        return f"{where.path}?{where.query}" if where.query else where.path


def mail_on(client, resend: FakeResend | None = None) -> FakeResend:
    """The server has Resend's key and its public address; Resend is the fake."""
    state = client.app.state
    state.settings = dataclasses.replace(state.settings, resend_api_key=KEY, public_url=PUBLIC)
    state.mail_transport = resend or FakeResend()
    return state.mail_transport


def trader_row(sess, login_id: str = "rikk") -> m.Trader:
    return sess.scalars(select(m.Trader).where(m.Trader.login_id == login_id)).one()


def give_recovery_email(engine, *, confirmed: bool = True, login_id: str = "rikk") -> None:
    with make_session(engine) as sess:
        trader = trader_row(sess, login_id)
        now = datetime.now(UTC)
        sess.add(
            m.RecoveryEmail(
                trader_id=trader.id,
                email=RECOVERY,
                created_at=now,
                confirmed_at=now if confirmed else None,
            )
        )
        sess.commit()


def give_google(engine, login_id: str = "rikk") -> None:
    with make_session(engine) as sess:
        trader = trader_row(sess, login_id)
        sess.add(
            m.GoogleSignIn(
                trader_id=trader.id,
                google_sub=GOOGLE_SUB,
                email=GOOGLE,
                created_at=datetime.now(UTC),
            )
        )
        sess.commit()


def switch_of(engine, login_id: str = "rikk") -> tuple[bool, str | None, datetime | None]:
    with make_session(engine) as sess:
        trader = trader_row(sess, login_id)
        return trader.day_in_email_on, trader.day_in_email_wording, trader.day_in_email_on_at


def sent_days(engine) -> list[str]:
    with make_session(engine) as sess:
        return sorted(sess.scalars(select(m.DayInEmailSent.trading_day)))
