"""TICKET-1336: step 3, Sync & review, and step 2's Authorize card.

Gate 1: authorize -> callback -> syncing -> home for an OAuth broker (Zerodha's key, with a stub
OAuth broker in its place: no real broker is called); token -> syncing -> home for Dhan (a fake
Dhan); the today-only tradebook prompt for Zerodha and Groww only; each error page. Gate 2: the
step bar shows step 3 on these screens (step 2 on Authorize). Gate 3 is the D9 on the ticket: the
words below are typed from the D9 request comment on TICKET-1336, not read back from the module.

The sync runs as a background task of the Syncing page's response. The test client runs that
task before it hands the response back, so a page read right after shows where the run ended.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import select

from services.production.api import connect_guides
from services.production.db import models as m
from services.production.db.session import make_session
from tests.helpers import connect_sync as cs
from tests.helpers.dhan_fake import CLEAN_AS_API, FakeDhan, made_up_token
from tests.helpers.form_token import token_for
from tests.helpers.upload import upload

CLEAN = Path("data/fixtures/duplicates/clean.csv")

# ---------- the words, typed from the D9 request on the ticket ----------
SYNC_TITLE = "Syncing from Dhan"
SYNC_LEAD = (
    "Dhan sends each fill on its own. Scope pairs them into whole trades, entry to exit, and "
    "builds your review from those."
)
CHECKLIST = [
    "Checking read-only access",
    "Pulling your trades",
    "Pairing fills into trades",
    "Building your review",
]
LEAVE = "You can leave this page. The sync carries on, and your review is on Home when it's done."
AUTH_TITLE = "Sending you to Zerodha"
AUTH_LEAD = (
    "On Zerodha's own site you give Scope read-only access, and Zerodha sends you straight back "
    "here."
)
AUTH_PILL = "You sign in on Zerodha's own site. Scope never sees your password."
AUTH_WAIT = "Waiting for Zerodha…"
AUTH_RETRY = "Taking a while? Open Zerodha again"
OTHER_BROKER = "Use another broker"
PROMPT_TITLE = "Add your earlier {name} trades"
PROMPT_LEAD = (
    "{name} gives apps only the current day's trades. Your earlier days come from your {name} "
    "tradebook, and one upload is enough."
)
SAID_NO = (
    'Zerodha turned down the sign-in and answered "denied", so Scope has no access. Connect '
    "again; if Zerodha says no again, check your app's key and secret."
)
LOST = (
    "Scope couldn't match Zerodha's answer to a sign-in started here, so it kept no access. Open "
    "the Connect tab and connect again."
)
NO_TRADES = (
    "Dhan answered, but it had no trades for the days Scope asked about. If you have traded "
    "there, upload your Dhan tradebook instead."
)
NOT_PULLED = (
    "Scope couldn't bring in your trades from Dhan just now. Your connection and your record "
    "are as they were. Try again in a minute."
)


def _cy():
    assert cs.cy is not None, "step 3 exists (services/production/api/connect_sync.py)"
    return cs.cy


def _connect_dhan(him, token: str | None = None):
    data = {
        "csrf_token": token_for(him),
        "client_id": "1000000001",
        "token": token or made_up_token("1000000001"),
        "agree": "yes",
    }
    return him.post("/connect/dhan", data=data, follow_redirects=False)


def _status(him, key: str):
    return him.get(f"/connect/{key}/sync/status", headers={"HX-Request": "true"})


def _oauth(client, monkeypatch, key: str = "zerodha", **stub):
    """The stub OAuth broker under ``key``, its callback mounted on the test's app."""
    cy = _cy()
    monkeypatch.setitem(cy.FLOWS, key, cs.stub_flow(key, **stub))
    cs.mount_callback(client.app, key)
    return client


def _with_record(him):
    answer = upload(him, CLEAN)
    assert answer.status_code in (200, 303)
    return him


def _connection(engine) -> m.BrokerConnection | None:
    with make_session(engine) as sess:
        return sess.scalars(select(m.BrokerConnection)).first()


def _trips(engine) -> int:
    with make_session(engine) as sess:
        return len(sess.scalars(select(m.Trip.id)).all())


# ---------- gate 1: Dhan, token -> syncing -> home ----------


def test_a_dhan_connect_goes_to_the_syncing_page_on_step_3(client):
    client.app.state.dhan_transport = FakeDhan(CLEAN_AS_API)
    answer = _connect_dhan(client)
    assert answer.status_code == 303 and answer.headers["location"] == "/connect/dhan/sync"
    page = client.get("/connect/dhan/sync", follow_redirects=False)
    assert page.status_code == 200
    text = cs.said(page.text)
    assert cs.current_step(page.text).endswith("Sync & review")
    assert "Step 3 · Syncing" in text
    assert SYNC_TITLE in text and SYNC_LEAD in text and LEAVE in text
    assert [label for label, _ in cs.checklist(page.text)] == CHECKLIST
    assert "Dhan, your trades only" in text


def test_the_syncing_page_asks_htmx_for_its_status_and_refreshes_itself_without_a_script(client):
    client.app.state.dhan_transport = FakeDhan(CLEAN_AS_API)
    _connect_dhan(client)
    page = client.get("/connect/dhan/sync", follow_redirects=False)
    assert 'hx-get="/connect/dhan/sync/status"' in page.text
    assert 'hx-trigger="every 1s"' in page.text
    head = page.text.split("</head>", 1)[0]
    assert '<noscript><meta http-equiv="refresh" content="2"></noscript>' in head


def test_once_the_sync_is_over_the_status_sends_htmx_to_the_page_and_the_page_goes_home(client):
    client.app.state.dhan_transport = FakeDhan(CLEAN_AS_API)
    _connect_dhan(client)
    client.get("/connect/dhan/sync", follow_redirects=False)
    status = _status(client, "dhan")
    assert status.headers.get("HX-Redirect") == "/connect/dhan/sync"
    onward = client.get("/connect/dhan/sync", follow_redirects=False)
    assert onward.status_code == 303 and onward.headers["location"] == "/?connected=dhan"
    home = client.get("/?connected=dhan", follow_redirects=False)
    assert home.status_code == 200
    # Home says what the sync he watched brought (the note from 1279), though its own visit
    # fetch is too soon after the sync to call Dhan again.
    assert "trades fetched, all on" in cs.said(home.text)


def test_the_checklist_ticks_each_part_of_dhans_run_in_order(client, monkeypatch):
    cy = _cy()
    client.app.state.dhan_transport = FakeDhan(CLEAN_AS_API)
    heard: list[str] = []
    real = cy.FLOWS["dhan"]

    def watched(request, sess, trader, progress):
        def tell(part):
            heard.append(part)
            progress(part)

        return real.run(request, sess, trader, tell)

    monkeypatch.setitem(cy.FLOWS, "dhan", cy.Flow("dhan", watched, reconnect=real.reconnect))
    _connect_dhan(client)
    client.get("/connect/dhan/sync", follow_redirects=False)
    # Changed by hand for TICKET-1453: after each page of the history the run also says how many
    # fills have come so far (4 here, one page), before the part "pulled"; the parts stay in order.
    assert [p for p in heard if p in cs.bf.PARTS] == ["opened", "pulled", "paired", "built"]
    assert heard == ["opened", "pulling:4", "pulled", "paired", "built"]


def test_a_part_done_is_ticked_the_next_is_in_progress_and_the_rest_wait(client):
    cy = _cy()
    client.app.state.dhan_transport = FakeDhan(CLEAN_AS_API)
    _connect_dhan(client)
    # The run as the page sees it half way: two parts done, still going.
    with make_session(client.app.state.engine) as sess:
        trader = sess.scalars(select(m.Trader)).first()
        assert trader is not None
        client.app.state.connect_syncs[(trader.id, "dhan")] = cy.Sync(
            parts=["opened", "pulled"], started=True
        )
    card = _status(client, "dhan")
    assert card.status_code == 200 and "HX-Redirect" not in card.headers
    assert cs.checklist(card.text) == [
        ("Checking read-only access", "done"),
        ("Pulling your trades", "done"),
        ("Pairing fills into trades", "now"),
        ("Building your review", "waiting"),
    ]
    assert "in progress" in cs.said(card.text)


def test_he_can_leave_the_page_and_the_sync_still_finishes(client, engine):
    """LEAVE says the sync carries on: the page is opened once, never asked again, and his record
    is there when he opens home."""
    client.app.state.dhan_transport = FakeDhan(CLEAN_AS_API)
    _connect_dhan(client)
    assert _trips(engine) == 0
    client.get("/connect/dhan/sync", follow_redirects=False)
    assert _trips(engine) > 0
    home = client.get("/", follow_redirects=False)
    assert home.status_code == 200


def test_one_run_at_a_time_a_second_look_does_not_start_another(client):
    fake = FakeDhan(CLEAN_AS_API)
    client.app.state.dhan_transport = fake
    _connect_dhan(client)
    client.get("/connect/dhan/sync", follow_redirects=False)
    calls = len(fake.calls)
    client.get("/connect/dhan/sync", follow_redirects=False)
    _status(client, "dhan")
    assert len(fake.calls) == calls


def test_the_syncing_page_without_a_sync_begun_is_the_connect_tab(client):
    answer = client.get("/connect/dhan/sync", follow_redirects=False)
    assert answer.status_code == 303 and answer.headers["location"] == "/connect/dhan"


def test_a_record_that_needs_him_goes_to_what_we_read_not_home(client, monkeypatch):
    cy = _cy()
    client.app.state.dhan_transport = FakeDhan(CLEAN_AS_API)
    monkeypatch.setattr(cy, "landing_for", lambda sess, trader: "/imports/7")
    _connect_dhan(client)
    client.get("/connect/dhan/sync", follow_redirects=False)
    onward = client.get("/connect/dhan/sync", follow_redirects=False)
    assert onward.headers["location"] == "/imports/7"


# ---------- gate 1: an OAuth broker, authorize -> callback -> syncing -> home ----------


def test_the_authorize_card_is_step_2_and_takes_him_to_the_brokers_sign_in(client, monkeypatch):
    _oauth(client, monkeypatch)
    page = client.get("/connect/zerodha/authorize", follow_redirects=False)
    assert page.status_code == 200
    text = cs.said(page.text)
    assert cs.current_step(page.text).endswith("Add your trades")
    assert "Step 2 · Authorize" in text
    for words in (AUTH_TITLE, AUTH_LEAD, AUTH_PILL, AUTH_WAIT):
        assert words in text
    login = cs.login_url("zerodha")
    head = page.text.split("</head>", 1)[0]
    # It goes on by itself, script or not: a refresh outside <noscript>.
    assert f'<meta http-equiv="refresh" content="1;url={login.replace("&", "&amp;")}">' in head
    found = cs.links(page.text)
    assert found[AUTH_RETRY] == login
    assert found[OTHER_BROKER] == "/connect"


def test_authorize_callback_syncing_prompt_then_home_for_zerodha(client, monkeypatch):
    _with_record(client)
    _oauth(client, monkeypatch)
    client.get("/connect/zerodha/authorize")
    back = client.get(
        f"/connect/zerodha/callback?state={cs.STATE}&status=success", follow_redirects=False
    )
    assert back.status_code == 303 and back.headers["location"] == "/connect/zerodha/sync"
    syncing = client.get("/connect/zerodha/sync", follow_redirects=False)
    assert syncing.status_code == 200
    assert cs.current_step(syncing.text).endswith("Sync & review")
    assert "Syncing from Zerodha" in cs.said(syncing.text)
    assert _status(client, "zerodha").headers.get("HX-Redirect") == "/connect/zerodha/sync"
    onward = client.get("/connect/zerodha/sync", follow_redirects=False)
    assert onward.headers["location"] == "/connect/zerodha/synced"
    prompt = client.get("/connect/zerodha/synced", follow_redirects=False)
    assert prompt.status_code == 200
    text = cs.said(prompt.text)
    assert cs.current_step(prompt.text).endswith("Sync & review")
    assert PROMPT_TITLE.format(name="Zerodha") in text
    assert PROMPT_LEAD.format(name="Zerodha") in text
    found = cs.links(prompt.text)
    assert found["Upload tradebook"] == "/upload?broker=zerodha&mode=upload"
    assert found["Not now"] == "/?connected=zerodha"
    home = client.get(found["Not now"], follow_redirects=False)
    assert home.status_code == 200
    assert "trades fetched, all on" in cs.said(home.text)


def test_the_tradebook_prompt_is_shown_once(client, monkeypatch):
    _with_record(client)
    _oauth(client, monkeypatch)
    client.get(f"/connect/zerodha/callback?state={cs.STATE}&status=success")
    client.get("/connect/zerodha/synced")
    again = client.get(f"/connect/zerodha/callback?state={cs.STATE}&status=success")
    assert again.status_code == 200
    onward = client.get("/connect/zerodha/sync", follow_redirects=False)
    assert onward.headers["location"] == "/?connected=zerodha"


@pytest.mark.parametrize("key", ["zerodha", "groww"])
def test_the_prompt_is_for_brokers_that_give_only_the_days_trades(client, monkeypatch, key):
    _with_record(client)
    _oauth(client, monkeypatch, key=key, login=key == "zerodha")
    client.get(f"/connect/{key}/callback?state={cs.STATE}&status=success")
    onward = client.get(f"/connect/{key}/sync", follow_redirects=False)
    assert onward.headers["location"] == f"/connect/{key}/synced"


def test_a_broker_with_history_goes_straight_to_the_review(client, monkeypatch):
    _with_record(client)
    _oauth(client, monkeypatch, key="upstox")
    client.get(f"/connect/upstox/callback?state={cs.STATE}&status=success")
    onward = client.get("/connect/upstox/sync", follow_redirects=False)
    assert onward.headers["location"] == "/?connected=upstox"
    prompt = client.get("/connect/upstox/synced", follow_redirects=False)
    assert prompt.status_code == 303


def test_the_registry_marks_zerodha_and_groww_as_today_only():
    """Zerodha's Kite and Groww's Trade API give an app the current day's trades only (the
    epic's research, 18 Dec); Dhan's Trade History and Upstox's apps give history."""
    flags = {key: getattr(g, "today_only", None) for key, g in connect_guides.BY_BROKER.items()}
    # Changed by hand for 1351: Fyers joins the registry; its app reads only the day's trades
    # (1342's connect page: "Fyers lets an app read only today's trades").
    assert flags == {
        "zerodha": True,
        "dhan": False,
        "upstox": False,
        "groww": True,
        "fyers": True,
    }


def test_authorize_is_only_for_a_broker_he_signs_in_to(client):
    assert client.get("/connect/dhan/authorize").status_code == 404
    assert client.get("/connect/nobroker/sync").status_code == 404


# ---------- the errors, each with its next step, on step 3 ----------


def test_the_broker_said_no_with_its_status(client, monkeypatch):
    _oauth(client, monkeypatch)
    page = client.get(f"/connect/zerodha/callback?state={cs.STATE}&status=denied")
    assert page.status_code == 400
    text = cs.said(page.text)
    assert cs.current_step(page.text).endswith("Sync & review")
    assert "Zerodha said no" in text and SAID_NO in text
    found = cs.links(page.text)
    assert found["Connect Zerodha again"] == "/connect/zerodha"
    assert found[OTHER_BROKER] == "/connect"


def test_a_status_is_shown_as_words_never_as_markup(client, monkeypatch):
    _oauth(client, monkeypatch)
    page = client.get(
        f"/connect/zerodha/callback?state={cs.STATE}&status=%3Cscript%3Ex%3C/script%3E"
    )
    assert "<script>x</script>" not in page.text
    assert '"<script>x</script>"' in cs.said(page.text)


def test_a_sign_in_it_cannot_match_is_lost(client, monkeypatch):
    _oauth(client, monkeypatch)
    page = client.get("/connect/zerodha/callback?state=someone-elses&status=success")
    assert page.status_code == 400
    text = cs.said(page.text)
    assert cs.current_step(page.text).endswith("Sync & review")
    assert "This sign-in was lost" in text and LOST in text
    assert cs.links(page.text)["Connect Zerodha again"] == "/connect/zerodha"


def test_authorize_without_what_the_sign_in_needs_is_lost(client, monkeypatch):
    cy = _cy()
    flow = cs.stub_flow("zerodha")
    monkeypatch.setitem(
        cy.FLOWS,
        "zerodha",
        cy.Flow("zerodha", flow.run, reconnect=flow.reconnect, login_url=lambda r, s, t: None),
    )
    page = client.get("/connect/zerodha/authorize")
    assert "This sign-in was lost" in cs.said(page.text)


def test_the_broker_sent_no_trades(client):
    client.app.state.dhan_transport = FakeDhan([])
    _connect_dhan(client)
    client.get("/connect/dhan/sync", follow_redirects=False)
    page = client.get("/connect/dhan/sync", follow_redirects=False)
    assert page.status_code == 200
    text = cs.said(page.text)
    assert cs.current_step(page.text).endswith("Sync & review")
    assert "Dhan sent no trades" in text and NO_TRADES in text
    found = cs.links(page.text)
    assert found["Upload tradebook"] == "/upload?broker=dhan&mode=upload"
    assert found[OTHER_BROKER] == "/connect"


def test_no_trades_with_a_record_already_is_just_the_review(client):
    _with_record(client)
    client.app.state.dhan_transport = FakeDhan([])
    _connect_dhan(client)
    client.get("/connect/dhan/sync", follow_redirects=False)
    onward = client.get("/connect/dhan/sync", follow_redirects=False)
    assert onward.status_code == 303


def test_the_sync_could_not_pull_his_trades_and_try_again_works(client, engine):
    client.app.state.dhan_transport = FakeDhan(CLEAN_AS_API)
    _connect_dhan(client)
    # Dhan goes down between the connect and the sync.
    client.app.state.dhan_transport = FakeDhan(status=500, error={"errorCode": "DH-908"})
    client.get("/connect/dhan/sync", follow_redirects=False)
    page = client.get("/connect/dhan/sync", follow_redirects=False)
    text = cs.said(page.text)
    assert cs.current_step(page.text).endswith("Sync & review")
    assert "The sync couldn't pull your trades" in text and NOT_PULLED in text
    # What the sentence claims: the connection is kept, the record is as it was (none here).
    assert _connection(engine) is not None and _trips(engine) == 0
    assert "DhanUnavailable" not in page.text and "DH-908" not in page.text
    assert 'action="/connect/dhan/sync"' in page.text
    assert cs.links(page.text)["Upload tradebook"] == "/upload?broker=dhan&mode=upload"
    client.app.state.dhan_transport = FakeDhan(CLEAN_AS_API)
    again = client.post(
        "/connect/dhan/sync", data={"csrf_token": token_for(client)}, follow_redirects=False
    )
    assert again.status_code == 303 and again.headers["location"] == "/connect/dhan/sync"
    client.get("/connect/dhan/sync", follow_redirects=False)
    onward = client.get("/connect/dhan/sync", follow_redirects=False)
    assert onward.headers["location"] == "/?connected=dhan"


def test_a_key_dhan_turns_down_during_the_sync_asks_him_to_connect_again(client, engine):
    client.app.state.dhan_transport = FakeDhan(CLEAN_AS_API)
    _connect_dhan(client)
    client.app.state.dhan_transport = FakeDhan(status=401, error={"errorCode": "DH-901"})
    client.get("/connect/dhan/sync", follow_redirects=False)
    onward = client.get("/connect/dhan/sync", follow_redirects=False)
    assert onward.headers["location"] == "/connect/dhan?again=1"
    # Changed by hand on merging 1337: the key is deleted; the row stays, keyless, to remember
    # which account needs reconnecting.
    row = _connection(engine)
    assert row is None or row.token_ciphertext == ""


# ---------- what must never be on these pages ----------


def test_no_token_on_any_step_3_page(client):
    token = made_up_token("1000000001")
    client.app.state.dhan_transport = FakeDhan(CLEAN_AS_API)
    _connect_dhan(client, token=token)
    for answer in (client.get("/connect/dhan/sync"), _status(client, "dhan")):
        assert token not in answer.text


def test_signed_out_goes_to_log_in(client):
    client.cookies.clear()
    answer = client.get("/connect/dhan/sync", follow_redirects=False)
    assert answer.headers["location"] == "/login"
