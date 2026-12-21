"""The site, rendered once a test session, for the scans that read every page (TICKET-1097).

Six scans read the whole site, and each rendered it again: the three scene scans (retired
words, bare numbers, rates written as percents) each walked the six scenes ``figure_pages``
renders, and the three link scans (the sample signed out, Your numbers and every signed-in
route) each walked their own pages. ``build`` renders all of it once, into one app on one
database, with the same traders and the same walks each scan used, and hands back a set
nobody can change.

The scenes are rendered with every bare number marked (``marked``), which is what the bare
number scan reads; ``Page.html`` is the same page with the marks taken out, which is what a
trader's browser gets and what the other scans read. The link walks are rendered unmarked,
because a mark inside an href would be a link nobody wrote.

A session fixture is made before the suite's function-scoped environment, so ``environment``
sets the same settings ``tests/conftest.py`` sets for each test, on a folder of its own, and
gives every one of them back before any test runs. All of it is made-up data.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, fields
from decimal import Decimal
from html import unescape
from itertools import product
from pathlib import Path
from types import MappingProxyType

import jinja2
import pytest
from alembic import command
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from markupsafe import Markup
from sqlalchemy import select

from services.production import demo
from services.production.accounts import auth
from services.production.api import app as app_module
from services.production.api import limits
from services.production.api import scope_map as S
from services.production.api.app import TEMPLATES, create_app
from services.production.api.figures import Figure, Written
from services.production.db import models as m
from services.production.db.session import dispose_all_engines, make_session
from tests import conftest as suite
from tests.helpers.admin_page import every_route
from tests.helpers.form_token import token_for
from tests.helpers.upload import sign_up
from tests.unit.api import figure_pages

# ---------- the marks the bare number scan reads ----------

LOOKS_LIKE_A_NUMBER = re.compile(r"[+−-]?₹?\d[\d,]*(\.\d+)?[%×]?")

OPEN, CLOSE = "", ""
"""Private-use characters a bare number is wrapped in on its way to a page, so it can be found
in the HTML. Being on a page is what matters: an id in a link or a size on an SVG is in a tag,
and is no figure a trader reads."""


def is_bare(value) -> bool:
    # A macro's Markup is its own template's output, read for bare numbers in its own right.
    if isinstance(value, Figure | Written | Markup | bool | jinja2.Undefined):
        return False
    if isinstance(value, int | float | Decimal):
        return True
    return isinstance(value, str) and LOOKS_LIKE_A_NUMBER.fullmatch(value.strip()) is not None


def marked(value):
    return f"{OPEN}{value}{CLOSE}" if is_bare(value) else value


def without_marks(html: str) -> str:
    return html.replace(OPEN, "").replace(CLOSE, "")


# ---------- what is kept ----------


@dataclass(frozen=True, slots=True)
class Page:
    """One response as a walk got it. ``marked`` is ``html`` with its bare numbers marked (the
    scenes); on an unmarked walk it is ``html`` itself. ``path`` is where a followed redirect
    ended, and ``content_type`` is the response's, where the walk kept them."""

    status: int
    html: str
    marked: str
    path: str = ""
    content_type: str = ""


def walk(pages: Mapping[str, Page]) -> Mapping[str, Page]:
    """A walk is its pages by path, in the order they were fetched, and cannot be added to."""
    return MappingProxyType(dict(pages))


@dataclass(frozen=True, slots=True)
class RenderedSite:
    scenes: Mapping[str, Mapping[str, Page]]
    """Every page in each of ``figure_pages``' six scenes, marked."""
    percenter: Page
    """The number page with capital and a number in per cent, which no scene sets, marked."""
    sample: Mapping[str, Page]
    """The sample, signed out, from /sample by its own links."""
    numbers: Mapping[str, Page]
    """Your numbers on the demo file, and every page it links to."""
    home: Mapping[str, Page]
    """Every signed-in GET route, filled in for the demo file."""
    fingerprint: str = ""

    def with_page(self, name: str, path: str, page: Page, scene: str | None = None) -> RenderedSite:
        """Another site with one page planted, for proving a scan catches it. This one is
        left as it was."""
        if scene is not None:
            scenes = dict(self.scenes)
            scenes[scene] = walk({**self.scenes[scene], path: page})
            return _replace(self, scenes=MappingProxyType(scenes))
        if name == "percenter":
            return _replace(self, percenter=page)
        return _replace(self, **{name: walk({**getattr(self, name), path: page})})


def _replace(site: RenderedSite, **changes) -> RenderedSite:
    values = {f.name: getattr(site, f.name) for f in fields(site)}
    values.update(changes)
    values["fingerprint"] = ""
    return RenderedSite(**values)


def fingerprint_of(site: RenderedSite) -> str:
    """A digest of every page in every walk, so a test that changed one is seen."""
    digest = hashlib.sha256()
    walks = [(f"scene {name}", pages) for name, pages in site.scenes.items()]
    walks += [
        ("percenter", {"/budget": site.percenter}),
        ("sample", site.sample),
        ("numbers", site.numbers),
        ("home", site.home),
    ]
    for name, pages in walks:
        for path, page in pages.items():
            for part in (
                name,
                path,
                str(page.status),
                page.html,
                page.marked,
                page.path,
                page.content_type,
            ):
                digest.update(part.encode("utf-8"))
                digest.update(b"\0")
    return digest.hexdigest()


# ---------- the environment ----------


@contextmanager
def environment(root: Path) -> Iterator[None]:
    """The settings ``tests/conftest.py``'s ``scope_environment`` gives each test, on a folder
    of this render's own, all given back on the way out."""
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("SCOPE_SECRET_KEY", suite.TEST_SECRET_KEY)
        patch.setenv("SCOPE_FILE_KEY", suite.TEST_FILE_KEY)
        patch.setattr(
            limits.shutil,
            "disk_usage",
            lambda _path: shutil._ntuple_diskusage(total=100, used=50, free=50),
        )
        patch.setenv("SCOPE_DB", f"sqlite:///{root / 'scope.db'}")
        patch.setenv("SCOPE_FILES", str(root / "files"))
        patch.delenv("SCOPE_PRODUCTION", raising=False)
        patch.delenv("ADMIN_LOGIN_IDS", raising=False)
        patch.setattr(auth, "_hasher", suite.CHEAP_HASHER)
        patch.setattr(app_module, "code_version", suite._cached_code_version)
        patch.setattr(command, "upgrade", suite._fast_upgrade)
        try:
            yield
        finally:
            dispose_all_engines()


@contextmanager
def numbers_marked() -> Iterator[None]:
    """Every bare number on its way to a page is marked, as test_figures' ``marking`` does.
    Templates are compiled with the finalize they meet, so the cache is emptied both ways."""
    env = TEMPLATES.env
    try:
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(env, "finalize", marked)
            env.cache.clear()
            yield
    finally:
        env.cache.clear()


# ---------- the walks, each as its scan walked it ----------


def _budget_in_per_cent(app) -> Page:
    """The number page with capital and a number in per cent, which no scene sets: it prints
    percents of its own. The demo's trader, as every scene is made up."""
    client = TestClient(app)
    figure_pages._sign_up(client, app.state.engine, "percenter")
    figure_pages._consent(client)
    client.post("/upload/demo", data={"csrf_token": figure_pages._token(client, "/upload")})
    client.post(
        "/budget",
        data={
            "csrf_token": figure_pages._token(client, "/budget"),
            "value": "2",
            "unit": "PCT",
            "capital_amount": "100000",
            "effective_from": "2024-01-01",
        },
    )
    response = client.get("/budget")
    return Page(
        response.status_code,
        without_marks(response.text),
        response.text,
        "/budget",
        response.headers.get("content-type", ""),
    )


def _kept(response) -> Page:
    return Page(
        response.status_code,
        response.text,
        response.text,
        response.url.path,
        response.headers.get("content-type", ""),
    )


SAMPLE_HREF = re.compile(r'href="([^"#]+)')


def _sample(app) -> dict[str, Page]:
    """test_display_and_links' walk: /sample signed out, every /sample link, redirects followed."""
    client = TestClient(app)
    pages: dict[str, Page] = {}
    queue = ["/sample"]
    while queue:
        path = queue.pop(0)
        if path in pages:
            continue
        r = client.get(path)
        pages[path] = _kept(r)
        if r.status_code != 200:
            continue
        for href in SAMPLE_HREF.findall(r.text):
            href = unescape(href)
            if href.startswith("/sample") and href.split("?")[0] not in pages:
                queue.append(href.split("#")[0])
    return pages


def _numbers(app) -> dict[str, Page]:
    """test_your_numbers' walk: its reader on the demo file, /numbers and every link on it."""
    c = sign_up(TestClient(app), app.state.engine, "N-1", "numbersreader")
    token = token_for(c)
    c.post("/upload/demo", data={"csrf_token": token}, follow_redirects=False)
    first = c.get("/numbers")
    pages = {"/numbers": _kept(first)}
    body = first.text[first.text.index("Your numbers") :]
    hrefs = {
        h.replace("&amp;", "&")
        for h in re.findall(r'href="([^"#]+)"', body)
        if h.startswith(("/mirror", "/numbers"))
    }
    for href in sorted(hrefs):
        pages.setdefault(href, _kept(c.get(href)))
    return pages


SIGNED_OUT = {"/login", "/signup", "/health"}
"""Pages for someone not signed in. The door ("/") is walked signed out by test_home_link."""
NOT_A_TRADER_PAGE = {
    "/admin",
    "/admin/",
    "/admin/traders/{trader_id}",
    "/admin/traders/{trader_id}/",
}
"""The operator's page: a trader gets the 404 (test_admin_page), and nothing links there."""
API = "/api/"
"""Scope's API answers an account's key, never a signed-in visit, and in JSON: not a page."""


def params(engine) -> dict[str, list[str]]:
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader).where(m.Trader.login_id == "homeward")).one()
        imp = demo.demo_import(sess, trader)
        journal = sess.scalars(
            select(m.Journal.id).where(m.Journal.import_id == imp.id).order_by(m.Journal.id)
        ).first()
        from services.production.mirror import loader

        day = loader.load_for(sess, trader)[0][0].trading_day
        first_trip = json.loads(sess.get(m.Journal, journal).trip_ids)[0]
    return {
        "import_id": [str(imp.id)],
        "journal_id": [str(journal)],
        "n": [str(c.number) for c in S.CHAPTERS],
        "key": list(S.FACTS),
        "iso": [str(day)],
        "token": ["no-such-link"],  # the challenge card's share link: none made, so it 404s
        "trip_id": [first_trip],  # the re-live page: a trade on that Journal
        "year": [str(day)[:4]],  # his year in review: a year his record holds
        "map_id": ["1"],  # columns to confirm (1288): homeward has none, so it 404s
        "broker": ["dhan", "zerodha"],  # the disconnect ask, one page per broker (1337)
    }


def signed_in_urls(engine) -> list[str]:
    """Every GET route the app has, not a list somebody keeps, filled in for "homeward"."""
    fill = params(engine)
    urls = []
    for route in every_route(create_app().routes):
        if not isinstance(route, APIRoute) or "GET" not in route.methods:
            continue
        if route.path in SIGNED_OUT | NOT_A_TRADER_PAGE or route.path.startswith(API):
            continue
        names = re.findall(r"\{(\w+)\}", route.path)
        missing = [n for n in names if n not in fill]
        assert not missing, f"{route.path}: say here how to fill {missing}"
        for values in product(*(fill[n] for n in names)):
            url = route.path
            for name, value in zip(names, values, strict=True):
                url = url.replace("{" + name + "}", value)
            urls.append(url)
    return urls


def _home(app) -> dict[str, Page]:
    """test_home_link's walk: "homeward" on the demo file, every signed-in GET route."""
    engine = app.state.engine
    c = sign_up(TestClient(app), engine, "H-1", "homeward")
    token = token_for(c)
    uploaded = c.post("/upload/demo", data={"csrf_token": token}, follow_redirects=False)
    if uploaded.status_code != 303:
        raise RuntimeError(f"the demo upload for the home walk answered {uploaded.status_code}")
    pages: dict[str, Page] = {}
    for url in signed_in_urls(engine):
        pages.setdefault(url, _kept(c.get(url)))
    return pages


# ---------- the render ----------


def build(root: Path) -> RenderedSite:
    """One app, one database, one render of every page the six scans read."""
    with environment(root):
        app = create_app()
        with numbers_marked():
            scenes = figure_pages.scenes(app, app.state.engine)
            percenter = _budget_in_per_cent(app)
        site = RenderedSite(
            scenes=MappingProxyType(
                {
                    scene: walk(
                        {
                            path: Page(status, without_marks(html), html)
                            for path, (status, html) in pages.items()
                        }
                    )
                    for scene, pages in scenes.items()
                }
            ),
            percenter=percenter,
            sample=walk(_sample(app)),
            numbers=walk(_numbers(app)),
            home=walk(_home(app)),
        )
    return _replace_fingerprint(site)


def _replace_fingerprint(site: RenderedSite) -> RenderedSite:
    values = {f.name: getattr(site, f.name) for f in fields(site)}
    values["fingerprint"] = fingerprint_of(site)
    return RenderedSite(**values)


def check_untouched(site: RenderedSite) -> None:
    """At the session's end: no test changed a page it read."""
    if fingerprint_of(site) != site.fingerprint:
        raise AssertionError("a test changed the rendered site it was given to read")
