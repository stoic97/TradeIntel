"""TICKET-1340: the Connect checks, and refusals that name what to recheck.

Gate 1: a test for each message and each broker, and a mismatch that keeps nothing. Gate 2: no
key, token or account number in a log line or an error page beyond the masked last four. Gate 3
is the D9 request on the ticket: every new sentence below is typed from that request, not read
back from the module that says it.

The client-ID check is the registry's (``connect_guides.check_client_id``), so each broker's
route calls one function before anything is sent to the broker. Only Dhan's route is on this
branch's base; Zerodha's, Upstox's and Groww's routes call the same function from their own
pull requests, and their sentences are pinned here through the registry.

Every token and client ID is made up here; a fake transport stands in for Dhan.
"""

from __future__ import annotations

import html as html_lib
import logging
import re
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from services.production.api import connect_guides as cg
from services.production.api import routes_connect_dhan as rc
from services.production.db import models as m
from services.production.db.session import make_session
from services.shared.schemas import scope_v1 as s
from tests.helpers import worlds
from tests.helpers.connect_frame import BROKERS, render_frame
from tests.helpers.dhan_fake import CLEAN_AS_API, FakeDhan, made_up_token
from tests.helpers.form_token import token_for

RIKK = worlds.LOGIN_ID
DHAN_TOKEN_PAGE = "https://web.dhan.co/index/profile"
GROWW_TOKEN_PAGE = "https://groww.in/trade-api/api-keys"


def _need(name: str):
    """The registry's name, or a failed assertion (not an ImportError) while it is missing."""
    assert hasattr(cg, name), f"connect_guides.{name} exists"
    return getattr(cg, name)


def _text(html: str) -> str:
    """What he reads; a full stop straight after a link stays against it."""
    text = re.sub(r"\s+", " ", html_lib.unescape(re.sub(r"<[^>]+>", " ", html))).strip()
    return re.sub(r" ([.,])", r"\1", text)


# ---------- the words, typed from the D9 request on this ticket ----------

BAD_ID = {
    "zerodha": "That isn't a Zerodha client ID. It's letters then digits, like AB1234, on your "
    "Kite profile.",
    # Dhan's own, D9-signed on 1190 (comment 18505). Changed by hand for TICKET-1457 on rikk's
    # live walk: the profile shows the Client ID beside the UCC, which traders mistake for it.
    "dhan": "That isn't a Dhan Client ID. It's the digits labelled Client ID on your Dhan "
    "profile, not the UCC.",
    "upstox": "That isn't an Upstox user ID. It's your UCC, the letters and digits on your "
    "Upstox profile.",
    "groww": "That isn't a Groww account ID. It's the letters and digits under Profile, then "
    "Trading preferences, on Groww.",
}
FAILED = {
    "zerodha": "Scope couldn't connect Zerodha. Check your API key, API secret and client ID.",
    "upstox": "Scope couldn't connect Upstox. Check your API key, API secret and client ID.",
    "dhan": "Scope couldn't connect Dhan. Check your client ID and access token.",
    "groww": "Scope couldn't connect Groww. Check your client ID and access token.",
}
RECONNECT_FAILED = {
    "zerodha": "Scope couldn't connect Zerodha again. Check the API key and API secret on your "
    "Zerodha app.",
    "upstox": "Scope couldn't connect Upstox again. Check the API key and API secret on your "
    "Upstox app.",
}
FRESH = {
    "dhan": "If the token has ended, generate a fresh token on Dhan and paste it here.",
    "groww": "If the token has ended, generate a fresh token on Groww and paste it here.",
}
DHAN_REJECTED = f"{FAILED['dhan']} {FRESH['dhan']}"
DHAN_EXPIRED = "That token has already ended. Generate a fresh token on Dhan and paste it here."
ALREADY = "Your Dhan account ••••0001 is already connected. You can see it in Your accounts."

GOOD = {
    "zerodha": [("AB1234", "AB1234"), (" ab1234 ", "AB1234"), ("ZXY123", "ZXY123")],
    "dhan": [("1000000001", "1000000001"), (" 12345 ", "12345")],
    "upstox": [("AB12CD", "AB12CD"), ("ab12cd", "AB12CD"), ("123456", "123456")],
    "groww": [("abc123x", "abc123x"), (" ABC123 ", "ABC123")],
}
BAD = {
    "zerodha": ["1234AB", "AB 1234", "AB-1234", "ABCDE12", "", "AB1"],
    "dhan": ["AB1234", "1234", "12 345", ""],
    "upstox": ["AB-12C", "A1", "AB 12CD", ""],
    "groww": ["ab 12", "ab", "ab_12", ""],
}


# ---------- the client-ID check, one per broker, before any broker call ----------


@pytest.mark.parametrize("key", BROKERS)
def test_each_broker_has_a_client_id_check(key):
    check = _need("check_client_id")
    for typed, kept in GOOD[key]:
        assert check(key, typed) == kept, (key, typed)


@pytest.mark.parametrize("key", BROKERS)
def test_a_wrong_client_id_is_refused_with_the_brokers_own_sentence(key):
    check = _need("check_client_id")
    refused = _need("ClientIdRefused")
    for typed in BAD[key]:
        with pytest.raises(refused) as why:
            check(key, typed)
        assert str(why.value) == BAD_ID[key], (key, typed)
        assert why.value.sentence == BAD_ID[key]


@pytest.mark.parametrize("key", BROKERS)
def test_the_refusal_never_repeats_what_he_typed(key):
    """An ID typed into the wrong box can be a full account number: it is never said back."""
    check = _need("check_client_id")
    refused = _need("ClientIdRefused")
    for typed in [t for t in BAD[key] if len(t.strip()) >= 4]:
        with pytest.raises(refused) as why:
            check(key, typed)
        assert typed.strip() not in str(why.value)


def test_every_broker_in_the_registry_has_a_check():
    check = _need("check_client_id")
    for key in cg.BY_BROKER:
        with pytest.raises(_need("ClientIdRefused")):
            check(key, "")


# ---------- a failed connect names what to recheck ----------


@pytest.mark.parametrize("key", BROKERS)
def test_a_failed_connect_names_the_fields_to_recheck(key):
    assert _need("failed")(key) == FAILED[key]


@pytest.mark.parametrize("key", ["zerodha", "upstox"])
def test_a_failed_reconnect_names_the_key_and_secret_on_his_app(key):
    assert _need("reconnect_failed")(key) == RECONNECT_FAILED[key]


@pytest.mark.parametrize("key", ["dhan", "groww"])
def test_a_token_broker_says_to_generate_a_fresh_token(key):
    assert _need("fresh_token")(key) == FRESH[key]


# ---------- "generate a fresh token" links to the broker's token page ----------


@pytest.mark.parametrize(("key", "page"), [("dhan", DHAN_TOKEN_PAGE), ("groww", GROWW_TOKEN_PAGE)])
def test_the_fresh_token_phrase_links_to_the_brokers_token_page(key, page):
    sentence = f"{FAILED[key]} {FRESH[key]}"
    html = render_frame(key, error=_need("refusal")(key, sentence))
    link = re.search(
        r'<a class="link" href="([^"]*)"[^>]*>([^<]*)</a>', html.split('role="alert"')[1]
    )
    assert link, "the refusal carries a link"
    assert link.group(1) == page
    assert link.group(2) == "generate a fresh token"
    assert 'target="_blank"' in link.group(0) and "noopener" in link.group(0)
    assert sentence in _text(html)


def test_an_oauth_brokers_refusal_has_no_token_link():
    html = render_frame("zerodha", error=_need("refusal")("zerodha", FAILED["zerodha"]))
    alert = html.split('role="alert"')[1].split("</p>", 1)[0]
    assert "<a " not in alert
    assert FAILED["zerodha"] in _text(html)


def test_a_plain_sentence_still_shows_as_it_is():
    html = render_frame("dhan", error=BAD_ID["dhan"])
    alert = html.split('role="alert"')[1].split("</p>", 1)[0]
    assert "<a " not in alert and BAD_ID["dhan"] in _text(html)


# ---------- Dhan's route: the check runs first, and the refusals say what to fix ----------


def _connect(him, client_id: str = "1000000001", token: str | None = None):
    data = {
        "csrf_token": token_for(him),
        "client_id": client_id,
        "token": token if token is not None else made_up_token(client_id),
    }
    return him.post("/connect/dhan", data=data, follow_redirects=False)


def _rows(engine) -> list[m.BrokerConnection]:
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader).where(m.Trader.login_id == RIKK)).one()
        return list(
            sess.scalars(
                select(m.BrokerConnection).where(m.BrokerConnection.trader_id == trader.id)
            ).all()
        )


def _grants(engine) -> list[bool]:
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader).where(m.Trader.login_id == RIKK)).one()
        return [
            e.granted
            for e in sess.scalars(
                select(m.ConsentEvent)
                .where(
                    m.ConsentEvent.trader_id == trader.id,
                    m.ConsentEvent.purpose == s.ConsentPurpose.BROKER_PULL,
                )
                .order_by(m.ConsentEvent.id)
            ).all()
        ]


def test_a_wrong_dhan_client_id_is_refused_before_dhan_is_asked(client, engine):
    fake = FakeDhan(CLEAN_AS_API)
    client.app.state.dhan_transport = fake
    answer = _connect(client, client_id="AB1234", token=made_up_token("1000000001"))
    assert answer.status_code == 400
    assert BAD_ID["dhan"] in _text(answer.text)
    assert fake.calls == [], "nothing is sent to Dhan"
    assert _rows(engine) == [] and _grants(engine) == []


def test_a_token_dhan_refuses_names_the_fields_and_links_a_fresh_token(client, engine):
    client.app.state.dhan_transport = FakeDhan(
        status=401, error={"errorCode": "DH-901", "errorType": "Invalid_Authentication"}
    )
    answer = _connect(client)
    assert answer.status_code == 400
    assert DHAN_REJECTED in _text(answer.text)
    assert (
        f'<a class="link" href="{DHAN_TOKEN_PAGE}" target="_blank" rel="noopener noreferrer">'
        "generate a fresh token</a>"
    ) in answer.text
    assert _rows(engine) == [] and _grants(engine) == []


def test_a_token_that_has_ended_links_a_fresh_token(client, engine):
    client.app.state.dhan_transport = FakeDhan()
    answer = _connect(
        client, token=made_up_token("1000000001", datetime.now(UTC) - timedelta(minutes=5))
    )
    assert answer.status_code == 400
    assert DHAN_EXPIRED in _text(answer.text)
    assert (
        f'<a class="link" href="{DHAN_TOKEN_PAGE}" target="_blank" rel="noopener noreferrer">'
        "Generate a fresh token</a>"
    ) in answer.text
    assert _rows(engine) == [] and _grants(engine) == []


def test_the_route_says_the_new_words():
    assert rc.REJECTED == DHAN_REJECTED
    assert rc.EXPIRED_ALREADY == DHAN_EXPIRED


# ---------- a mismatch says so and keeps nothing ----------


def test_a_token_for_another_account_keeps_nothing(client, engine):
    fake = FakeDhan(CLEAN_AS_API)
    client.app.state.dhan_transport = fake
    answer = _connect(client, client_id="1000000002", token=made_up_token("1000000001"))
    assert answer.status_code == 400 and rc.OTHER_ACCOUNT in _text(answer.text)
    assert fake.calls == [], "the token's own account is read before Dhan is asked"
    assert _rows(engine) == [] and _grants(engine) == []


def test_dhans_answer_for_another_account_keeps_nothing(client, engine):
    """A token that says nothing of its own account is matched on Dhan's profile answer."""
    client.app.state.dhan_transport = FakeDhan(CLEAN_AS_API)  # its profile is 1000000001's
    answer = _connect(client, client_id="1000000002", token="made-up-opaque-token-for-tests")
    assert answer.status_code == 400 and rc.OTHER_ACCOUNT in _text(answer.text)
    assert _rows(engine) == [] and _grants(engine) == []


# ---------- the same account already connected ----------


def test_the_same_account_again_says_it_is_already_connected(client, engine):
    fake = FakeDhan(CLEAN_AS_API)
    client.app.state.dhan_transport = fake
    assert _connect(client).status_code == 303
    (before,) = _rows(engine)
    asked = len(fake.calls)
    answer = _connect(client)
    assert answer.status_code == 409
    assert ALREADY in _text(answer.text)
    assert '<a class="link" href="/account#accounts">Your accounts</a>' in answer.text
    assert len(fake.calls) == asked, "nothing is sent to Dhan"
    (after,) = _rows(engine)
    assert (after.token_ciphertext, after.connected_at) == (
        before.token_ciphertext,
        before.connected_at,
    ), "the connection he has is kept as it was"
    assert _grants(engine) == [True], "no second grant"


def test_one_connection_per_broker_stays(client, engine):
    client.app.state.dhan_transport = FakeDhan(CLEAN_AS_API)
    assert _connect(client).status_code == 303
    _connect(client, client_id="1000000002", token="made-up-opaque-token-for-tests")
    assert len(_rows(engine)) == 1


# ---------- negative space: no key, token or account number beyond the last four ----------


def test_no_token_or_full_account_in_a_log_line_or_an_error_page(client, engine, caplog):
    token = made_up_token("1000000001")
    ended = made_up_token("1000000001", datetime.now(UTC) - timedelta(minutes=5))
    pages = []
    with caplog.at_level(logging.DEBUG):
        client.app.state.dhan_transport = FakeDhan(CLEAN_AS_API)
        pages.append(_connect(client, client_id="AB1000000001", token=token))  # wrong shape
        pages.append(_connect(client, client_id="1000000002", token=token))  # another account
        pages.append(_connect(client, token=ended))  # ended
        client.app.state.dhan_transport = FakeDhan(
            status=401, error={"errorCode": "DH-901", "errorType": "Invalid_Authentication"}
        )
        pages.append(_connect(client, token=token))  # refused by Dhan
        client.app.state.dhan_transport = FakeDhan(status=502, error={"errorCode": "DH-909"})
        pages.append(_connect(client, token=token))  # unreachable
        client.app.state.dhan_transport = FakeDhan(CLEAN_AS_API)
        pages.append(_connect(client, token=token))  # connects
        pages.append(_connect(client, token=token))  # already connected
        pages.append(client.get("/connect/dhan"))
    refusals = [p for p in pages if p.status_code >= 400]
    assert len(refusals) >= 6
    assert ALREADY in _text(refusals[-1].text)
    for answer in pages:
        assert token not in answer.text and ended not in answer.text
        assert "1000000001" not in answer.text and "1000000002" not in answer.text
    assert token not in caplog.text and ended not in caplog.text
    assert "1000000001" not in caplog.text and "1000000002" not in caplog.text
