"""Test requests cost less, and test the same thing [TICKET-1124].

The form token computed, not scraped, compared with the token each form renders. Every client
here comes from the shared helpers. The token through middleware wrapped round the app, which
needs a bare app, is checked in tests/unit/test_test_setup.py.
"""

from __future__ import annotations

import importlib.util
import re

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
