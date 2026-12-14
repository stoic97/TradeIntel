"""Signing in from a phone (TICKET-1210).

A phone keyboard adds a space after a suggested word and capitalises the first letter.
Sign-up already stripped the login id it stored; sign-in looked it up exactly as typed, so
" uat-trader " missed and the page said the id and password did not match. Both now read
the id through one function. Sign-up keeps the id's case, so sign-in does too: "Uat-trader"
is a different id, and the field tells the keyboard not to capitalise instead.
"""

from __future__ import annotations

import re

import pytest
from fastapi.testclient import TestClient

from services.production.api.app import create_app
from services.production.db.session import make_engine, run_migrations

CSRF = re.compile(r'name="csrf_token"\s+value="([^"]+)"')
FAILED = "That login id and password do not match an account."
PASSWORD = "a-long-enough-password"
TYPED_AS_IS = 'autocapitalize="none" autocorrect="off" spellcheck="false"'


@pytest.fixture()
def client(tmp_path, monkeypatch):
    db_url = f"sqlite:///{tmp_path / 'phone.db'}"
    monkeypatch.setenv("SCOPE_DB", db_url)
    monkeypatch.setenv("SCOPE_FILES", str(tmp_path / "files"))
    monkeypatch.setenv("SCOPE_SECRET_KEY", "test-secret-key-at-least-32-chars-long")
    run_migrations(make_engine(db_url))
    return TestClient(create_app())


def _token(client, path):
    return CSRF.search(client.get(path).text).group(1)


def _sign_up(client, login_id="uat-trader"):
    client.cookies.clear()
    response = client.post("/signup", data={"login_id": login_id, "password": PASSWORD,
                                            "csrf_token": _token(client, "/signup")},
                           follow_redirects=False)
    assert response.status_code == 303
    client.cookies.clear()


def _sign_in(client, login_id, password=PASSWORD):
    return client.post("/login", data={"login_id": login_id, "password": password,
                                       "csrf_token": _token(client, "/login")},
                       follow_redirects=False)


@pytest.mark.parametrize("typed", [" uat-trader", "uat-trader ", " uat-trader ", "uat-trader\t"])
def test_spaces_the_keyboard_added_around_the_login_id_still_sign_him_in(client, typed):
    _sign_up(client)
    response = _sign_in(client, typed)
    assert response.status_code == 303
    assert "scope_session" in response.cookies


def test_an_id_signed_up_with_spaces_around_it_signs_in_without_them(client):
    _sign_up(client, login_id="  uat-trader ")
    assert _sign_in(client, "uat-trader").status_code == 303


def test_sign_up_keeps_the_ids_case_so_sign_in_does_not_fold_it(client):
    _sign_up(client)
    response = _sign_in(client, "Uat-trader")
    assert response.status_code == 400
    assert FAILED in response.text


def test_a_wrong_password_still_gets_the_same_one_answer(client):
    _sign_up(client)
    response = _sign_in(client, " uat-trader ", password="not-the-right-password")
    assert response.status_code == 400
    assert FAILED in response.text
    assert "scope_session" not in response.cookies


def _input(html, name):
    return re.search(rf'<input[^>]*name="{name}"[^>]*>', html).group(0)


def test_the_sign_in_login_id_tells_the_keyboard_to_leave_it_as_typed(client):
    html = client.get("/login").text
    login_id = _input(html, "login_id")
    assert TYPED_AS_IS in login_id and 'autocomplete="username"' in login_id
    assert 'autocomplete="current-password"' in _input(html, "password")


def test_the_sign_up_login_id_tells_the_keyboard_to_leave_it_as_typed(client):
    html = client.get("/signup").text
    login_id = _input(html, "login_id")
    assert TYPED_AS_IS in login_id and 'autocomplete="username"' in login_id
    assert 'autocomplete="new-password"' in _input(html, "password")


def test_the_sign_in_page_after_a_failure_keeps_the_same_field(client):
    _sign_up(client)
    assert TYPED_AS_IS in _input(_sign_in(client, "nobody", password="wrong").text, "login_id")
