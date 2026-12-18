"""TICKET-1190, phase B: the connect page, connect again, and Disconnect.

Gate 1: a signed-in trader who has granted the broker consent on the version in force connects
his Dhan account, and the key is kept only through ``store_key``, encrypted, with the token's own
expiry. Gate 3: on expiry the page asks him to connect again in the words D9-signed on 1186
(comment 18014), typed below from that comment. Gate 4: Disconnect is a button; it deletes the
row and says so. The new page words are pinned as D9-signed on this ticket.

Every token is made up here; a fake transport stands in for Dhan.
"""

from __future__ import annotations

import logging
import re
from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient
from sqlalchemy import select, update

from services.production.accounts import consent as cs
from services.production.api import broker_fetch as bf
from services.production.api import routes_connect_dhan as rc
from services.production.db import models as m
from services.production.db.session import make_session
from tests.helpers.dhan_fake import CLEAN_AS_API, FakeDhan, made_up_token
from tests.helpers.form_token import token_for
from tests.helpers.upload import sign_up

# Consent version 2's second sentence, as D9-signed by rikk on 11 Dec 2026 (TICKET-1186, 18014).
SIGNED_AGAIN = "When Dhan's key expires, we delete our copy and ask you to connect again."


def _trader(client, engine, login_id: str, *, real: bool = False) -> TestClient:
    him = TestClient(client.app)
    sign_up(him, engine, "U-20", login_id)
    if real:
        with make_session(engine) as sess:
            sess.execute(
                update(m.Trader).where(m.Trader.login_id == login_id).values(development_data=False)
            )
            sess.commit()
    return him


def _connect(him: TestClient, client_id: str = "1000000001", token: str | None = None, agree=True):
    data = {
        "csrf_token": token_for(him),
        "client_id": client_id,
        "token": token if token is not None else made_up_token(client_id),
    }
    if agree:
        data["agree"] = "yes"
    return him.post("/connect/dhan", data=data, follow_redirects=False)


def _row(engine, login_id: str) -> m.BrokerConnection | None:
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader).where(m.Trader.login_id == login_id)).one()
        return sess.scalars(
            select(m.BrokerConnection).where(m.BrokerConnection.trader_id == trader.id)
        ).first()


def _broker_grants(engine, login_id: str) -> list[tuple[bool, str]]:
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader).where(m.Trader.login_id == login_id)).one()
        rows = sess.scalars(
            select(m.ConsentEvent)
            .where(
                m.ConsentEvent.trader_id == trader.id,
                m.ConsentEvent.purpose == "broker_pull",
            )
            .order_by(m.ConsentEvent.id)
        ).all()
        return [(r.granted, r.terms_version) for r in rows]


def _text(html: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)).strip()


# ---------- gate 1: the page, and a connect ----------


def test_the_page_shows_the_three_steps_the_form_and_the_consent(client, engine):
    him = _trader(client, engine, "sees-the-page")
    page = him.get("/connect/dhan")
    assert page.status_code == 200
    text = _text(page.text)
    assert "Connect Dhan" in text
    assert "Make a token on Dhan · 3 steps, about two minutes" in text
    assert text.count("Generate Access Token") >= 2
    assert 'name="token" type="password"' in page.text
    assert 'name="client_id"' in page.text
    assert cs.BROKER_PULL.what_we_fetch in text
    assert cs.BROKER_PULL.purpose.title in text
    assert 'name="agree"' in page.text


def test_a_connect_keeps_the_key_with_the_tokens_own_expiry_and_records_the_grant(client, engine):
    client.app.state.dhan_transport = FakeDhan(CLEAN_AS_API)
    him = _trader(client, engine, "connects")
    exp = datetime.now(UTC).replace(microsecond=0) + timedelta(hours=20)
    answer = _connect(him, token=made_up_token("1000000001", exp))
    assert answer.status_code == 303 and answer.headers["location"] == "/"
    row = _row(engine, "connects")
    assert row is not None and row.key_expires_at == exp
    assert _broker_grants(engine, "connects") == [(True, cs.BROKER_PULL.version)]


def test_without_his_tick_nothing_is_granted_or_kept(client, engine):
    client.app.state.dhan_transport = FakeDhan()
    him = _trader(client, engine, "no-tick")
    answer = _connect(him, agree=False)
    assert answer.status_code == 400
    assert rc.NEED_AGREE in _text(answer.text)
    assert _row(engine, "no-tick") is None and _broker_grants(engine, "no-tick") == []


def test_a_real_account_cannot_connect_while_the_consent_is_a_draft(client, engine):
    fake = FakeDhan()
    client.app.state.dhan_transport = fake
    him = _trader(client, engine, "real-trader", real=True)
    page = him.get("/connect/dhan")
    assert rc.NOT_OPEN in _text(page.text)
    assert 'action="/connect/dhan"' not in page.text
    answer = _connect(him)
    assert answer.status_code == 403 and rc.NOT_OPEN in _text(answer.text)
    assert _row(engine, "real-trader") is None
    assert _broker_grants(engine, "real-trader") == []
    assert fake.calls == []


def test_a_token_for_another_account_is_refused(client, engine):
    client.app.state.dhan_transport = FakeDhan()
    him = _trader(client, engine, "wrong-account")
    answer = _connect(him, client_id="1000000002", token=made_up_token("1000000001"))
    assert answer.status_code == 400 and rc.OTHER_ACCOUNT in _text(answer.text)
    assert _row(engine, "wrong-account") is None


def test_a_token_dhan_rejects_is_not_kept(client, engine):
    client.app.state.dhan_transport = FakeDhan(
        status=401, error={"errorCode": "DH-901", "errorType": "Invalid_Authentication"}
    )
    him = _trader(client, engine, "rejected-token")
    answer = _connect(him)
    assert answer.status_code == 400 and rc.REJECTED in _text(answer.text)
    assert _row(engine, "rejected-token") is None


def test_dhan_unreachable_keeps_nothing_and_says_so(client, engine):
    client.app.state.dhan_transport = FakeDhan(status=502, error={"errorCode": "DH-909"})
    him = _trader(client, engine, "dhan-unreachable")
    answer = _connect(him)
    assert answer.status_code == 503 and rc.UNREACHABLE in _text(answer.text)
    assert _row(engine, "dhan-unreachable") is None


def test_a_token_that_has_already_ended_is_not_kept(client, engine):
    client.app.state.dhan_transport = FakeDhan()
    him = _trader(client, engine, "ended-token")
    answer = _connect(
        him, token=made_up_token("1000000001", datetime.now(UTC) - timedelta(minutes=5))
    )
    assert answer.status_code == 400 and rc.EXPIRED_ALREADY in _text(answer.text)
    assert _row(engine, "ended-token") is None


# ---------- gate 3: connect again, in the words signed on 1186 ----------


def test_an_expired_key_lands_on_connect_again_in_the_signed_words(client, engine):
    client.app.state.dhan_transport = FakeDhan(CLEAN_AS_API)
    him = _trader(client, engine, "comes-back-late")
    _connect(him)
    with make_session(engine) as sess:
        row = sess.get(m.BrokerConnection, _row(engine, "comes-back-late").id)
        row.key_expires_at = datetime.now(UTC) - timedelta(minutes=1)
        sess.commit()
    home = him.get("/", follow_redirects=False)
    assert home.status_code == 303 and home.headers["location"] == bf.RECONNECT
    again = him.get(home.headers["location"])
    text = _text(again.text)
    assert "Connect Dhan again" in text
    assert SIGNED_AGAIN in text
    assert rc.AGAIN == SIGNED_AGAIN
    assert _row(engine, "comes-back-late") is None


# ---------- gate 4: Disconnect is a button, and it says what it did ----------


def test_connected_shows_the_connection_and_a_disconnect_button(client, engine):
    client.app.state.dhan_transport = FakeDhan(CLEAN_AS_API)
    him = _trader(client, engine, "is-connected")
    _connect(him)
    page = him.get("/connect/dhan")
    text = _text(page.text)
    assert "Connected to Dhan" in text
    assert 'action="/connect/dhan/disconnect"' in page.text
    assert "Disconnect Dhan" in text


def test_disconnect_deletes_the_key_and_says_so(client, engine):
    client.app.state.dhan_transport = FakeDhan(CLEAN_AS_API)
    him = _trader(client, engine, "disconnects")
    _connect(him)
    answer = him.post("/connect/dhan/disconnect", data={"csrf_token": token_for(him)})
    assert answer.status_code == 200
    assert rc.DISCONNECTED in _text(answer.text)
    assert _row(engine, "disconnects") is None
    assert [g for g, _ in _broker_grants(engine, "disconnects")] == [True, False]


# ---------- negative space ----------


def test_the_token_is_never_on_a_page_or_in_the_log(client, engine, caplog):
    token = made_up_token("1000000001")
    client.app.state.dhan_transport = FakeDhan(CLEAN_AS_API)
    him = _trader(client, engine, "token-hidden")
    with caplog.at_level(logging.DEBUG):
        first = _connect(him, client_id="1000000002", token=token)  # refused: wrong account
        kept = _connect(him, token=token)
        pages = [
            first.text,
            him.get("/connect/dhan").text,
            him.get("/", follow_redirects=True).text,
        ]
    assert kept.status_code == 303
    for html in pages:
        assert token not in html
    assert token not in caplog.text


def test_another_traders_connection_is_not_his(client, engine):
    client.app.state.dhan_transport = FakeDhan(CLEAN_AS_API)
    one = _trader(client, engine, "connected-one")
    _connect(one)
    other = _trader(client, engine, "not-connected")
    page = other.get("/connect/dhan")
    assert "Connected to Dhan" not in _text(page.text)
    other.post("/connect/dhan/disconnect", data={"csrf_token": token_for(other)})
    assert _row(engine, "connected-one") is not None


def test_the_page_offers_no_other_brokers_connection(client, engine):
    him = _trader(client, engine, "dhan-only")
    page = him.get("/connect/dhan")
    actions = re.findall(r'action="([^"]+)"', page.text)
    assert actions and all(a.startswith("/connect/dhan") for a in actions)
    for other in ("Connect Zerodha", "Connect Upstox", "Connect Groww"):
        assert other not in page.text


def test_signed_out_goes_to_sign_in():
    from services.production.api.app import create_app

    anyone = TestClient(create_app())
    assert anyone.get("/connect/dhan", follow_redirects=False).headers["location"] == "/login"
