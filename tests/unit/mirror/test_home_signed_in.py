"""Home, signed in (handoff 5, screen 20): the headline card, latest Journals, upload.

Through the app, with the 40-trade fixture trader signed in.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime

from fastapi.testclient import TestClient

from services.production.accounts import auth
from services.production.api.app import create_app
from services.production.db import models as m
from services.production.db.session import make_session
from tests.helpers.form_token import token_for


def test_home_opens_the_scope_from_its_top_row(client):
    """TICKET-1362 (was TICKET-1242's Start here card): Home opens with its top row, and the
    report is its primary button, Open Scope; the Start here card and the bare "Open your report"
    link left Home (Your edge, on Account progress, carries the finding)."""
    body = client.get("/").text
    assert 'class="scope-card' not in body and "data-start-here=" not in body
    assert "of your losses in five days" not in body
    assert '<a class="btn btn--primary hs-btn" href="/mirror">Open Scope</a>' in body
    assert "Open your report" not in body


def test_home_names_the_trader_and_offers_the_upload(client):
    """TICKET-1362: his initial opens his account, named in full for a screen reader; the upload
    is the top row's outline button (the big upload card left Home)."""
    body = client.get("/").text
    assert 'aria-label="Your account: Fixture">F</a>' in body
    assert '<a class="btn btn--secondary hs-btn" href="/connect">Upload new trades</a>' in body
    assert "upload-card" not in body


def test_home_is_the_home_tab(client):
    """TICKET-860: the nav leads with Home, and on Home that tab is the current one."""
    body = client.get("/").text
    assert '<nav class="bottom-nav"' in body
    assert re.findall(r'href="([^"]+)" aria-current="page"', body) == ["/"]


def test_without_journals_there_is_no_empty_journal_list(client):
    body = client.get("/").text
    assert "Latest Journals" not in body and "Days worth a look" not in body


def test_signed_in_without_a_record_goes_where_he_belongs(engine):
    with make_session(engine) as sess:
        sess.add(
            m.Trader(
                display_name="New",
                login_id="new",
                password_hash=auth.hash_password("a-long-enough-password"),
                created_at=datetime.now(UTC),
                development_data=True,
            )
        )
        sess.commit()
    c = TestClient(create_app())
    csrf = token_for(c)
    c.post(
        "/login",
        data={"login_id": "new", "password": "a-long-enough-password", "csrf_token": csrf},
        follow_redirects=False,
    )
    r = c.get("/", follow_redirects=False)
    assert (r.status_code, r.headers["location"]) == (303, "/connect")
