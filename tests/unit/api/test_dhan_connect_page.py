"""TICKET-1190, phase B: the connect page, connect again, and Disconnect.

Gate 1: a signed-in trader who has granted the broker consent on the version in force connects
his Dhan account, and the key is kept only through ``store_key``, encrypted, with the token's own
expiry. Gate 3: on expiry the page asks him to connect again in the words D9-signed on 1186
(comment 18014), typed below from that comment. Gate 4: Disconnect is a button; it deletes the
row and says so. The new page words are typed below from the D9 request on this ticket
(comment 18504, signed by rikk in comment 18505), not read back from the route module.

Every token is made up here; a fake transport stands in for Dhan.
"""

from __future__ import annotations

import dataclasses
import html as html_lib
import logging
import re
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update

from services.production.accounts import consent as cs
from services.production.api import broker_fetch as bf
from services.production.api import routes_connect_dhan as rc
from services.production.db import models as m
from services.production.db.session import make_session
from services.shared.schemas import scope_v1 as s
from tests.helpers import worlds
from tests.helpers.dhan_fake import CLEAN_AS_API, FakeDhan, made_up_token
from tests.helpers.form_token import token_for

# Consent version 2's second sentence, as D9-signed by rikk on 11 Dec 2026 (TICKET-1186, 18014).
RIKK = worlds.LOGIN_ID
SIGNED_AGAIN = "When Dhan's key expires, we delete our copy and ask you to connect again."


def _trader(client, engine, *, real: bool = False):
    """rikk, the folder's client: signed up and consented, nothing uploaded. A real account when
    asked: development data off, as every partner's account is."""
    if real:
        with make_session(engine) as sess:
            sess.execute(
                update(m.Trader).where(m.Trader.login_id == RIKK).values(development_data=False)
            )
            sess.commit()
    return client


def _connect(him, client_id: str = "1000000001", token: str | None = None):
    # Changed by hand for TICKET-1333 (ruling 18773 on the epic): pressing Connect is his
    # agreement, so the form posts no tick; the grant is recorded on the press.
    data = {
        "csrf_token": token_for(him),
        "client_id": client_id,
        "token": token if token is not None else made_up_token(client_id),
    }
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
                m.ConsentEvent.purpose == s.ConsentPurpose.BROKER_PULL,
            )
            .order_by(m.ConsentEvent.id)
        ).all()
        return [(r.granted, r.terms_version) for r in rows]


def _text(html: str) -> str:
    return re.sub(r"\s+", " ", html_lib.unescape(re.sub(r"<[^>]+>", " ", html))).strip()


# ---------- gate 1: the page, and a connect ----------


def test_the_page_shows_the_three_steps_the_form_and_the_consent(client, engine):
    him = _trader(client, engine)
    page = him.get("/connect/dhan")
    assert page.status_code == 200
    text = _text(page.text)
    assert "Connect Dhan" in text
    # Changed by hand for TICKET-1333: the steps, the intro and the footer moved into the
    # Connect frame (connect_guides.py), in the panel "How to connect Dhan"; their words are
    # pinned in test_connect_frame.py, typed from the D9 request on 1333.
    assert "How to connect Dhan" in text
    # Changed by hand for TICKET-1457: Dhan's four screens, walked live on 25 Dec 2026.
    assert "4 steps · about two minutes" in text
    assert 'name="token" type="password"' in page.text
    assert 'name="client_id"' in page.text
    assert cs.BROKER_PULL.what_we_fetch in text
    # Changed by hand for TICKET-1333 (ruling 18773): the tick, which carried the purpose's
    # title, is gone; pressing Connect is the consent, stated above the button.
    assert cs.BROKER_PULL.purpose.title not in text
    assert "Pressing Connect Dhan is your agreement" in text
    # Changed by hand for TICKET-1333 (ruling 18773): no tick; pressing Connect is the consent.
    assert 'name="agree"' not in page.text


def test_a_connect_keeps_the_key_with_the_tokens_own_expiry_and_records_the_grant(client, engine):
    client.app.state.dhan_transport = FakeDhan(CLEAN_AS_API)
    him = _trader(client, engine)
    exp = datetime.now(UTC).replace(microsecond=0) + timedelta(hours=20)
    answer = _connect(him, token=made_up_token("1000000001", exp))
    # Changed by hand for TICKET-1336: the connect goes to step 3, the Syncing page, which runs
    # the first fetch and then goes home with ?connected=dhan (test_connect_sync.py).
    assert answer.status_code == 303 and answer.headers["location"] == "/connect/dhan/sync"
    row = _row(engine, RIKK)
    assert row is not None and row.key_expires_at == exp
    assert _broker_grants(engine, RIKK) == [(True, cs.BROKER_PULL.version)]


def test_pressing_connect_without_a_tick_grants_and_keeps(client, engine):
    """Changed by hand for TICKET-1333 (ruling 18773): there is no tick. A press with no grant
    field connects, and the broker-pull grant is recorded on the version in force."""
    client.app.state.dhan_transport = FakeDhan(CLEAN_AS_API)
    him = _trader(client, engine)
    answer = _connect(him)
    assert answer.status_code == 303
    assert _row(engine, RIKK) is not None
    assert _broker_grants(engine, RIKK) == [(True, cs.BROKER_PULL.version)]


def test_a_second_connect_records_no_second_grant(client, engine):
    client.app.state.dhan_transport = FakeDhan(CLEAN_AS_API)
    him = _trader(client, engine)
    _connect(him)
    him.post("/connect/dhan/disconnect", data={"csrf_token": token_for(him)})
    _connect(him)
    _connect(him)
    assert [g for g, _ in _broker_grants(engine, RIKK)] == [True, False, True]


# Changed by hand for the founder's ruling of 20 Dec 2026 (epic 1269, comment 18773): consent
# version 3 is reviewed, so a real account connects; the refusal now needs a draft text.
def test_a_real_account_connects_and_a_grant_is_recorded(client, engine):
    """A made-up token against a stubbed Dhan: no real call. The tick stays on this branch; #481
    replaces it with pressing Connect, and its merge settles that part of the ruling."""
    fake = FakeDhan(CLEAN_AS_API)
    client.app.state.dhan_transport = fake
    him = _trader(client, engine, real=True)
    page = him.get("/connect/dhan")
    assert 'action="/connect/dhan"' in page.text and rc.NOT_OPEN not in _text(page.text)
    answer = _connect(him)
    # Changed by hand on merging 1336: a connect goes on to step 3's Syncing page.
    assert answer.status_code == 303 and answer.headers["location"] == "/connect/dhan/sync"
    assert _row(engine, RIKK) is not None
    assert _broker_grants(engine, RIKK) == [(True, cs.BROKER_PULL.version)]
    assert all(call[0] == "GET" for call in fake.calls), "every call to Dhan only reads"


def test_a_real_account_cannot_connect_while_the_consent_is_a_draft(client, engine, monkeypatch):
    monkeypatch.setattr(cs, "BROKER_PULL", dataclasses.replace(cs.BROKER_PULL, reviewed=False))
    fake = FakeDhan()
    client.app.state.dhan_transport = fake
    him = _trader(client, engine, real=True)
    page = him.get("/connect/dhan")
    assert rc.NOT_OPEN in _text(page.text)
    assert 'action="/connect/dhan"' not in page.text
    answer = _connect(him)
    assert answer.status_code == 403 and rc.NOT_OPEN in _text(answer.text)
    assert _row(engine, RIKK) is None
    assert _broker_grants(engine, RIKK) == []
    assert fake.calls == []


def test_a_token_for_another_account_is_refused(client, engine):
    client.app.state.dhan_transport = FakeDhan()
    him = _trader(client, engine)
    answer = _connect(him, client_id="1000000002", token=made_up_token("1000000001"))
    assert answer.status_code == 400 and rc.OTHER_ACCOUNT in _text(answer.text)
    assert _row(engine, RIKK) is None
    assert _broker_grants(engine, RIKK) == [], "a refused press records no grant"


def test_a_token_dhan_rejects_is_not_kept(client, engine):
    client.app.state.dhan_transport = FakeDhan(
        status=401, error={"errorCode": "DH-901", "errorType": "Invalid_Authentication"}
    )
    him = _trader(client, engine)
    answer = _connect(him)
    assert answer.status_code == 400 and rc.REJECTED in _text(answer.text)
    assert _row(engine, RIKK) is None
    assert _broker_grants(engine, RIKK) == [], "a refused press records no grant"


def test_dhan_unreachable_keeps_nothing_and_says_so(client, engine):
    client.app.state.dhan_transport = FakeDhan(status=502, error={"errorCode": "DH-909"})
    him = _trader(client, engine)
    answer = _connect(him)
    assert answer.status_code == 503 and rc.UNREACHABLE in _text(answer.text)
    assert _row(engine, RIKK) is None
    assert _broker_grants(engine, RIKK) == [], "a refused press records no grant"


def test_a_token_that_has_already_ended_is_not_kept(client, engine):
    client.app.state.dhan_transport = FakeDhan()
    him = _trader(client, engine)
    answer = _connect(
        him, token=made_up_token("1000000001", datetime.now(UTC) - timedelta(minutes=5))
    )
    assert answer.status_code == 400 and rc.EXPIRED_ALREADY in _text(answer.text)
    assert _row(engine, RIKK) is None
    assert _broker_grants(engine, RIKK) == [], "a refused press records no grant"


# ---------- gate 3: connect again, in the words signed on 1186 ----------


def test_an_expired_key_lands_on_connect_again_in_the_signed_words(client, engine):
    client.app.state.dhan_transport = FakeDhan(CLEAN_AS_API)
    him = _trader(client, engine)
    _connect(him)
    with make_session(engine) as sess:
        row = sess.get(m.BrokerConnection, _row(engine, RIKK).id)
        row.key_expires_at = datetime.now(UTC) - timedelta(minutes=1)
        sess.commit()
    home = him.get("/", follow_redirects=False)
    assert home.status_code == 303 and home.headers["location"] == bf.RECONNECT
    again = him.get(home.headers["location"])
    text = _text(again.text)
    assert "Connect Dhan again" in text
    assert SIGNED_AGAIN in text
    assert rc.AGAIN_HOW in text
    assert rc.AGAIN == SIGNED_AGAIN
    assert _row(engine, RIKK).token_ciphertext == ""  # the key is gone (changed for TICKET-1337)


# ---------- gate 4: Disconnect is a button, and it says what it did ----------


def test_connected_shows_the_connection_and_a_disconnect_button(client, engine):
    client.app.state.dhan_transport = FakeDhan(CLEAN_AS_API)
    him = _trader(client, engine)
    _connect(him)
    page = him.get("/connect/dhan")
    text = _text(page.text)
    assert "Connected to Dhan" in text
    assert 'action="/connect/dhan/disconnect"' in page.text
    assert "Disconnect Dhan" in text


def test_disconnect_deletes_the_key_and_says_so(client, engine):
    client.app.state.dhan_transport = FakeDhan(CLEAN_AS_API)
    him = _trader(client, engine)
    _connect(him)
    answer = him.post("/connect/dhan/disconnect", data={"csrf_token": token_for(him)})
    assert answer.status_code == 200
    assert rc.DISCONNECTED in _text(answer.text)
    assert _row(engine, RIKK) is None
    assert [g for g, _ in _broker_grants(engine, RIKK)] == [True, False]


# ---------- negative space ----------


def test_the_token_is_never_on_a_page_or_in_the_log(client, engine, caplog):
    token = made_up_token("1000000001")
    client.app.state.dhan_transport = FakeDhan(CLEAN_AS_API)
    him = _trader(client, engine)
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


def test_another_traders_connection_is_not_his(engine):
    rikk = worlds.client_of(worlds.TWO_TRADERS, engine)
    rikk.app.state.dhan_transport = FakeDhan(CLEAN_AS_API)
    _connect(rikk)
    other = worlds.log_in(rikk.app, "other")
    page = other.get("/connect/dhan")
    assert "Connected to Dhan" not in _text(page.text)
    other.post("/connect/dhan/disconnect", data={"csrf_token": token_for(other)})
    assert _row(engine, RIKK) is not None


def test_the_page_offers_no_other_brokers_connection(client, engine):
    him = _trader(client, engine)
    page = him.get("/connect/dhan")
    actions = re.findall(r'action="([^"]+)"', page.text)
    assert actions and all(a.startswith("/connect/dhan") for a in actions)
    for other in ("Connect Zerodha", "Connect Upstox", "Connect Groww"):
        assert other not in page.text


def test_signed_out_goes_to_sign_in(client):
    client.cookies.clear()
    assert client.get("/connect/dhan", follow_redirects=False).headers["location"] == "/login"


# ---------- the words, typed from comment 18504 (D9-signed in 18505) ----------

# Changed by hand for TICKET-1333: INTRO, FOOTER and STEPS left this module for the Connect
# frame's registry. The footer's two sentences stay word for word (the card's read-only line and
# the panel's expiry footnote); the intro and the steps were re-worded for the frame, with the
# app named "PlusEV Scope" (ruling 18758), and are pinned in test_connect_frame.py.
SIGNED = {
    "AGAIN_HOW": "Make a new token on Dhan and paste it here.",
    "DISCONNECTED": "Disconnected. Scope deleted its copy of your Dhan key and will fetch nothing "
    "more. Your record and reports stay as they are.",
    "NOT_OPEN": "Connecting Dhan isn't open yet. Upload your tradebook in the meantime.",
    # Changed by hand for TICKET-1340: BAD_CLIENT_ID moved, word for word, into the Connect
    # registry's client-ID rule for Dhan; REJECTED and EXPIRED_ALREADY now name what to check
    # and link "generate a fresh token". All three are pinned in test_connect_checks.py, typed
    # from the D9 request on 1340.
    "NO_TOKEN": "Paste your Dhan access token.",
    "OTHER_ACCOUNT": "That token belongs to a different Dhan account from this Client ID.",
    "UNREACHABLE": "We couldn't reach Dhan just now, so nothing was kept. Try again in a minute.",
}


def test_the_page_words_are_the_signed_ones():
    for name, words in SIGNED.items():
        assert getattr(rc, name) == words, name


def test_the_page_shows_the_signed_headings(client, engine):
    text = _text(_trader(client, engine).get("/connect/dhan").text)
    # Changed by hand for TICKET-1333: the steps' heading is the frame's panel title.
    for heading in ("Connect Dhan", "How to connect Dhan"):
        assert heading in text


# ---------- the connect tab beside the upload tab ----------

TABS = 'aria-label="How to add your trades"'


# Changed by hand for 1334: the tabs say "Upload tradebook" and "Connect broker" (the ticket's
# words), and the Upload tab is /upload?broker=dhan&mode=upload, since the broker alone now opens
# Connect.


def test_dhans_upload_tab_has_a_connect_tab_beside_it(client, engine):
    page = _trader(client, engine).get("/upload?broker=dhan&mode=upload")
    assert TABS in page.text
    assert '<a class="broker-tabs__tab" href="/connect/dhan">Connect broker</a>' in page.text


def test_the_connect_page_has_the_upload_tab_and_opens_dhan_in_a_new_tab(client, engine):
    page = _trader(client, engine).get("/connect/dhan")
    # Changed by hand for TICKET-1333: the tabs read "Upload tradebook" / "Connect broker" (signed
    # on the step-1 ticket, comment 18764), and Upload asks for the upload tab by name, since a
    # bare ?broker= will open Connect once step 1's tabs land.
    assert (
        '<a class="broker-tabs__tab" href="/upload?broker=dhan&amp;mode=upload">Upload tradebook</a>'
    ) in page.text
    # Changed by hand on merging 1334: the Connect tab is the shared strip's link, marked current.
    assert (
        '<a class="broker-tabs__tab broker-tabs__tab--on" href="/connect/dhan" aria-current="page">'
        "Connect broker</a>"
    ) in page.text
    # Changed by hand for "Guide me" on the connect tab: Open Dhan goes to Dhan's API page,
    # where the token is made, not to Dhan Web's front page.
    # Changed by hand for TICKET-1333: the button sits in the frame's panel, as the upload
    # guide's does, so it carries the guide's class too.
    assert (
        '<a class="btn btn--secondary guide__open" href="https://web.dhan.co/index/profile" '
        'target="_blank" rel="noopener noreferrer">Open Dhan</a>'
    ) in page.text


def test_no_connect_tab_for_a_real_account_or_another_broker(client, engine, monkeypatch):
    """Changed by hand for TICKET-1276: Zerodha now has its connect tab too, so the broker with
    none is Upstox. Changed by hand for TICKET-1277: Upstox has its connect tab now too, so the
    broker with none is Kotak Securities."""
    # Changed by hand for 18773: a real account has the tab under the reviewed version 3; under a
    # draft it still has none.
    monkeypatch.setattr(cs, "BROKER_PULL", dataclasses.replace(cs.BROKER_PULL, reviewed=False))
    him = _trader(client, engine)
    assert TABS not in him.get("/upload?broker=kotak").text
    _trader(client, engine, real=True)
    assert TABS not in him.get("/upload?broker=dhan").text
    assert TABS not in him.get("/connect/dhan").text
