"""TICKET-1460: the sample's footer names the version Scope is running.

The footer says which version computed the figures from the file. The sample's file never
changes, so it was read once and kept the version of that day through every later release.
It is read again when the running version is not the one that read it, so its footer is the
stamp a trader's upload gets now, from the one place both come from: the app's own version.

The versions here are made up, and no page is asked for a version typed in this repo.
"""

from __future__ import annotations

import re
from pathlib import Path

from sqlalchemy import func, select

from services.production.api import routes_sample
from services.production.api import scope_map as SM
from services.production.db import models as m
from services.production.db.session import make_session
from tests.helpers.read_again import send, words

EARLIER, RUNNING = "earlier-release", "running-release"
PAGES = (
    "/sample",
    *(f"/sample/chapter/{c.number}" for c in SM.CHAPTERS),
    *(f"/sample/fact/{key}" for key in SM.FACTS),
)
NAMED = re.compile(r"by Scope version (\S+), reading")
LINEAGE = re.compile(r"Computed from import .*? these versions\.")


def versions(client, path: str) -> list[str]:
    return NAMED.findall(words(client.get(path).text))


def run_as(client, version: str) -> None:
    """The same database under another release, as a deploy leaves it."""
    client.app.state.code_version = version


def sample_imports(engine) -> int:
    with make_session(engine) as sess:
        return sess.scalar(
            select(func.count())
            .select_from(m.Import)
            .join(m.Trader, m.Trader.id == m.Import.trader_id)
            .where(m.Trader.login_id == routes_sample.LOGIN_ID)
        )


# ---------- gate 1: the same version as a signed-in trader's pages, from one source ----------


def test_after_a_release_the_sample_names_the_version_a_traders_page_names(client):
    run_as(client, EARLIER)
    assert versions(client, "/sample") == [EARLIER]
    run_as(client, RUNNING)
    send(client)  # a trader's own file, read by the running version
    his = versions(client, "/mirror")
    assert his == [RUNNING]
    assert versions(client, "/sample") == his
    assert client.get("/health").json()["code_version"] == his[0]


def test_every_sample_page_names_the_running_version_after_one_more_read(client, engine):
    """One walk of every page: the footers, and that a release costs one read, not one a visit."""
    run_as(client, EARLIER)
    client.get("/sample")
    assert sample_imports(engine) == 1
    run_as(client, RUNNING)
    named = {path: found for path in PAGES if (found := versions(client, path))}
    assert {"/sample", "/sample/fact/unread", "/sample/fact/not-told"} <= named.keys()
    assert {path: v for path, v in named.items() if v != [RUNNING]} == {}
    assert sample_imports(engine) == 2


# ---------- gate 2: never typed in a template, never kept separately ----------


def test_no_template_or_sample_code_holds_a_version_of_its_own():
    api = Path("services/production/api")
    release = re.compile(r"\bv20\d\d\.\d\d?\.\d\d?")
    files = [*(api / "templates").rglob("*.html"), api / "routes_sample.py", api / "door.py"]
    typed = [str(p) for p in files if release.search(p.read_text(encoding="utf-8"))]
    assert typed == []


# ---------- what must not move ----------


def test_reading_it_again_changes_nothing_else_a_visitor_reads(client):
    def said() -> str:
        text, lines = LINEAGE.subn("", words(client.get("/sample").text))
        assert lines == 1
        return text

    run_as(client, EARLIER)
    before = said()
    run_as(client, RUNNING)
    assert said() == before


def test_a_traders_own_footer_keeps_the_version_that_read_his_file(client):
    run_as(client, EARLIER)
    send(client)
    run_as(client, RUNNING)
    client.get("/sample")
    assert versions(client, "/mirror") == [EARLIER]
