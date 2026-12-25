"""The server renews the day's Fyers login from the 15-day refresh token and the account's PIN.

Fyers' sign-in answers with a refresh token beside the day's token. With it, the app's hash and
the account's PIN, ``POST /api/v3/validate-refresh-token`` gives a new day's token with nobody
signing in. The refresh token and the PIN are kept like a broker key: Fernet ciphertext under the
file key, never in a log, a page, an error or the admin trail.

Every app id, secret, token and PIN here is made up. No test calls Fyers: a fake transport answers
in the shapes the PR records as read from Fyers' v3 documentation.
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
from datetime import UTC, datetime, timedelta

import pytest
from cryptography.fernet import Fernet
from sqlalchemy import create_engine, select, text

from services.production.db import models as m
from services.production.db.session import make_session, run_migrations
from services.production.market import fyers, renewal
from services.production.market import token as T

KEY = Fernet.generate_key().decode()
NOW = datetime(2026, 12, 28, 1, 30, tzinfo=UTC)  # 07:00 IST, a Monday
APP = fyers.FyersApp("MADEUP-100", "made-up-app-secret", "https://www.google.com")
PIN = "4826"
REFRESH_URL = "https://api-t1.fyers.in/api/v3/validate-refresh-token"


def jwt(exp: datetime | None, sub: str = "made-up") -> str:
    def part(d: dict) -> str:
        return base64.urlsafe_b64encode(json.dumps(d).encode()).decode().rstrip("=")

    claims = {"sub": sub} if exp is None else {"sub": sub, "exp": int(exp.timestamp())}
    return f"{part({'alg': 'none'})}.{part(claims)}.made-up-signature"


REFRESH = jwt(NOW + timedelta(days=12), "made-up-refresh")
DAY_TOKEN = jwt(NOW + timedelta(hours=23), "made-up-day")
SECRETS = (REFRESH, PIN, DAY_TOKEN, APP.secret)


class FakeRenewal:
    """Fyers' refresh endpoint, as far as the server can see it: records every request."""

    def __init__(self, status: int = 200, answer: dict | None = None, raises: bool = False):
        self.calls: list[tuple[str, str, dict, bytes | None]] = []
        self.status, self.raises = status, raises
        self.answer = answer or {"s": "ok", "code": 200, "message": "", "access_token": DAY_TOKEN}

    def __call__(self, method, url, headers, body, timeout):
        self.calls.append((method, url, dict(headers), body))
        if self.raises:
            raise OSError("made-up: network is unreachable")
        return self.status, json.dumps(self.answer).encode()


REFUSED = {"s": "error", "code": -16, "message": "Could not authenticate the user"}


def session():
    engine = create_engine("sqlite:///:memory:")
    run_migrations(engine)
    return make_session(engine)


def kept(sess, *, pin: str | None = PIN, refresh: str = REFRESH) -> None:
    renewal.keep_refresh(sess, KEY, refresh, actor="trader:1", now=NOW - timedelta(days=3))
    if pin is not None:
        assert renewal.keep_pin(sess, KEY, pin, now=NOW - timedelta(days=3))
    sess.commit()


def every_value(sess) -> str:
    out = []
    for table in m.Base.metadata.sorted_tables:
        for row in sess.execute(text(f'SELECT * FROM "{table.name}"')):
            out.append(" ".join(str(v) for v in row))
    return "\n".join(out)


# ---------- the request Fyers' docs describe ----------


def test_the_renewal_posts_the_apps_hash_the_refresh_token_and_the_pin_to_fyers():
    fake = FakeRenewal()
    got = fyers.renew(APP, REFRESH, PIN, transport=fake)
    ((method, url, headers, body),) = fake.calls
    assert (method, url) == ("POST", REFRESH_URL)
    assert headers.get("Content-Type") == "application/json"
    expected_hash = hashlib.sha256(f"{APP.app_id}:{APP.secret}".encode()).hexdigest()
    assert json.loads(body) == {
        "grant_type": "refresh_token",
        "appIdHash": expected_hash,
        "refresh_token": REFRESH,
        "pin": PIN,
    }
    assert APP.secret not in body.decode() + url + str(headers)
    assert got.access_token == DAY_TOKEN and got.refresh_token is None


def test_a_new_refresh_token_in_the_answer_is_handed_back():
    newer = jwt(NOW + timedelta(days=15), "made-up-newer")
    answer = {"s": "ok", "code": 200, "access_token": DAY_TOKEN, "refresh_token": newer}
    assert fyers.renew(APP, REFRESH, PIN, transport=FakeRenewal(answer=answer)).refresh_token == (
        newer
    )


def test_a_refusal_raises_with_the_brokers_code_and_no_secret():
    with pytest.raises(fyers.RenewalRefused) as caught:
        fyers.renew(APP, REFRESH, PIN, transport=FakeRenewal(status=400, answer=REFUSED))
    said = str(caught.value)
    assert "-16" in said
    assert not [s for s in SECRETS if s in said]


@pytest.mark.parametrize("fake", [FakeRenewal(status=503, answer={}), FakeRenewal(raises=True)])
def test_a_broker_that_cant_be_reached_is_not_a_refusal(fake):
    with pytest.raises(fyers.RenewalUnreachable) as caught:
        fyers.renew(APP, REFRESH, PIN, transport=fake)
    assert not [s for s in SECRETS if s in str(caught.value)]
    assert not isinstance(caught.value, fyers.RenewalRefused)


# ---------- gate 1: kept encrypted, with the cipher broker keys use ----------


def test_the_refresh_token_and_pin_are_kept_only_as_ciphertext_under_the_file_key():
    with session() as sess:
        kept(sess)
        row = sess.scalars(select(m.MarketRenewal)).one()
        assert REFRESH not in row.refresh_ciphertext and PIN not in row.pin_ciphertext
        fernet = Fernet(KEY.encode())
        assert fernet.decrypt(row.refresh_ciphertext.encode()).decode() == REFRESH
        assert fernet.decrypt(row.pin_ciphertext.encode()).decode() == PIN
        assert REFRESH not in every_value(sess) and PIN not in every_value(sess).split()


def test_the_refresh_tokens_end_is_its_own_exp_or_fifteen_days_from_the_sign_in():
    with session() as sess:
        assert renewal.keep_refresh(sess, KEY, REFRESH, actor="trader:1", now=NOW) == (
            NOW + timedelta(days=12)
        ).replace(microsecond=0)
        assert renewal.keep_refresh(sess, KEY, "not-a-jwt", actor="trader:1", now=NOW) == (
            NOW + timedelta(days=15)
        )


def test_a_pin_is_kept_only_beside_a_refresh_token_and_only_as_digits():
    with session() as sess:
        assert renewal.keep_pin(sess, KEY, PIN, now=NOW) is False
        renewal.keep_refresh(sess, KEY, REFRESH, actor="trader:1", now=NOW)
        with pytest.raises(ValueError) as caught:
            renewal.keep_pin(sess, KEY, "48a6", now=NOW)
        assert "48a6" not in str(caught.value)
        with pytest.raises(ValueError):
            renewal.keep_pin(sess, KEY, "123", now=NOW)
        assert renewal.keep_pin(sess, KEY, PIN, now=NOW) is True


def test_a_new_sign_in_replaces_the_refresh_token_and_deletes_the_pin():
    with session() as sess:
        kept(sess)
        renewal.keep_refresh(sess, KEY, jwt(NOW + timedelta(days=15)), actor="trader:1", now=NOW)
        row = sess.scalars(select(m.MarketRenewal)).one()
        assert row.pin_ciphertext is None


def test_forgetting_deletes_the_refresh_token_and_the_pin_at_once():
    with session() as sess:
        kept(sess)
        renewal.forget(sess)
        sess.commit()
        assert sess.scalars(select(m.MarketRenewal)).all() == []
        assert renewal.read(sess, KEY, now=NOW) is None


# ---------- gate 2: the day's login renewed before the sync, with nobody signing in ----------


def test_with_no_days_login_the_sync_renews_it_and_keeps_it_encrypted():
    fake = FakeRenewal()
    with session() as sess:
        kept(sess)
        login, line = renewal.renew(sess, APP, KEY, now=NOW, transport=fake)
        sess.commit()
        assert (login, line) == (DAY_TOKEN, None)
        assert T.read(sess, KEY, now=NOW) == DAY_TOKEN
        assert DAY_TOKEN not in every_value(sess)
        assert sess.scalars(select(m.MarketToken)).one().connected_by == renewal.RENEWED_BY


def test_a_renewal_that_brings_a_new_refresh_token_keeps_it_and_the_pin():
    newer = jwt(NOW + timedelta(days=15), "made-up-newer")
    answer = {"s": "ok", "code": 200, "access_token": DAY_TOKEN, "refresh_token": newer}
    with session() as sess:
        kept(sess)
        renewal.renew(sess, APP, KEY, now=NOW, transport=FakeRenewal(answer=answer))
        held = renewal.read(sess, KEY, now=NOW)
        assert held.refresh_token == newer and held.pin == PIN
        assert renewal.ends(sess) == (NOW + timedelta(days=15)).replace(microsecond=0)


def test_with_nothing_kept_there_is_no_request_and_no_line():
    fake = FakeRenewal()
    with session() as sess:
        assert renewal.renew(sess, APP, KEY, now=NOW, transport=fake) == (None, None)
    assert fake.calls == []


def test_an_ended_refresh_token_is_never_sent():
    fake = FakeRenewal()
    with session() as sess:
        kept(sess, refresh=jwt(NOW - timedelta(minutes=1)))
        login, line = renewal.renew(sess, APP, KEY, now=NOW, transport=fake)
    assert login is None and "connect fyers again" in line.lower() and fake.calls == []


def test_a_refresh_token_with_no_pin_is_never_sent():
    fake = FakeRenewal()
    with session() as sess:
        kept(sess, pin=None)
        login, line = renewal.renew(sess, APP, KEY, now=NOW, transport=fake)
    assert login is None and "pin" in line.lower() and fake.calls == []


def test_a_refused_renewal_deletes_the_pin_so_a_wrong_one_is_never_tried_twice():
    fake = FakeRenewal(status=400, answer=REFUSED)
    with session() as sess:
        kept(sess)
        login, line = renewal.renew(sess, APP, KEY, now=NOW, transport=fake)
        sess.commit()
        assert login is None and "-16" in line and "\n" not in line
        held = renewal.read(sess, KEY, now=NOW)
        assert held.refresh_token == REFRESH and held.pin is None
        assert renewal.renew(sess, APP, KEY, now=NOW, transport=fake)[0] is None
    assert len(fake.calls) == 1


def test_an_unreachable_broker_keeps_the_pin_for_the_next_run():
    with session() as sess:
        kept(sess)
        login, line = renewal.renew(sess, APP, KEY, now=NOW, transport=FakeRenewal(raises=True))
        assert login is None and "reached" in line
        assert renewal.read(sess, KEY, now=NOW).pin == PIN


# ---------- the command ----------


def _command_env(tmp_path, monkeypatch):
    url = f"sqlite:///{(tmp_path / 'scope.db').as_posix()}"
    monkeypatch.setenv("SCOPE_FILE_KEY", KEY)
    monkeypatch.setenv("SCOPE_MARKET_DIR", str(tmp_path / "market"))
    monkeypatch.setenv("FYERS_APP_ID", APP.app_id)
    monkeypatch.setenv("FYERS_SECRET_KEY", APP.secret)
    monkeypatch.setenv("FYERS_REDIRECT_URI", APP.redirect_uri)
    return url


def test_the_command_renews_the_login_then_syncs_with_it(tmp_path, monkeypatch, capsys):
    from services.production.api import cli
    from services.production.market import sync

    url = _command_env(tmp_path, monkeypatch)
    cli.main(["--db", url, "init-db"])
    with make_session(create_engine(url)) as sess:
        kept(sess)
    fake = FakeRenewal()
    monkeypatch.setattr(fyers, "DEFAULT_TRANSPORT", fake)
    clients = []
    monkeypatch.setattr(fyers, "history_client", lambda app, login: clients.append(login))
    monkeypatch.setattr(sync, "run", lambda *a, **k: {})
    monkeypatch.setattr(sync, "keep_closes", lambda *a, **k: {})
    monkeypatch.setattr(sync, "closes_missing", lambda *a, **k: {})
    cli.main(["--db", url, "market-sync"])
    out = capsys.readouterr().out
    assert len(fake.calls) == 1 and clients == [DAY_TOKEN]
    assert "renewed" in out and "needs login" not in out
    assert not [s for s in SECRETS if s in out]


def test_a_failed_renewal_prints_one_line_with_no_secret_and_needs_login(
    tmp_path, monkeypatch, capsys, caplog
):
    from services.production.api import cli

    caplog.set_level(logging.DEBUG)
    url = _command_env(tmp_path, monkeypatch)
    cli.main(["--db", url, "init-db"])
    with make_session(create_engine(url)) as sess:
        kept(sess)
    monkeypatch.setattr(fyers, "DEFAULT_TRANSPORT", FakeRenewal(status=400, answer=REFUSED))
    capsys.readouterr()  # init-db's own line names the database's path
    called = []
    monkeypatch.setattr(fyers, "history_client", lambda *a: called.append(a))
    cli.main(["--db", url, "market-sync"])
    out = capsys.readouterr().out
    lines = out.strip().splitlines()
    assert len([x for x in lines if "renew" in x]) == 1
    assert lines[-1].startswith("market-sync: needs login")
    assert called == []
    assert not [s for s in SECRETS if s in out + caplog.text]
    with make_session(create_engine(url)) as sess:
        assert sess.scalars(select(m.MarketSyncRun)).one().result == "needs login"
        stored = every_value(sess)
        assert not [s for s in (REFRESH, DAY_TOKEN, APP.secret) if s in stored]
        assert PIN not in stored.split()


def test_a_days_login_still_good_is_used_without_asking_fyers(tmp_path, monkeypatch, capsys):
    from services.production.api import cli
    from services.production.market import sync

    url = _command_env(tmp_path, monkeypatch)
    cli.main(["--db", url, "init-db"])
    with make_session(create_engine(url)) as sess:
        kept(sess)
        T.save(sess, KEY, jwt(datetime.now(UTC) + timedelta(hours=3)), actor="trader:1", now=NOW)
        sess.commit()
    fake = FakeRenewal()
    monkeypatch.setattr(fyers, "DEFAULT_TRANSPORT", fake)
    monkeypatch.setattr(fyers, "history_client", lambda *a: None)
    monkeypatch.setattr(sync, "run", lambda *a, **k: {})
    monkeypatch.setattr(sync, "keep_closes", lambda *a, **k: {})
    monkeypatch.setattr(sync, "closes_missing", lambda *a, **k: {})
    cli.main(["--db", url, "market-sync"])
    assert fake.calls == []


def test_the_migration_is_the_next_after_mains_head_and_imports_no_live_code():
    from pathlib import Path

    migration = Path("migrations/versions/0054_market_renewal.py")
    source = migration.read_text(encoding="utf-8")
    assert 'down_revision = "0053"' in source
    assert "services." not in source
