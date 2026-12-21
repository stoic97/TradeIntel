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


def test_home_opens_the_scope_from_its_headline(client):
    """TICKET-1242: the "Start here" card leads in place of the verdict card; the report is a
    link under it, with the upload it read."""
    body = client.get("/").text
    assert "data-start-here=" in body and 'class="scope-card' not in body
    assert "of your losses in five days" not in body
    assert re.search(r"Your report · Upload \d+ · \d\d \w{3} \d{4}</p>", body)
    assert '<a class="link" href="/mirror">Open your report ›</a>' in body


def test_home_names_the_trader_and_offers_the_upload(client):
    body = client.get("/").text
    assert '<span class="num num--label">Fixture</span>' in body
    assert '<a class="btn btn--primary btn--block" href="/connect">Upload new trades</a>' in body
    assert "A new file replaces the days it covers." in body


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
