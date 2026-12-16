"""TICKET-1143 (found in UAT of 1004): the share line shows the full address, not only the path.

Gate: 1. the line shows https://<host>/c/<token>, built from the request's host, not hard-coded;
2. a rendered-page test on /challenge asserts the full address after "Make a link to share";
3. no change to the public page /c/<token> or to "Remove the link".

Pinned values and their sources: the host below is the one this test gives its own client as
base_url (not read back from the app); the token is read from the stored row; the sentence's
words are the ones the page rendered before this ticket (ticket description, "Anyone with this
link sees this card and nothing else:").
"""

from __future__ import annotations

import re

from fastapi.testclient import TestClient
from sqlalchemy import select

from services.production.api.app import create_app
from services.production.db import models as m
from services.production.db.session import make_session
from tests.helpers.upload import CSRF, sign_up

HOST = "scope-1143.example.test"
SENTENCE = "Anyone with this link sees this card and nothing else:"


def text(html: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)).strip()


def token(client):
    return CSRF.search(client.get("/challenge").text).group(1)


def declare_and_start(client, engine):
    client.post(
        "/rules/set",
        data={
            "factor": "most_trades",
            "value": "2",
            "csrf_token": CSRF.search(client.get("/rules/set?factor=most_trades").text).group(1),
        },
    )
    with make_session(engine) as sess:
        ids = [str(i) for i in sess.scalars(select(m.RuleDeclaration.id))]
    client.post("/challenge/start", data={"length": "10", "rule": ids, "csrf_token": token(client)})


def shared(engine):
    client = sign_up(
        TestClient(create_app(), base_url=f"http://{HOST}"), engine, "C-1", "challenger"
    )
    client.post(
        "/upload/demo", data={"csrf_token": CSRF.search(client.get("/upload").text).group(1)}
    )
    declare_and_start(client, engine)
    client.post("/challenge/stop", data={"csrf_token": token(client)})
    client.post("/challenge/share", data={"csrf_token": token(client)})
    with make_session(engine) as sess:
        link = sess.scalars(select(m.Challenge.share_token)).one()
    return client, link


def test_the_share_line_shows_the_full_address_from_the_requests_host(engine):
    client, link = shared(engine)
    page = text(client.get("/challenge").text)
    assert f"{SENTENCE} http://{HOST}/c/{link}" in page
    # the shown text is no bare path: nothing but the address follows the sentence
    assert f"{SENTENCE} /c/" not in page


def test_the_anchor_still_opens_the_card(engine):
    client, link = shared(engine)
    hrefs = re.findall(r'href="([^"]*/c/[^"]*)"', client.get("/challenge").text)
    assert hrefs and all(h.endswith(f"/c/{link}") for h in hrefs)
    assert client.get(hrefs[0].replace(f"http://{HOST}", "")).status_code == 200


def test_the_public_card_and_remove_the_link_are_unchanged(engine):
    client, link = shared(engine)
    public = TestClient(create_app(), base_url=f"http://{HOST}").get(f"/c/{link}")
    words = text(public.text)
    assert HOST not in public.text and SENTENCE not in words and "/c/" not in words
    assert "Remove the link" in text(client.get("/challenge").text)
    client.post("/challenge/unshare", data={"csrf_token": token(client)})
    assert TestClient(create_app()).get(f"/c/{link}").status_code == 404
