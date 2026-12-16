"""Plain helpers for the challenge tests, moved out of test_challenge_link_and_stop.py (TICKET-1103) so that no test file imports another."""

from __future__ import annotations

from sqlalchemy import select

from services.production.db import models as m
from services.production.db.session import make_session
from tests.helpers.upload import CSRF


def token(client, path="/challenge"):
    found = CSRF.search(client.get(path).text)
    assert found, f"no form on {path}"
    return found.group(1)


def set_rule(client):
    client.post(
        "/rules/set",
        data={
            "factor": "most_trades",
            "value": "2",
            "csrf_token": token(client, "/rules/set?factor=most_trades"),
        },
    )


def start(client, engine):
    with make_session(engine) as sess:
        ids = list(sess.scalars(select(m.RuleDeclaration.id)))
    return client.post(
        "/challenge/start",
        data={"length": "10", "rule": [str(i) for i in ids], "csrf_token": token(client)},
        follow_redirects=False,
    )


def stop(client):
    client.post("/challenge/stop", data={"csrf_token": token(client)})


def share(client):
    client.post("/challenge/share", data={"csrf_token": token(client)})
