"""Test requests cost less, and test the same thing [TICKET-1124].

The form token computed, not scraped, compared with the token each form renders; and the
log_in helper posting and stopping, its requests counted on the wire. Every client here comes
from the shared helpers. The checks that need a bare app or the sign-up helpers themselves (one
event loop per worker, sign_up and consent_signed_in posting and stopping, the token through
middleware) are in tests/unit/test_test_setup.py.
"""

from __future__ import annotations

import importlib.util
import re

from fastapi.testclient import TestClient

from tests.helpers import worlds
from tests.helpers.upload import upload_client, upload_engine

RENDERED = re.compile(r'name="csrf_token"\s+value="([^"]+)"')


# ---------- gate 2: tokens computed ----------


def _token_for():
    spec = importlib.util.find_spec("tests.helpers.form_token")
    assert spec is not None, "no tests/helpers/form_token.py"
    from tests.helpers.form_token import token_for

    return token_for


def test_the_computed_token_is_the_one_each_form_renders():
    token_for = _token_for()
    client = worlds.signed_out()
    for path in ("/signup", "/login"):  # signed out: the anonymous token
        assert RENDERED.search(client.get(path).text).group(1) == token_for(client), path
    client = upload_client(upload_engine())
    for path in ("/login", "/upload", "/budget", "/account", "/account/delete"):
        assert RENDERED.search(client.get(path).text).group(1) == token_for(client), path


def test_a_computed_token_is_accepted_and_a_wrong_one_is_not():
    token_for = _token_for()
    client = upload_client(upload_engine())
    refused = client.post(
        "/logout", data={"csrf_token": token_for(client) + "x"}, follow_redirects=False
    )
    assert refused.status_code == 403
    signed_out = client.post(
        "/logout", data={"csrf_token": token_for(client)}, follow_redirects=False
    )
    assert signed_out.status_code == 303


# ---------- gate 3: helpers post and stop ----------


def test_the_log_in_helper_posts_the_login_form_and_fetches_no_page(monkeypatch):
    app = upload_client(upload_engine()).app
    sent: list[tuple[str, str]] = []
    real_init = TestClient.__init__

    def counted(self, *args, **kwargs):
        real_init(self, *args, **kwargs)
        self.event_hooks["request"].append(lambda r: sent.append((r.method, r.url.path)))

    monkeypatch.setattr(TestClient, "__init__", counted)
    client = worlds.log_in(app, worlds.LOGIN_ID)
    assert sent == [("POST", "/login")]
    assert client.get("/upload", follow_redirects=False).status_code == 200, "not signed in"
