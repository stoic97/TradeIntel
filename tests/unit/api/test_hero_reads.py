"""TICKET-1367: a hero screen records that he opened it, as a fact page does, so Home's
"M of N opened" counts both.

Serving /scope/hero/<key> to a signed-in trader writes one read row per trader, upload, key,
period and book, in the fact pages' own table (``fact_read``), under its own key namespace so a
hero never stands for a fact page of the same name. Nothing on the sample or the demo.

Home reads one function, ``found_pages.for_home``: the pages with a finding for this upload
(fact pages and hero screens together, each once) and which of them he opened.

Every record here is made up: the generated demo tradebook (data/fixtures/demo/), uploaded once
as an ordinary file (so it is his reading, with heroes that have a finding) and once through
the demo button (so it is the demo).
"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from services.production import demo
from services.production.api import scope_map as SM
from services.production.db import models as m
from services.production.db.session import make_session
from tests.unit.api import figure_pages as P

ROOT = Path(__file__).resolve().parents[3]
HERO = "clock"
FILE = demo.FILE


def _app():
    from services.production.api.app import create_app

    app = create_app()
    return app, TestClient(app)


@pytest.fixture()
def signed_in():
    """A trader with one made-up upload, as an ordinary file (not the demo button)."""
    app, client = _app()
    P._sign_up(client, app.state.engine, "hero-reader")
    P._consent(client)
    P._upload(client, FILE)
    with make_session(app.state.engine) as sess:
        imp = sess.scalars(select(m.Import)).one()
        assert not demo.is_demo(imp)
    return app, client


def _hero_rows(app, key: str = HERO) -> list[m.FactRead]:
    from services.production.api import fact_reads

    with make_session(app.state.engine) as sess:
        return list(
            sess.scalars(select(m.FactRead).where(m.FactRead.fact_key == fact_reads.hero_key(key)))
        )


def _record(app, sess):
    """The record Home reads for him, as the hero screens read it."""
    from services.production.api import heroes as H
    from services.production.api import scope_facts as SF
    from services.production.mirror import loader

    trader = sess.scalars(select(m.Trader)).one()
    trips, imp = loader.load_for(sess, trader, loader.current_import(sess, trader))
    context = SF.record_context(trips)
    return trader, H.Record(trips, imp, context, loader.expiries_for(sess, imp))


# ---------- gate 1: one read per trader, upload, key, period and book ----------


def test_opening_a_hero_records_one_read_however_often(signed_in):
    app, client = signed_in
    for _ in range(3):
        assert client.get(SM.hero_href(HERO)).status_code == 200
    rows = _hero_rows(app)
    assert len(rows) == 1
    row = rows[0]
    assert row.period == "all"
    assert row.book == ""
    with make_session(app.state.engine) as sess:
        imp = sess.scalars(select(m.Import)).one()
        trader = sess.scalars(select(m.Trader)).one()
    assert (row.trader_id, row.import_id) == (trader.id, imp.id)


def test_every_hero_screen_records_its_own_key(signed_in):
    app, client = signed_in
    for hero in SM.HEROES:
        assert client.get(SM.hero_href(hero.key)).status_code == 200
    for hero in SM.HEROES:
        assert len(_hero_rows(app, hero.key)) == 1, hero.key


def test_a_hero_read_is_not_a_fact_page_read(signed_in):
    """A hero keeps its own key: the chapter dials' "k of n read" still counts fact pages only."""
    from services.production.api import fact_reads

    app, client = signed_in
    client.get(SM.hero_href(HERO))
    with make_session(app.state.engine) as sess:
        trader = sess.scalars(select(m.Trader)).one()
        imp = sess.scalars(select(m.Import)).one()
        assert fact_reads.opened(sess, trader, imp) == frozenset()
        assert fact_reads.opened_heroes(sess, trader, imp) == frozenset({HERO})


def test_a_hero_key_is_never_a_fact_key():
    from services.production.api import fact_reads

    for hero in SM.HEROES:
        key = fact_reads.hero_key(hero.key)
        assert key not in SM.FACTS
        assert len(key) <= 32  # fact_read.fact_key is String(32)


# ---------- gate 2: Home's M counts hero and fact page reads together, per upload ----------


def test_home_counts_hero_and_fact_page_reads_together(signed_in):
    from services.production.api import found_pages

    app, client = signed_in
    with make_session(app.state.engine) as sess:
        trader, record = _record(app, sess)
        before = found_pages.for_home(sess, trader, record)
    facts = [p for p in before.pages if p.kind == "fact"]
    heroes = [p for p in before.pages if p.kind == "hero"]
    assert facts and heroes, before.pages
    assert before.m == 0
    assert before.n == len(before.pages) == len(set(before.pages))  # each page once

    # Opened twice each, and under another filter: still one page each.
    for page in (facts[0], heroes[0]):
        client.get(page.href)
        client.get(page.href)
    with make_session(app.state.engine) as sess:
        trader, record = _record(app, sess)
        after = found_pages.for_home(sess, trader, record)
    assert after.n == before.n
    assert after.m == 2
    assert after.opened == frozenset({facts[0], heroes[0]})
    assert after.is_opened(facts[0]) and after.is_opened(heroes[0])


def test_a_page_with_no_finding_is_not_counted_even_when_opened(signed_in):
    from services.production.api import found_pages

    app, client = signed_in
    with make_session(app.state.engine) as sess:
        trader, record = _record(app, sess)
        found = found_pages.for_home(sess, trader, record)
    unfound = [f.key for f in SM.PAGES if found_pages.Page("fact", f.key) not in found.pages]
    if not unfound:
        pytest.skip("every page has a finding on this record")
    client.get(SM.fact_href(unfound[0], lens=False))
    with make_session(app.state.engine) as sess:
        trader, record = _record(app, sess)
        assert found_pages.for_home(sess, trader, record).m == 0


def test_a_new_upload_starts_at_none_opened(signed_in):
    from services.production.api import found_pages

    app, client = signed_in
    client.get(SM.hero_href(HERO))
    again = FILE.read_bytes() + b"\n"  # the same trades, a new file: a new upload
    client.post(
        "/upload",
        files={"file": (FILE.name, again, "text/csv")},
        data={"csrf_token": P._token(client, "/upload")},
        follow_redirects=False,
    )
    with make_session(app.state.engine) as sess:
        assert len(sess.scalars(select(m.Import.id)).all()) == 2
        trader, record = _record(app, sess)
        assert found_pages.for_home(sess, trader, record).m == 0


def test_no_trader_has_opened_nothing(signed_in):
    from services.production.api import found_pages

    app, _client = signed_in
    with make_session(app.state.engine) as sess:
        _trader, record = _record(app, sess)
        found = found_pages.for_home(sess, None, record)
    assert found.m == 0 and found.n > 0


# ---------- gate 3: a sample or demo view records nothing ----------


def test_the_sample_records_nothing():
    app, client = _app()
    for hero in SM.HEROES:
        client.get(f"/sample/hero/{hero.key}")
    with make_session(app.state.engine) as sess:
        assert sess.scalars(select(m.FactRead.id)).first() is None


def test_the_demo_records_nothing():
    app, client = _app()
    P._sign_up(client, app.state.engine, "demo-visitor")
    P._consent(client)
    client.post(
        "/upload/demo", data={"csrf_token": P._token(client, "/upload")}, follow_redirects=False
    )
    assert client.get(SM.hero_href(HERO)).status_code == 200
    assert _hero_rows(app) == []


def test_a_signed_out_visit_records_nothing():
    app, client = _app()
    client.get(SM.hero_href(HERO), follow_redirects=False)
    with make_session(app.state.engine) as sess:
        assert sess.scalars(select(m.FactRead.id)).first() is None


# ---------- gate 4: no new table, one alembic head, the map says so ----------


def test_no_new_table_and_one_alembic_head():
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    assert len(ScriptDirectory.from_config(cfg).get_heads()) == 1
    assert "hero_read" not in m.Base.metadata.tables


def test_the_data_flow_map_names_the_reading():
    text = (ROOT / "docs/runbooks/data-flow-map.md").read_text(encoding="utf-8")
    assert "`fact_read`" in text
    assert "hero screens he opened" in text
