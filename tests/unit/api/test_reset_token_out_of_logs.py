"""A reset link's token never reaches an access log, Caddy's or uvicorn's.

* The mailed link carries the token after ``#``, which a browser never sends. The page reads it
  with a small script and posts it; without the script he pastes the code from the email.
* uvicorn's access line for the reset paths is written without its query string, by the app's
  own log setup, so a link with ``?token=`` from anywhere doesn't put the token in the journal.
* After a whole reset, through a real uvicorn server, no log line holds the token.

Resend is faked through the helpers of the reset tests, so nothing here reaches Resend.
"""

from __future__ import annotations

import html
import logging
import socket
import threading
import time
import urllib.parse

import httpx
import pytest
import uvicorn

from services.production.accounts import recovery
from services.production.api import request_log
from tests.helpers import worlds
from tests.helpers.password_reset import (
    NEW_PASSWORD,
    PUBLIC,
    forgot,
    mail_on,
    open_reset_link,
    post,
    visitor_on,
    with_recovery_email,
)

LINK_GONE = "That link has expired or was already used."
OPEN_PATH = "/password/reset/open"


def _mailed_reset_text(trader) -> str:
    forgot(visitor_on(trader), worlds.LOGIN_ID)
    return trader.app.state.mail_transport.sent[-1]["text"]


def _token_in(text: str) -> str:
    link = next(word for word in text.split() if recovery.RESET_PATH in word)
    return urllib.parse.urlsplit(link).fragment.removeprefix("t=")


# ---------- the link: the token after #, never in the query string


def test_the_mailed_link_carries_the_token_after_the_hash(engine):
    text = _mailed_reset_text(with_recovery_email(engine))
    assert f"{PUBLIC}{recovery.RESET_PATH}#t=" in text
    assert "?token=" not in text
    assert len(_token_in(text)) >= 40


def test_the_email_also_gives_the_code_to_paste(engine):
    text = _mailed_reset_text(with_recovery_email(engine))
    token = _token_in(text)
    assert f"If the page asks for a reset code, it is:\n{token}\n" in text


def test_the_link_page_has_the_script_and_a_form_to_paste_the_code(engine):
    visitor = mail_on(worlds.signed_out())
    page = visitor.get(recovery.RESET_PATH)
    assert page.status_code == 200
    assert f'<form method="post" action="{OPEN_PATH}" data-reset-link>' in page.text
    assert 'name="token"' in page.text and "Reset code" in page.text
    assert "js/reset-link.js" in page.text
    assert 'name="password"' not in page.text
    assert LINK_GONE not in page.text


def test_posting_the_code_opens_the_new_password_form(engine):
    trader = with_recovery_email(engine)
    token = _token_in(_mailed_reset_text(trader))
    visitor = visitor_on(trader)
    opened = post(visitor, OPEN_PATH, token=token)
    assert opened.status_code == 200
    assert 'name="password"' in opened.text
    assert f'name="token" value="{token}"' in opened.text
    assert post(visitor, recovery.RESET_PATH, token=token, password=NEW_PASSWORD).status_code == 303


def test_a_made_up_code_gets_the_link_gone_line(engine):
    visitor = mail_on(worlds.signed_out())
    refused = post(visitor, OPEN_PATH, token="made-up")
    assert refused.status_code == 400
    assert LINK_GONE in html.unescape(refused.text)
    assert 'name="password"' not in refused.text


def test_opening_the_code_needs_the_form_token(engine):
    trader = with_recovery_email(engine)
    token = _token_in(_mailed_reset_text(trader))
    visitor = visitor_on(trader)
    answer = visitor.post(OPEN_PATH, data={"token": token}, follow_redirects=False)
    assert answer.status_code == 403


def test_a_token_in_the_query_string_is_never_put_on_the_page(engine):
    trader = with_recovery_email(engine)
    token = _token_in(_mailed_reset_text(trader))
    page = visitor_on(trader).get(f"{recovery.RESET_PATH}?token={token}")
    assert page.status_code == 200
    assert token not in page.text
    assert 'name="password"' not in page.text


def test_the_test_helper_opens_the_link_the_way_the_script_does(engine):
    trader = with_recovery_email(engine)
    forgot(visitor_on(trader), worlds.LOGIN_ID)
    link = trader.app.state.mail_transport.link(recovery.RESET_PATH)
    assert "#t=" in link
    opened = open_reset_link(visitor_on(trader), link)
    assert opened.status_code == 200 and 'name="password"' in opened.text


def test_the_script_reads_the_hash_drops_it_and_posts(engine):
    from services.production.api.static_assets import STATIC

    script = (STATIC / "js" / "reset-link.js").read_text()
    assert "location.hash" in script and '"#t="' in script
    assert "history.replaceState" in script
    assert ".submit()" in script


# ---------- uvicorn's access line, through the app's own log setup


def _access_lines(paths: list[str]) -> list[str]:
    """What uvicorn's access logger writes for these request paths, once the app has set its
    logging up, in uvicorn's own format and through uvicorn's own default config."""
    logging.config.dictConfig(uvicorn.config.LOGGING_CONFIG)
    worlds.signed_out()  # create_app runs the app's own log setup
    lines: list[str] = []

    class Keep(logging.Handler):
        def emit(self, record):
            lines.append(record.getMessage())

    access = logging.getLogger("uvicorn.access")
    keep = Keep()
    access.addHandler(keep)
    try:
        for path in paths:
            access.info('%s - "%s %s HTTP/%s" %d', "127.0.0.1:5000", "GET", path, "1.1", 200)
    finally:
        access.removeHandler(keep)
    return lines


@pytest.mark.parametrize(
    "path",
    [recovery.RESET_PATH, OPEN_PATH, recovery.CONFIRM_PATH],
)
def test_uvicorn_writes_the_reset_paths_without_their_query_string(path):
    (line,) = _access_lines([f"{path}?token=a-secret-token-value"])
    assert "a-secret-token-value" not in line
    assert f'"GET {path} HTTP/1.1" 200' in line


def test_uvicorn_keeps_the_query_string_of_other_paths():
    (line,) = _access_lines(["/journals?day=2026-12-01"])
    assert '"GET /journals?day=2026-12-01 HTTP/1.1" 200' in line


def test_the_app_log_setup_adds_its_filter_once():
    for _ in range(3):
        worlds.signed_out()
    kept = [
        each
        for each in logging.getLogger("uvicorn.access").filters
        if isinstance(each, request_log.DropSecretQueries)
    ]
    assert len(kept) == 1


# ---------- negative: a whole reset through a real uvicorn, and no line holds the token


class _Everything(logging.Handler):
    """Every line the server side writes. httpx's own lines are the test's browser, not the
    server, so they are left out."""

    def __init__(self) -> None:
        super().__init__(level=logging.DEBUG)
        self.lines: list[str] = []

    def emit(self, record):
        if not record.name.startswith(("httpx", "httpcore")):
            self.lines.append(self.format(record))


def _served(app):
    """The app behind a real uvicorn on a free local port, with uvicorn's own log config."""
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    config = uvicorn.Config(app, log_config=uvicorn.config.LOGGING_CONFIG, lifespan="off")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not server.started and time.monotonic() < deadline:
        time.sleep(0.02)
    assert server.started
    return server, thread, f"http://127.0.0.1:{sock.getsockname()[1]}"


def test_after_a_whole_reset_no_log_line_holds_the_token(engine):
    from services.production.accounts import auth

    trader = with_recovery_email(engine)
    app = trader.app
    everything = _Everything()
    root = logging.getLogger()
    watched = [root, logging.getLogger("uvicorn.access"), logging.getLogger("uvicorn.error")]
    server, thread, base = _served(app)
    for each in watched:
        each.addHandler(everything)
    old_level = root.level
    root.setLevel(logging.DEBUG)
    try:
        with httpx.Client(base_url=base, follow_redirects=False) as browser:
            browser.get("/password/forgot")
            mailed = len(app.state.mail_transport.sent)
            anonymous = auth.csrf_token(None, app.state.settings.secret_key)
            asked = browser.post(
                "/password/forgot", data={"who": worlds.LOGIN_ID, "csrf_token": anonymous}
            )
            assert asked.status_code == 200, asked.text
            # The email goes out after the answer, as a background task.
            deadline = time.monotonic() + 10
            while len(app.state.mail_transport.sent) == mailed and time.monotonic() < deadline:
                time.sleep(0.02)
            token = _token_in(app.state.mail_transport.sent[-1]["text"])
            browser.get(recovery.RESET_PATH)
            # The link pasted by hand into the address bar the old way: dropped from the line.
            browser.get(f"{recovery.RESET_PATH}?token={token}")
            opened = browser.post(OPEN_PATH, data={"token": token, "csrf_token": anonymous})
            assert opened.status_code == 200, opened.text
            done = browser.post(
                recovery.RESET_PATH,
                data={"token": token, "password": NEW_PASSWORD, "csrf_token": anonymous},
            )
            assert done.status_code == 303, done.text
    finally:
        server.should_exit = True
        thread.join(timeout=10)
        root.setLevel(old_level)
        for each in watched:
            each.removeHandler(everything)
    access = [line for line in everything.lines if '"POST ' in line or '"GET ' in line]
    assert any(OPEN_PATH in line for line in access), everything.lines
    assert any(f'"GET {recovery.RESET_PATH} HTTP/1.1" 200' in line for line in access)
    assert not [line for line in everything.lines if token in line]
