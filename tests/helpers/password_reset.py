"""Helpers for the password reset tests: a fake Resend, mail switched on, and a trader with a
confirmed recovery email. Resend is faked: the app's ``mail_transport`` keeps every email it is
asked to send, and a test reads the link out of it. Nothing here reaches Resend."""

from __future__ import annotations

import dataclasses
import json
import re
import urllib.parse

from tests.helpers import worlds
from tests.helpers.form_token import token_for

KEY = "re_test_key_never_shown"
PUBLIC = "https://scope.example.test"
EMAIL = "recover.me@example.com"
SAME_ANSWER = "If that account has a recovery email, we've sent a link to it."
NEW_PASSWORD = "a-brand-new-password"


class FakeResend:
    """Resend's send endpoint: keeps each email, answers as Resend does."""

    def __init__(self) -> None:
        self.sent: list[dict] = []
        self.headers: list[dict] = []
        self.status = 200

    def __call__(self, method, url, headers, body, timeout):
        assert method == "POST" and url == "https://api.resend.com/emails"
        self.headers.append(headers)
        self.sent.append(json.loads(body))
        return self.status, b'{"id": "an-email-id"}'

    def link(self, path: str) -> str:
        text = self.sent[-1]["text"]
        found = re.search(r"https?://[^\s]+" + re.escape(path) + r"[^\s]*", text)
        assert found, text
        where = urllib.parse.urlsplit(found.group(0))
        if where.fragment:
            return f"{where.path}#{where.fragment}"
        return f"{where.path}?{where.query}" if where.query else where.path


def mail_on(client, resend: FakeResend | None = None):
    state = client.app.state
    state.settings = dataclasses.replace(state.settings, resend_api_key=KEY, public_url=PUBLIC)
    state.mail_transport = resend or FakeResend()
    return client


def post(client, path: str, **data):
    return client.post(path, data={**data, "csrf_token": token_for(client)}, follow_redirects=False)


def with_recovery_email(engine, email: str = EMAIL):
    """The seeded trader (login id rikk, with a password), his recovery email added and opened."""
    trader = mail_on(worlds.client_of(worlds.TRADER, engine))
    added = post(trader, "/account/recovery-email", email=email)
    assert added.status_code == 200, added.text
    opened = trader.get(trader.app.state.mail_transport.link("/account/recovery-email/confirm"))
    assert opened.status_code in (200, 303)
    return trader


def forgot(visitor, typed: str):
    return post(visitor, "/password/forgot", who=typed)


def reset_token_of(link: str) -> str:
    """The token of a mailed reset link: what follows ``#t=``."""
    return urllib.parse.urlsplit(link).fragment.removeprefix("t=")


def open_reset_link(client, link: str):
    """Open a mailed reset link the way its page's script does: the browser sends no fragment,
    so the script posts the token from after ``#t=`` to the open path."""
    return post(client, "/password/reset/open", token=reset_token_of(link))


def visitor_on(trader):
    """A signed-out visitor on the same app as ``trader``, so both see one fake Resend."""
    visitor = worlds.quiet(trader)
    visitor.cookies.clear()
    return visitor
