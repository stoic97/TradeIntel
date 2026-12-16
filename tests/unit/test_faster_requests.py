"""Test requests cost less, and test the same thing [TICKET-1124].

Three shortcuts, each pinned against something outside itself:
- one event loop per test worker: observed from inside an app, not read off the fixture;
- the form token computed, not scraped: compared with the token each form renders;
- the sign-up helpers post and stop: the requests they send are counted on the wire.
"""

from __future__ import annotations

import asyncio
import importlib.util
import re
import threading

from fastapi.testclient import TestClient
from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.routing import Route

from services.production.api.app import create_app
from tests.helpers.consent import consent_app_env, consent_signed_in
from tests.helpers.upload import sign_up, upload_engine
from tests.helpers.worlds import log_in

RENDERED = re.compile(r'name="csrf_token"\s+value="([^"]+)"')


async def _where(_request):
    return JSONResponse({"loop": id(asyncio.get_running_loop()), "thread": threading.get_ident()})


def _probe() -> Starlette:
    return Starlette(routes=[Route("/where", _where)])


def _requests_sent(client: TestClient) -> list[tuple[str, str]]:
    sent: list[tuple[str, str]] = []
    client.event_hooks["request"].append(lambda r: sent.append((r.method, r.url.path)))
    return sent


# ---------- gate 1: one event loop per worker ----------


def test_every_client_without_a_with_block_runs_on_one_event_loop():
    first, second = TestClient(_probe()), TestClient(_probe())
    seen = {
        (r["loop"], r["thread"])
        for r in (c.get("/where").json() for c in (first, second, first, second))
    }
    assert len(seen) == 1, f"{len(seen)} event loops for four requests: one per request again"


def test_starlette_still_has_the_hook_the_shared_loop_relies_on():
    """If this fails after a Starlette upgrade, TestClient no longer reads a class-level portal:
    tests/conftest.py's one_event_loop sets a value nothing uses, and every request opens a
    thread and a loop of its own again. Find the new hook before upgrading."""
    assert "portal" in vars(TestClient), "TestClient has no class attribute `portal` any more"
    with TestClient(_probe())._portal_factory() as portal:
        assert portal is TestClient.portal, "TestClient._portal_factory ignores the shared portal"


# ---------- gate 2: tokens computed ----------


def _token_for():
    spec = importlib.util.find_spec("tests.helpers.form_token")
    assert spec is not None, "no tests/helpers/form_token.py"
    from tests.helpers.form_token import token_for

    return token_for


def test_the_computed_token_is_the_one_each_form_renders():
    token_for = _token_for()
    engine = upload_engine()
    client = TestClient(create_app())
    for path in ("/signup", "/login"):  # signed out: the anonymous token
        assert RENDERED.search(client.get(path).text).group(1) == token_for(client), path
    sign_up(client, engine, "U-1", "rikk")
    for path in ("/login", "/upload", "/budget", "/account", "/account/delete"):
        assert RENDERED.search(client.get(path).text).group(1) == token_for(client), path


def test_a_computed_token_is_accepted_and_a_wrong_one_is_not():
    token_for = _token_for()
    engine = upload_engine()
    client = sign_up(TestClient(create_app()), engine, "U-1", "rikk")
    refused = client.post(
        "/logout", data={"csrf_token": token_for(client) + "x"}, follow_redirects=False
    )
    assert refused.status_code == 403
    signed_out = client.post(
        "/logout", data={"csrf_token": token_for(client)}, follow_redirects=False
    )
    assert signed_out.status_code == 303


# ---------- gate 3: helpers post and stop ----------


def test_sign_up_posts_three_forms_and_fetches_no_page():
    engine = upload_engine()
    client = TestClient(create_app())
    sent = _requests_sent(client)
    sign_up(client, engine, "U-1", "rikk")
    assert sent == [("POST", "/signup"), ("POST", "/login"), ("POST", "/consent")]
    assert client.get("/upload", follow_redirects=False).status_code == 200, "not signed in"


def test_the_consent_helper_posts_two_forms_and_fetches_no_page(tmp_path, monkeypatch):
    sent: list[tuple[str, str]] = []
    real_init = TestClient.__init__

    def counted(self, *args, **kwargs):
        real_init(self, *args, **kwargs)
        self.event_hooks["request"].append(lambda r: sent.append((r.method, r.url.path)))

    monkeypatch.setattr(TestClient, "__init__", counted)
    client, _engine = consent_signed_in(consent_app_env(tmp_path, monkeypatch))
    assert sent == [("POST", "/signup"), ("POST", "/login")]
    assert client.get("/consent", follow_redirects=False).status_code == 200, "not signed in"


def test_the_log_in_helper_posts_the_login_form_and_fetches_no_page(monkeypatch):
    engine = upload_engine()
    app = create_app()
    sign_up(TestClient(app), engine, "U-1", "rikk")
    sent: list[tuple[str, str]] = []
    real_init = TestClient.__init__

    def counted(self, *args, **kwargs):
        real_init(self, *args, **kwargs)
        self.event_hooks["request"].append(lambda r: sent.append((r.method, r.url.path)))

    monkeypatch.setattr(TestClient, "__init__", counted)
    client = log_in(app, "rikk")
    assert sent == [("POST", "/login")]
    assert client.get("/upload", follow_redirects=False).status_code == 200, "not signed in"
