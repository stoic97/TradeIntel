"""TICKET-1328: every GET page answers HEAD.

A link preview fetcher can ask with HEAD before GET. A HEAD answers what a signed-out visitor's
GET answers, status and headers, with no body, so it never reaches anything a GET does for a
signed-in trader.
"""

from __future__ import annotations

import re

import pytest

from services.production.api import broker_fetch
from tests.helpers import worlds

WHATSAPP = {"User-Agent": "WhatsApp/2.23.20.0 A"}


@pytest.fixture()
def visitor(client):
    """Someone signed out: the folder's client with its session cookie dropped."""
    client.cookies.clear()
    return client


def test_the_door_answers_head_as_the_page_it_is(visitor):
    response = visitor.head("/", headers=WHATSAPP, follow_redirects=False)
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert response.content == b""


@pytest.mark.parametrize(
    "path",
    ("/", "/login", "/signup", "/sample", "/sample/chapter/1", "/health", "/mirror", "/nowhere"),
)
def test_head_answers_what_get_answers_without_the_body(visitor, path):
    got = visitor.get(path, headers=WHATSAPP, follow_redirects=False)
    head = visitor.head(path, headers=WHATSAPP, follow_redirects=False)
    assert head.status_code == got.status_code
    for name in ("content-type", "content-length", "location"):
        assert head.headers.get(name) == got.headers.get(name), name
    assert head.content == b""


def test_the_cards_image_answers_head(visitor):
    page = visitor.get("/").text
    image = re.search(r'property="og:image" content="([^"]+)"', page)[1]
    response = visitor.head(image, headers=WHATSAPP, follow_redirects=False)
    assert response.status_code == 200
    assert response.headers["content-type"] == "image/png"
    assert response.content == b""


def test_a_signed_in_traders_head_does_nothing_his_get_would(engine, monkeypatch):
    trader = worlds.client_of(worlds.mirror_contract(0), engine)

    def reached(*args, **kwargs):
        raise AssertionError("a HEAD reached the broker fetch")

    monkeypatch.setattr(broker_fetch, "on_visit", reached)
    response = trader.head("/", follow_redirects=False)
    assert response.status_code == 200
    assert "set-cookie" not in response.headers
    assert response.content == b""
