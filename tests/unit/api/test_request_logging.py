"""TICKET-938: the app writes a log a person can use when a trader says "my upload failed".

One line per request (method, path without its query, status, milliseconds, trader id, code
version), a stack trace for an unhandled exception, one line each for an admin view, a
classify, a deletion and an upload outcome, and nothing a trader typed or owns: no login id,
no password, no file name, no rupee figure.

The expected words come from the ticket's gate, not from the module: the request line's five
fields are named in the ticket, and the forbidden strings are planted here and searched for.
"""

from __future__ import annotations

import logging
import os
import re

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from services.production.api import cli
from services.production.api.app import create_app
from services.production.db import models as m
from services.production.db.session import make_engine, make_session, run_migrations
from tests.helpers.admin_page import ADMIN, add_trader, admin_client, admin_page_app
from tests.helpers.upload import CSRF, _two_days

LOGIN = "audit-login-938"
PASSWORD = "a-long-enough-password"
FILE_NAME = "my-private-book-938.csv"
REQUEST = "services.production.request"


def request_lines(caplog) -> list[str]:
    return [r.getMessage() for r in caplog.records if r.name == REQUEST]


def every_text(caplog) -> str:
    """Every record as a person would read it in journalctl, the traceback included."""
    handler = logging.Formatter()
    return "\n".join(handler.format(r) for r in caplog.records)


def drive(client: TestClient) -> int:
    """Sign up, consent, upload one file, read the Mirror: return how many requests were sent."""
    sent = []
    client.event_hooks["request"].append(lambda request: sent.append(request.url.path))
    client.follow_redirects = False
    csrf = CSRF.search(client.get("/signup").text).group(1)
    client.post(
        "/signup",
        data={
            "login_id": LOGIN,
            "display_name": "Nobody",
            "password": PASSWORD,
            "csrf_token": csrf,
        },
    )
    csrf = CSRF.search(client.get("/consent").text).group(1)
    client.post("/consent", data={"diagnosis": "yes", "engine_testing": "yes", "csrf_token": csrf})
    csrf = CSRF.search(client.get("/upload").text).group(1)
    client.post(
        "/upload",
        files={"file": (FILE_NAME, _two_days(), "text/csv")},
        data={"csrf_token": csrf},
    )
    client.get("/mirror")
    return len(sent)


@pytest.fixture()
def app():
    return create_app()


def test_sign_up_upload_mirror_writes_a_line_per_request_and_nothing_private(app, caplog):
    caplog.set_level(logging.INFO)
    sent = drive(TestClient(app))
    lines = request_lines(caplog)
    assert len(lines) == sent
    for field in ("method=", "path=", "status=", "ms=", "trader=", "version="):
        assert all(field in line for line in lines), field
    everything = every_text(caplog)
    assert LOGIN not in everything
    assert PASSWORD not in everything
    assert FILE_NAME not in everything
    assert "₹" not in everything
    # the _two_days fixture's prices and amounts, which are in the file the trader sent
    for figure in ("5300.00", "5310.00", "53.10"):
        assert figure not in everything


def test_the_request_line_has_the_path_and_never_the_query(app, caplog):
    caplog.set_level(logging.INFO)
    TestClient(app).get("/login?next=secret-query-938")
    (line,) = [x for x in request_lines(caplog) if "path=/login" in x]
    assert "secret-query-938" not in line
    assert re.search(r"status=200 ", line)
    assert re.search(r"ms=\d+", line)


def test_a_signed_in_request_names_the_trader_by_id_and_a_visitor_by_a_dash(app, caplog):
    caplog.set_level(logging.INFO)
    client = TestClient(app)
    client.get("/login")
    drive(client)
    with make_session(app.state.engine) as sess:
        trader_id = sess.scalar(select(m.Trader.id).where(m.Trader.login_id == LOGIN))
    lines = request_lines(caplog)
    assert any("path=/login " in x and "trader=-" in x for x in lines)
    assert any("path=/mirror " in x and f"trader={trader_id} " in x for x in lines)


def test_a_forced_exception_leaves_a_stack_trace_and_the_same_error_response(app, caplog):
    caplog.set_level(logging.INFO)

    def boom():
        raise RuntimeError("forced-938")

    app.add_api_route("/__boom", boom)
    response = TestClient(app, raise_server_exceptions=False).get("/__boom")
    assert response.status_code == 500
    assert response.text == "Internal Server Error"
    traced = [r for r in caplog.records if r.exc_info]
    assert traced, "no record carried the stack trace"
    assert "RuntimeError" in logging.Formatter().format(traced[0])
    assert any("path=/__boom" in x and "status=500" in x for x in request_lines(caplog))


def test_the_level_is_info_unless_scope_log_level_says_otherwise(monkeypatch):
    monkeypatch.delenv("SCOPE_LOG_LEVEL", raising=False)
    create_app()
    assert logging.getLogger("services.production").level == logging.INFO
    monkeypatch.setenv("SCOPE_LOG_LEVEL", "WARNING")
    create_app()
    assert logging.getLogger("services.production").level == logging.WARNING
    monkeypatch.setenv("SCOPE_LOG_LEVEL", "not-a-level")
    create_app()
    assert logging.getLogger("services.production").level == logging.INFO


def test_an_upload_outcome_line_has_the_import_id_outcome_and_counts(app, caplog):
    caplog.set_level(logging.INFO)
    drive(TestClient(app))
    with make_session(app.state.engine) as sess:
        imp = sess.scalars(select(m.Import).order_by(m.Import.id.desc())).first()
        expected = (imp.id, imp.outcome.value, imp.rows_in, imp.rows_parsed, imp.rows_excluded)
    (line,) = [r.getMessage() for r in caplog.records if r.getMessage().startswith("upload ")]
    assert f"import={expected[0]} " in line
    assert f"outcome={expected[1]} " in line
    assert f"rows_in={expected[2]} " in line
    assert f"rows_parsed={expected[3]} " in line
    assert f"rows_excluded={expected[4]}" in line


def test_an_admin_view_is_one_line_naming_the_admin_by_id(monkeypatch, caplog):
    caplog.set_level(logging.INFO)
    app = admin_page_app(monkeypatch)
    client = admin_client(app, app.state.engine)
    client.get("/admin")
    with make_session(app.state.engine) as sess:
        admin_id = sess.scalar(select(m.Trader.id).where(m.Trader.login_id == ADMIN))
    lines = [r.getMessage() for r in caplog.records if r.getMessage().startswith("admin view")]
    assert lines == [f"admin view actor=trader:{admin_id} page=index"]
    assert ADMIN not in lines[0].replace("trader:", "")


def test_a_deletion_logs_the_trader_id_and_the_outcome(app, caplog):
    caplog.set_level(logging.INFO)
    client = TestClient(app)
    drive(client)
    with make_session(app.state.engine) as sess:
        trader_id = sess.scalar(select(m.Trader.id).where(m.Trader.login_id == LOGIN))
    csrf = CSRF.search(client.get("/account/delete").text).group(1)
    client.post("/account/delete", data={"understood": "yes", "csrf_token": csrf})
    lines = [r.getMessage() for r in caplog.records if r.getMessage().startswith("deletion ")]
    assert lines == [f"deletion trader={trader_id} outcome=deleted"]


def test_classify_logs_the_trader_id_and_what_it_became(caplog):
    caplog.set_level(logging.INFO)
    db = os.environ["SCOPE_DB"]
    engine = make_engine(db)
    run_migrations(engine)
    trader_id = add_trader(engine, LOGIN, dev=False)
    cli.main(["--db", db, "classify", "--login-id", LOGIN, "--development-data"])
    lines = [r.getMessage() for r in caplog.records if r.getMessage().startswith("classify ")]
    assert lines == [f"classify trader={trader_id} development_data=True changed=True"]
    assert LOGIN not in every_text(caplog)
