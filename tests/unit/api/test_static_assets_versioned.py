"""TICKET-1131: a page always gets the stylesheet and scripts it was deployed with.

Found in train-3 UAT (staging, 30 Nov 2026): Your calendar drew its results across neighbouring
cells, at phone width too, and its months never sat side by side. The calendar's markup was
right; Safari had applied an app.css cached from before the calendar existed, because every
stylesheet and script was linked at a fixed address (``/static/css/app.css``). After a deploy a
returning reader could keep the old file and see new pages without their styles.

Pinned here: every stylesheet and script a page links carries ``?v=`` and a short hash of that
file's own bytes, so a changed file has a new address and an unchanged one keeps its address.
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from services.production.api.app import create_app
from tests.unit.api import figure_pages as P

STATIC = Path("services/production/api/static")
LINK = re.compile(r'<(?:link[^>]+href|script[^>]+src)="(/static/(?:css|js)/[^"]+)"')


def version_of(path: str) -> str:
    return hashlib.sha256((STATIC / path).read_bytes()).hexdigest()[:10]


@pytest.fixture()
def demo():
    app = create_app()
    client = TestClient(app)
    P._sign_up(client, app.state.engine, "visitor")
    P._consent(client)
    client.post(
        "/upload/demo", data={"csrf_token": P._token(client, "/upload")}, follow_redirects=False
    )
    return client


def links(html: str) -> list[str]:
    found = LINK.findall(html)
    assert found, "the page links no stylesheet or script"
    return found


@pytest.mark.parametrize("path", ["/", "/numbers", "/mirror/fact/math"])
def test_every_stylesheet_and_script_carries_its_own_version(demo, path):
    for href in links(demo.get(path).text):
        address, _, query = href.partition("?")
        name = address.removeprefix("/static/")
        assert query == f"v={version_of(name)}", f"{path}: {href}"


def test_the_signed_out_front_page_is_versioned_too():
    for href in links(TestClient(create_app()).get("/").text):
        assert "?v=" in href, href


def test_the_versioned_address_serves_the_file(demo):
    for href in links(demo.get("/").text):
        r = demo.get(href)
        assert r.status_code == 200, href
        assert r.content == (STATIC / href.split("?")[0].removeprefix("/static/")).read_bytes()


def test_a_changed_file_gets_a_new_address(tmp_path, monkeypatch):
    from services.production.api import static_assets

    (tmp_path / "css").mkdir()
    f = tmp_path / "css" / "x.css"
    f.write_text("a{}")
    monkeypatch.setattr(static_assets, "STATIC", tmp_path)
    static_assets.asset.cache_clear()
    first = static_assets.asset("css/x.css")
    f.write_text("a{color:red}")
    static_assets.asset.cache_clear()
    assert static_assets.asset("css/x.css") != first
    static_assets.asset.cache_clear()
