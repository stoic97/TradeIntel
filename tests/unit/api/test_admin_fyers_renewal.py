"""The Market data card keeps Fyers' refresh token and the account's PIN, so the server can renew
the day's login, and deletes both on "Connect Fyers" again or a disconnect.

Every token, code and PIN here is made up; the broker's code exchange is faked, never the
network.
"""

from __future__ import annotations

import base64
import json
import logging
import re
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select, text

from services.production.db import models as m
from services.production.db.session import make_session
from services.production.market import fyers, renewal
from tests.helpers.admin_page import add_trader, admin_client, admin_page_app, signed_in

CSRF = re.compile(r'name="csrf_token"\s+value="([^"]+)"')
APP_ID, SECRET = "MADEUP-100", "made-up-secret"
PIN = "4826"
CODE = "a-pasted-code"


def jwt(expires: datetime, sub: str) -> str:
    def part(d: dict) -> str:
        return base64.urlsafe_b64encode(json.dumps(d).encode()).decode().rstrip("=")

    return f"{part({'alg': 'none'})}.{part({'exp': int(expires.timestamp()), 'sub': sub})}.made-up"


TOKEN = jwt(datetime.now(UTC) + timedelta(hours=5), "made-up-day")


def refresh_ending(days: float) -> str:
    return jwt(datetime.now(UTC) + timedelta(days=days), "made-up-refresh")


@pytest.fixture()
def app(monkeypatch, tmp_path):
    monkeypatch.setenv("FYERS_APP_ID", APP_ID)
    monkeypatch.setenv("FYERS_SECRET_KEY", SECRET)
    monkeypatch.setenv("FYERS_REDIRECT_URI", "https://www.google.com")
    monkeypatch.setenv("SCOPE_MARKET_DIR", str(tmp_path / "market"))
    application = admin_page_app(monkeypatch)
    application.state.refresh = refresh_ending(15)
    monkeypatch.setattr(
        fyers, "exchange", lambda app_, code: fyers.Login(TOKEN, application.state.refresh)
    )
    return application


@pytest.fixture()
def engine(app):
    return app.state.engine


def admin(app, engine):
    client = admin_client(app, engine)
    page = client.get("/admin")
    assert page.status_code == 200
    return client, CSRF.search(page.text)[1]


def sign_in(client, csrf):
    got = client.post(
        "/admin/fyers/paste", data={"csrf_token": csrf, "address": f"https://x/?auth_code={CODE}"}
    )
    assert "fyers=connected" in got.headers["location"]


def keep_pin(client, csrf, pin=PIN):
    return client.post("/admin/fyers/pin", data={"csrf_token": csrf, "pin": pin})


def held(app, engine):
    with make_session(engine) as sess:
        return renewal.read(sess, app.state.settings.file_key, now=datetime.now(UTC))


def actions(engine) -> list[tuple[str, str | None]]:
    with make_session(engine) as sess:
        return [(a.action, a.target) for a in sess.scalars(select(m.AdminAction))]


def cells(engine) -> list[str]:
    """Every stored value, one string each: a four-digit PIN can turn up inside a timestamp or
    a ciphertext by chance, so it is looked for as a whole value."""
    with make_session(engine) as sess:
        return [
            str(v)
            for table in m.Base.metadata.sorted_tables
            for row in sess.execute(text(f'SELECT * FROM "{table.name}"'))
            for v in row
        ]


def every_value(engine) -> str:
    with make_session(engine) as sess:
        return "\n".join(
            " ".join(str(v) for v in row)
            for table in m.Base.metadata.sorted_tables
            for row in sess.execute(text(f'SELECT * FROM "{table.name}"'))
        )


# ---------- gate 1: kept after one sign-in, the PIN typed on this page ----------


def test_a_sign_in_keeps_the_refresh_token_encrypted(app, engine):
    client, csrf = admin(app, engine)
    sign_in(client, csrf)
    kept = held(app, engine)
    assert kept.refresh_token == app.state.refresh and kept.pin is None
    assert app.state.refresh not in every_value(engine)


def test_the_pin_typed_on_the_card_is_kept_encrypted(app, engine):
    client, csrf = admin(app, engine)
    sign_in(client, csrf)
    got = keep_pin(client, csrf)
    assert got.status_code == 303 and "fyers=pin-kept" in got.headers["location"]
    assert held(app, engine).pin == PIN
    assert PIN not in cells(engine)
    assert ("fyers_pin_kept", None) in actions(engine)


def test_the_pin_form_without_the_pages_csrf_token_keeps_nothing(app, engine):
    client, csrf = admin(app, engine)
    sign_in(client, csrf)
    got = client.post("/admin/fyers/pin", data={"pin": PIN})
    assert got.status_code == 403 and held(app, engine).pin is None


def test_a_pin_before_any_sign_in_is_refused(app, engine):
    client, csrf = admin(app, engine)
    got = keep_pin(client, csrf)
    assert "fyers=pin-no-refresh" in got.headers["location"] and held(app, engine) is None


def test_a_pin_that_isnt_digits_is_refused_and_not_echoed(app, engine):
    client, csrf = admin(app, engine)
    sign_in(client, csrf)
    got = keep_pin(client, csrf, "48z6")
    assert "fyers=pin-bad" in got.headers["location"] and "48z6" not in got.headers["location"]
    assert held(app, engine).pin is None


@pytest.mark.parametrize("who", ["signed out", "trader"])
@pytest.mark.parametrize("path", ["/admin/fyers/pin", "/admin/fyers/disconnect"])
def test_anyone_but_an_admin_gets_the_same_404(app, engine, who, path):
    client = signed_in(app, None if who == "signed out" else add_trader(engine, "someone"))
    unknown, got = client.post("/no-such-page"), client.post(path, data={"pin": PIN})
    assert got.status_code == 404 and got.text == unknown.text


# ---------- 19368's addition: Connect again or a disconnect deletes both at once ----------


def test_connect_fyers_again_deletes_the_refresh_token_and_the_pin(app, engine):
    client, csrf = admin(app, engine)
    sign_in(client, csrf)
    keep_pin(client, csrf)
    assert held(app, engine).pin == PIN
    client.post("/admin/fyers/connect", data={"csrf_token": csrf}, follow_redirects=False)
    assert held(app, engine) is None
    with make_session(engine) as sess:
        assert sess.scalars(select(m.MarketRenewal)).all() == []


def test_a_new_pasted_sign_in_deletes_the_old_pin(app, engine):
    client, csrf = admin(app, engine)
    sign_in(client, csrf)
    keep_pin(client, csrf)
    app.state.refresh = refresh_ending(14)
    sign_in(client, csrf)
    kept = held(app, engine)
    assert kept.refresh_token == app.state.refresh and kept.pin is None


def test_disconnect_deletes_the_refresh_token_the_pin_and_the_days_login(app, engine):
    client, csrf = admin(app, engine)
    sign_in(client, csrf)
    keep_pin(client, csrf)
    got = client.post("/admin/fyers/disconnect", data={"csrf_token": csrf})
    assert got.status_code == 303 and "fyers=disconnected" in got.headers["location"]
    with make_session(engine) as sess:
        assert sess.scalars(select(m.MarketRenewal)).all() == []
        assert sess.scalars(select(m.MarketToken)).all() == []
    assert ("fyers_disconnected", None) in actions(engine)


def test_disconnect_without_the_pages_csrf_token_deletes_nothing(app, engine):
    client, csrf = admin(app, engine)
    sign_in(client, csrf)
    keep_pin(client, csrf)
    assert client.post("/admin/fyers/disconnect").status_code == 403
    assert held(app, engine).pin == PIN


# ---------- gate 3: the card shows the end day, and says Connect Fyers again from 3 days before ----------


def ends_line(day: datetime) -> str:
    return day.astimezone(renewal.ZONE).strftime("%d %b %Y")


def test_the_card_shows_the_day_the_refresh_token_ends(app, engine):
    client, csrf = admin(app, engine)
    sign_in(client, csrf)
    keep_pin(client, csrf)
    page = client.get("/admin").text
    assert ends_line(datetime.now(UTC) + timedelta(days=15)) in page
    assert "Connect Fyers again" not in page


def test_the_card_asks_for_the_pin_after_a_sign_in(app, engine):
    client, csrf = admin(app, engine)
    sign_in(client, csrf)
    page = client.get("/admin").text
    assert 'name="pin"' in page and 'type="password"' in page and "Type the" in page


@pytest.mark.parametrize(("days", "says"), [(4, False), (3, True), (1, True), (-1, True)])
def test_the_card_says_connect_fyers_again_from_three_days_before_the_end(app, engine, days, says):
    client, csrf = admin(app, engine)
    app.state.refresh = refresh_ending(days)
    sign_in(client, csrf)
    keep_pin(client, csrf)
    page = client.get("/admin").text
    assert ("Connect Fyers again" in page) is says


# ---------- no secret anywhere ----------


def test_no_refresh_token_pin_or_code_in_any_page_log_redirect_or_admin_action(app, engine, caplog):
    caplog.set_level(logging.DEBUG)
    client, csrf = admin(app, engine)
    sign_in(client, csrf)
    said = keep_pin(client, csrf).headers["location"]
    page = client.get("/admin").text + client.get("/admin?fyers=pin-kept").text
    secrets = (app.state.refresh, TOKEN, CODE, SECRET)
    assert not [s for s in secrets if s in page + said + caplog.text]
    assert f'value="{PIN}"' not in page and PIN not in caplog.text and PIN not in said
    with make_session(engine) as sess:
        trail = " ".join(f"{a.action} {a.target}" for a in sess.scalars(select(m.AdminAction)))
    assert not [s for s in (*secrets, PIN) if s in trail]
