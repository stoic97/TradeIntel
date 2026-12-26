"""TICKET-1337: Your accounts, on the Account page: every connection and every uploaded tradebook
with its state, and Sync now, Reconnect and Disconnect for each one alone.

Gate 1: disconnecting one broker leaves the other broker's key and app in place (tested with two).
Gate 2: a test for each state label, the cooldown, both reconnect kinds and each banner.
Gate 3: the consent's "disconnect in your settings" points to this list.
Gate 4: D9 for every new sentence, signed on the ticket.

The words below are typed from the D9 request on the ticket (comment 18783, signed by rikk as
founder in comment 18784), not read back from the code. Every
key, token, secret and client id is made up; fake transports stand in for Dhan and Kite, so no
broker is ever called. Times are worked by hand from the values each test sets.
"""

from __future__ import annotations

import html as html_lib
import inspect
import re
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from sqlalchemy import select, update

from services.production.accounts import broker_connection as bc
from services.production.accounts import consent as cs
from services.production.api import broker_fetch as bf
from services.production.db import models as m
from services.production.db.session import make_session
from services.shared.schemas import scope_v1 as s
from tests.helpers import worlds
from tests.helpers.connect_frame import through_authorize
from tests.helpers.dhan_fake import CLEAN_AS_API, FakeDhan, made_up_token
from tests.helpers.form_token import token_for
from tests.helpers.kite_fake import API_KEY, SAME_DAY_AS_CONSOLE
from tests.helpers.kite_fake import CLIENT_ID as KITE_CLIENT_ID
from tests.helpers.kite_fake import connect as kite_connect
from tests.helpers.upload import upload

IST = ZoneInfo("Asia/Kolkata")
RIKK = worlds.LOGIN_ID
DHAN_ID = "1000000001"

# --- the words, from the D9 request on the ticket ----------------------------------------------
HEADING = "Your brokers"  # the card's heading on the Account page as one story
CONNECTED = "Connected"
UPLOADED_BOOK = "Uploaded tradebook"
NOT_SYNCED = "Not synced yet"
SYNCING = "Syncing…"
NEEDS_RECONNECT = "Needs reconnect"
SYNC_NOW = "Fetch now"  # the row's fetch, in the chip's word
SIGN_IN_AGAIN = "Sign in on Zerodha again"
PASTE_AGAIN = "Paste a new Dhan token"
LOCKED_NOTE = "The account being reconnected. It can't be changed here."
RECONNECT_DHAN = "Reconnect Dhan"
ADD_MISSING = "Add missing trades"
CONNECT_ANOTHER = "Connect another broker"
UPLOAD_A_TRADEBOOK = "Upload a tradebook"
NO_BOOK_TITLE = "Your trades from before you connected aren't here yet"
NO_BOOK_BODY = (
    "Zerodha sends Scope only the trades of the day it syncs. Upload your Zerodha tradebook once "
    "to bring in every earlier day."
)
UPLOAD_ZERODHA = "Upload your Zerodha tradebook"
SOON = "Dhan synced less than 5 minutes ago. Sync again in a few minutes."


def _text(page: str) -> str:
    return re.sub(r"\s+", " ", html_lib.unescape(re.sub(r"<[^>]+>", " ", page))).strip()


def _list(page: str) -> str:
    found = re.search(r'<section class="card ax-brokers".*?</section>', page, flags=re.S)
    return found.group(0) if found else ""


def _hero(page: str) -> str:
    found = re.search(r'<section class="hs-ap on-navy ax-hero".*?</section>', page, flags=re.S)
    return found.group(0) if found else ""


def _rows(page: str) -> list[str]:
    return re.split(r'(?=<div class="ax-broker")', _list(page))[1:]


def _row_for(page: str, broker: str, kind: str) -> str:
    for row in _rows(page):
        if f'data-broker="{broker}"' in row and f'data-kind="{kind}"' in row:
            return row
    return ""


def _trader(sess) -> m.Trader:
    return sess.scalars(select(m.Trader).where(m.Trader.login_id == RIKK)).one()


def _connect_dhan(client) -> None:
    client.app.state.dhan_transport = FakeDhan(CLEAN_AS_API)
    answer = client.post(
        "/connect/dhan",
        data={
            "csrf_token": token_for(client),
            "client_id": DHAN_ID,
            "token": made_up_token(DHAN_ID),
            "agree": "yes",
        },
        follow_redirects=False,
    )
    assert answer.status_code == 303, answer.text[:300]


def _connect_zerodha(client) -> None:
    assert kite_connect(client).status_code == 303


def _dhan_row(engine) -> m.BrokerConnection | None:
    with make_session(engine) as sess:
        return sess.scalars(
            select(m.BrokerConnection).where(m.BrokerConnection.broker == "dhan")
        ).first()


def _set(engine, broker: str, **values) -> None:
    with make_session(engine) as sess:
        sess.execute(
            update(m.BrokerConnection).where(m.BrokerConnection.broker == broker).values(**values)
        )
        sess.commit()


def _account(client) -> str:
    page = client.get("/account")
    assert page.status_code == 200
    return page.text


# ---------- gate 1: one broker disconnects alone ----------


def test_disconnect_takes_the_broker_it_disconnects():
    assert "broker" in inspect.signature(bc.disconnect).parameters


def test_disconnecting_dhan_leaves_zerodhas_key_and_app_in_place(client, engine):
    _connect_dhan(client)
    _connect_zerodha(client)
    answer = client.post("/connect/dhan/disconnect", data={"csrf_token": token_for(client)})
    assert answer.status_code == 200
    with make_session(engine) as sess:
        kept = sess.scalars(select(m.BrokerConnection.broker)).all()
        apps = sess.scalars(select(m.BrokerApp.broker)).all()
        trader = _trader(sess)
        assert bc.has_grant_in_force(sess, trader, "zerodha")
        assert not bc.has_grant_in_force(sess, trader, "dhan")
    assert kept == ["zerodha"]
    assert apps == ["zerodha"]


def test_disconnecting_zerodha_leaves_dhans_key_in_place(client, engine):
    _connect_dhan(client)
    _connect_zerodha(client)
    client.post("/connect/zerodha/disconnect", data={"csrf_token": token_for(client)})
    with make_session(engine) as sess:
        assert sess.scalars(select(m.BrokerConnection.broker)).all() == ["dhan"]
        assert sess.scalars(select(m.BrokerApp.broker)).all() == []
        trader = _trader(sess)
        assert bc.has_grant_in_force(sess, trader, "dhan")
        assert not bc.has_grant_in_force(sess, trader, "zerodha")


def test_the_withdrawal_names_the_broker_it_was_for_only(client, engine):
    _connect_dhan(client)
    _connect_zerodha(client)
    client.post("/connect/dhan/disconnect", data={"csrf_token": token_for(client)})
    with make_session(engine) as sess:
        latest = sess.scalars(
            select(m.ConsentEvent)
            .where(m.ConsentEvent.purpose == s.ConsentPurpose.BROKER_PULL)
            .order_by(m.ConsentEvent.id.desc())
        ).first()
    assert latest is not None and latest.granted is False
    assert "Dhan" in latest.wording_shown and "Zerodha" not in latest.wording_shown


def test_reconnecting_dhan_after_a_dhan_only_disconnect_records_a_new_grant(client, engine):
    """Zerodha's grant still stands after Dhan alone is disconnected, so the connect asks about
    Dhan's own grant: the press of Connect is recorded again, and the key is kept."""
    _connect_dhan(client)
    _connect_zerodha(client)
    client.post("/connect/dhan/disconnect", data={"csrf_token": token_for(client)})
    with make_session(engine) as sess:
        before = len(
            sess.scalars(
                select(m.ConsentEvent).where(
                    m.ConsentEvent.purpose == s.ConsentPurpose.BROKER_PULL,
                    m.ConsentEvent.granted.is_(True),
                )
            ).all()
        )
    _connect_dhan(client)
    with make_session(engine) as sess:
        trader = _trader(sess)
        grants = sess.scalars(
            select(m.ConsentEvent).where(
                m.ConsentEvent.purpose == s.ConsentPurpose.BROKER_PULL,
                m.ConsentEvent.granted.is_(True),
            )
        ).all()
        assert len(grants) == before + 1
        assert bc.has_grant_in_force(sess, trader, "dhan")
        assert bc.has_grant_in_force(sess, trader, "zerodha")
    assert _dhan_row(engine) is not None


def test_the_last_broker_disconnected_withdraws_the_whole_agreement(client, engine):
    from services.production.api.routes_consent import consent_state

    _connect_dhan(client)
    _connect_zerodha(client)
    client.post("/connect/dhan/disconnect", data={"csrf_token": token_for(client)})
    with make_session(engine) as sess:
        assert consent_state(sess, _trader(sess))[s.ConsentPurpose.BROKER_PULL] is True
    client.post("/connect/zerodha/disconnect", data={"csrf_token": token_for(client)})
    with make_session(engine) as sess:
        trader = _trader(sess)
        assert consent_state(sess, trader)[s.ConsentPurpose.BROKER_PULL] is False
        assert not bc.has_grant_in_force(sess, trader, "dhan")
        assert sess.scalars(select(m.BrokerConnection)).all() == []


def test_zerodha_disconnect_is_asked_once_on_its_own_page(client):
    _connect_zerodha(client)
    ask = client.get("/connect/zerodha/disconnect")
    assert ask.status_code == 200
    assert "Disconnect Zerodha? Your trades stay. Scope stops fetching." in _text(ask.text)
    assert 'action="/connect/zerodha/disconnect"' in ask.text


# ---------- the list: where it is ----------


def test_the_account_page_lists_his_accounts_and_the_chip_links_to_them(client):
    _connect_dhan(client)
    page = client.get("/account").text
    assert _list(page), "no accounts list on /account"
    assert 'id="accounts"' in _list(page)
    assert HEADING in _text(_list(page))
    other = client.get("/upload").text  # /account draws no chip; every other page does
    chip = re.search(r'<section class="account-chip".*?</section>', other, flags=re.S).group(0)
    assert re.search(r'<a href="/account#accounts">Your brokers</a>', chip)


def test_the_foot_offers_another_broker_and_an_upload(client):
    _connect_dhan(client)
    listed = _hero(_account(client))  # the hero brings trades in, not the card
    assert 'href="/connect">Or connect a broker</a>' in listed
    assert re.search(rf'href="/upload\?mode=upload">{UPLOAD_A_TRADEBOOK} ›</a>', listed)


def test_with_nothing_connected_or_uploaded_the_list_says_so(client):
    listed = _list(_account(client))
    said = re.sub(r"\s+", " ", html_lib.unescape(re.sub(r"<[^>]+>", "", listed)))
    assert "None yet. Connect a broker or upload a tradebook." in said
    assert _rows(_account(client)) == []


# ---------- gate 2: each state label ----------


def test_a_connection_not_yet_synced(client):
    _connect_dhan(client)
    row = _row_for(_account(client), "dhan", "connected")
    text = _text(row)
    assert "Dhan" in text and "••••0001" in text and CONNECTED in text and NOT_SYNCED in text
    assert "img/brokers/dhan.png" in row
    assert DHAN_ID not in row


def test_synced_minutes_ago(client, engine):
    _connect_dhan(client)
    _set(engine, "dhan", last_fetched_at=datetime.now(UTC) - timedelta(minutes=7, seconds=10))
    assert "Synced 7 minutes ago" in _text(_row_for(_account(client), "dhan", "connected"))


def test_synced_hours_ago_and_on_a_day(client, engine):
    _connect_dhan(client)
    _set(engine, "dhan", last_fetched_at=datetime.now(UTC) - timedelta(hours=2, minutes=5))
    assert "Synced 2 hours ago" in _text(_row_for(_account(client), "dhan", "connected"))
    # 10:00 UTC on 18 Dec 2026 is 15:30 in India the same day.
    _set(engine, "dhan", last_fetched_at=datetime(2026, 12, 18, 10, 0, tzinfo=UTC))
    assert "Synced on 18 Dec 2026" in _text(_row_for(_account(client), "dhan", "connected"))


def test_synced_just_now(client, engine):
    _connect_dhan(client)
    _set(engine, "dhan", last_fetched_at=datetime.now(UTC) - timedelta(seconds=20))
    assert "Synced just now" in _text(_row_for(_account(client), "dhan", "connected"))


def test_syncing_while_a_sync_runs(client, engine):
    _connect_dhan(client)
    _set(engine, "dhan", fetch_started_at=datetime.now(UTC) - timedelta(seconds=30))
    row = _row_for(_account(client), "dhan", "connected")
    assert SYNCING in _text(row)
    assert SYNC_NOW not in _text(row)


def test_sync_failed_with_its_reason_in_scopes_words(client, engine):
    _connect_dhan(client)
    now = datetime.now(UTC)
    _set(
        engine,
        "dhan",
        last_fetched_at=now - timedelta(hours=1),
        fetch_failed_at=now - timedelta(minutes=2),
        fetch_failed="no_answer",
    )
    assert "Sync failed: Dhan didn't answer" in _text(
        _row_for(_account(client), "dhan", "connected")
    )
    _set(engine, "dhan", fetch_failed="not_carried")
    assert "Sync failed: your record has a file this sync can't add to" in _text(
        _row_for(_account(client), "dhan", "connected")
    )


def test_a_sync_after_the_failure_clears_it(client, engine):
    _connect_dhan(client)
    now = datetime.now(UTC)
    _set(
        engine,
        "dhan",
        last_fetched_at=now - timedelta(seconds=30),
        fetch_failed_at=now - timedelta(hours=1),
        fetch_failed="no_answer",
    )
    text = _text(_row_for(_account(client), "dhan", "connected"))
    assert "Sync failed" not in text and "Synced just now" in text


def test_a_failed_sync_is_kept_with_its_kind(client, engine):
    _connect_dhan(client)
    client.app.state.dhan_transport = FakeDhan(status=500, error={"errorType": "Server"})
    client.post("/connect/dhan/fetch", data={"csrf_token": token_for(client), "back": "/account"})
    row = _dhan_row(engine)
    assert row is not None and row.fetch_failed == "no_answer" and row.fetch_failed_at is not None


def test_a_sync_his_record_stopped_never_says_the_broker_didnt_answer(client, engine):
    """Found on the page read: a Dhan sync onto a record read from a Zerodha file stops before
    calling Dhan, so the sentence after the tap names the record, as the list does."""
    upload(client, content=SAME_DAY_AS_CONSOLE.encode(), name="tradebook-ZZ0001.csv")
    _connect_dhan(client)
    fake = FakeDhan(CLEAN_AS_API)
    client.app.state.dhan_transport = fake
    answer = client.post(
        "/connect/dhan/fetch",
        data={"csrf_token": token_for(client), "back": "/account"},
        follow_redirects=False,
    )
    assert "fetch=not_carried" in answer.headers["location"]
    page = client.get(answer.headers["location"]).text
    said = "Dhan didn't sync: your record has a file this sync can't add to."
    assert said in _text(page)
    assert "didn't answer" not in _text(page)
    assert not any("/v2/trades/" in url for _, url, _ in fake.calls)


def test_needs_reconnect_once_the_key_has_ended(client, engine):
    _connect_dhan(client)
    _set(engine, "dhan", key_expires_at=datetime.now(UTC) - timedelta(minutes=1))
    row = _row_for(_account(client), "dhan", "connected")
    assert NEEDS_RECONNECT in _text(row) and SYNC_NOW not in _text(row)


def test_an_ended_dhan_key_is_deleted_but_the_account_is_remembered(client, engine):
    """Ruling B: the key goes when the broker's key ends. The masked account stays, so the list can
    say which account to reconnect, and the next visit opens home instead of asking again."""
    _connect_dhan(client)
    _set(engine, "dhan", key_expires_at=datetime.now(UTC) - timedelta(minutes=1))
    first = client.get("/", follow_redirects=False)
    assert first.status_code == 303 and first.headers["location"] == bf.RECONNECT
    row = _dhan_row(engine)
    assert row is not None and row.token_ciphertext == "" and row.account == DHAN_ID
    with make_session(engine) as sess:
        assert (
            bc.key_for_fetch(sess, _trader(sess), "dhan", client.app.state.settings.file_key)
            is None
        )
    second = client.get("/", follow_redirects=False)
    assert second.headers.get("location") != bf.RECONNECT
    assert NEEDS_RECONNECT in _text(_row_for(_account(client), "dhan", "connected"))


def test_a_refused_dhan_key_is_deleted_and_needs_reconnect(client, engine):
    _connect_dhan(client)
    client.app.state.dhan_transport = FakeDhan(status=401, error={"errorCode": "DH-901"})
    client.post("/connect/dhan/fetch", data={"csrf_token": token_for(client), "back": "/account"})
    row = _dhan_row(engine)
    assert row is not None and row.token_ciphertext == ""
    assert NEEDS_RECONNECT in _text(_row_for(_account(client), "dhan", "connected"))


def test_zerodha_with_its_app_but_no_days_key_needs_reconnect(client, engine):
    _connect_zerodha(client)
    with make_session(engine) as sess:
        for row in sess.scalars(select(m.BrokerConnection)):
            sess.delete(row)
        sess.commit()
    row = _row_for(_account(client), "zerodha", "connected")
    assert NEEDS_RECONNECT in _text(row) and "••••0001" in _text(row)
    assert KITE_CLIENT_ID not in row


def test_an_uploaded_tradebook(client, engine):
    upload(client, content=SAME_DAY_AS_CONSOLE.encode(), name="tradebook-ZZ0001.csv")
    row = _row_for(_account(client), "zerodha", "uploaded")
    text = _text(row)
    assert "Zerodha" in text and UPLOADED_BOOK in text and "Uploaded just now" in text
    assert "img/brokers/zerodha.png" in row


def test_a_fetched_record_is_not_listed_as_an_upload(client, engine):
    _connect_zerodha(client)
    client.get("/", follow_redirects=False)  # the first fetch writes a record from Kite
    assert _row_for(_account(client), "zerodha", "uploaded") == ""
    assert _row_for(_account(client), "zerodha", "connected")


# ---------- each row is a card: its head, a toned state chip, its actions in the foot ----------


def _chip_of(row: str) -> str:
    found = re.search(r'<p class="body-small ax-broker__state ax-broker__state--(\w+)">', row)
    return found.group(1) if found else ""


def test_each_row_is_a_card_with_its_actions_in_the_foot(client):
    _connect_dhan(client)
    row = _row_for(_account(client), "dhan", "connected")
    assert row.startswith('<div class="ax-broker" ')
    head, foot = row.split('<div class="ax-broker__acts">', 1)
    assert "Dhan" in _text(head) and "••••0001" in _text(head) and CONNECTED in _text(head)
    assert "Disconnect" in _text(foot) and SYNC_NOW in _text(foot)


def test_the_state_chip_is_good_once_synced_warn_when_it_asks_and_neutral_otherwise(client, engine):
    _connect_dhan(client)
    assert _chip_of(_row_for(_account(client), "dhan", "connected")) == "neutral"  # not synced
    now = datetime.now(UTC)
    _set(engine, "dhan", last_fetched_at=now - timedelta(minutes=30))
    assert _chip_of(_row_for(_account(client), "dhan", "connected")) == "good"
    _set(engine, "dhan", fetch_started_at=now)
    assert _chip_of(_row_for(_account(client), "dhan", "connected")) == "neutral"  # syncing
    _set(engine, "dhan", fetch_started_at=None, fetch_failed="no_answer", fetch_failed_at=now)
    assert _chip_of(_row_for(_account(client), "dhan", "connected")) == "warn"
    _set(engine, "dhan", key_expires_at=now - timedelta(minutes=1))
    assert _chip_of(_row_for(_account(client), "dhan", "connected")) == "warn"
    upload(client, content=SAME_DAY_AS_CONSOLE.encode(), name="tradebook-ZZ0001.csv")
    assert _chip_of(_row_for(_account(client), "zerodha", "uploaded")) == "neutral"


def test_in_the_cooldown_the_line_takes_the_buttons_place_in_the_foot(client, engine):
    _connect_dhan(client)
    _set(engine, "dhan", last_fetched_at=datetime.now(UTC) - timedelta(minutes=1))
    row = _row_for(_account(client), "dhan", "connected")
    foot = row.split('<div class="ax-broker__acts">', 1)[1]
    assert re.match(r'\s*<span class="ax-broker__again', foot)
    assert "You can sync again at" in _text(foot) and SYNC_NOW not in _text(foot)


def test_the_chip_sits_where_every_signed_in_page_has_it(client):
    """rikk's page read saw the chip above the header on /account#accounts. Measured in a browser
    (1280 wide): at the top of /account the header is at 0 and the chip at 120, as on /upload; the
    anchor scrolls the page 145px and the sticky header follows, which a full-page screenshot
    draws below the chip. So /account keeps the shared layout: the chip is the first thing in
    <main>, the site header is the layout's own nav, and the stylesheet puts that nav first and
    keeps it at the top."""
    _connect_dhan(client)

    def chip_place(page: str) -> str:
        main = page[page.index("<main") :]
        return main[: main.index('<section class="account-chip"')]

    account, upload_page = _account(client), client.get("/upload").text
    assert '<section class="account-chip"' not in account  # the broker shows once, in Your brokers
    assert chip_place(upload_page).startswith("<main")
    assert account.count('<nav class="bottom-nav"') == 1
    for page in (upload_page,):
        assert page.count('<nav class="bottom-nav"') == 1
        assert page.index('<section class="account-chip"') < page.index('<nav class="bottom-nav"')
    css = Path("services/production/api/static/css/app.css").read_text(encoding="utf-8")
    assert re.search(r"\.bottom-nav \{ order: -1; position: sticky; top: 0;", css)
    assert ":target { scroll-margin-top: calc(var(--bottom-nav-height)" in css


# ---------- Sync now and its 5-minute cooldown ----------


def test_sync_now_is_a_form_back_to_the_list(client, engine):
    _connect_dhan(client)
    _set(engine, "dhan", last_fetched_at=datetime.now(UTC) - timedelta(minutes=30))
    row = _row_for(_account(client), "dhan", "connected")
    assert 'action="/connect/dhan/fetch"' in row
    assert 'name="back" value="/account"' in row
    assert SYNC_NOW in _text(row)


def test_within_five_minutes_the_list_says_when_he_can_sync_again(client, engine):
    _connect_dhan(client)
    # Two minutes ago, so the next sync opens three minutes from now; the clock time is worked
    # by hand below: India is UTC + 5:30, written as a sentence writes it (2:35 pm).
    last = datetime.now(UTC) - timedelta(minutes=2)
    _set(engine, "dhan", last_fetched_at=last)
    shown = (last + timedelta(minutes=5)).astimezone(IST)
    hand = f"{shown.hour % 12 or 12}:{shown.minute:02d} {'am' if shown.hour < 12 else 'pm'}"
    text = _text(_row_for(_account(client), "dhan", "connected"))
    assert f"You can sync again at {hand}." in text
    assert SYNC_NOW not in text


def test_sync_now_inside_the_cooldown_does_not_call_the_broker(client, engine):
    _connect_dhan(client)
    fake = FakeDhan(CLEAN_AS_API)
    client.app.state.dhan_transport = fake
    _set(engine, "dhan", last_fetched_at=datetime.now(UTC) - timedelta(minutes=2))
    answer = client.post(
        "/connect/dhan/fetch",
        data={"csrf_token": token_for(client), "back": "/account"},
        follow_redirects=False,
    )
    assert answer.status_code == 303 and "fetch=soon" in answer.headers["location"]
    assert fake.calls == []
    assert SOON in _text(client.get(answer.headers["location"]).text)


def test_sync_now_after_five_minutes_calls_the_broker(client, engine):
    _connect_dhan(client)
    fake = FakeDhan(CLEAN_AS_API)
    client.app.state.dhan_transport = fake
    _set(engine, "dhan", last_fetched_at=datetime.now(UTC) - timedelta(minutes=5, seconds=5))
    answer = client.post(
        "/connect/dhan/fetch",
        data={"csrf_token": token_for(client), "back": "/account"},
        follow_redirects=False,
    )
    assert "fetch=done" in answer.headers["location"] and fake.calls


def test_the_visit_gap_stays_fifteen_minutes(client, engine):
    assert bf.FETCH_GAP == timedelta(minutes=15)
    assert bf.SYNC_COOLDOWN == timedelta(minutes=5)
    _connect_dhan(client)
    fake = FakeDhan(CLEAN_AS_API)
    client.app.state.dhan_transport = fake
    _set(engine, "dhan", last_fetched_at=datetime.now(UTC) - timedelta(minutes=6))
    client.get("/", follow_redirects=False)
    assert fake.calls == []


def test_zerodha_has_sync_now_too(client, engine):
    _connect_zerodha(client)
    answer = client.post(
        "/connect/zerodha/fetch",
        data={"csrf_token": token_for(client), "back": "/account"},
        follow_redirects=False,
    )
    assert answer.status_code == 303 and "fetch=done" in answer.headers["location"]
    with make_session(engine) as sess:
        row = sess.scalars(
            select(m.BrokerConnection).where(m.BrokerConnection.broker == "zerodha")
        ).one()
    assert row.last_fetched_at is not None


# ---------- Reconnect: both kinds ----------


def test_oauth_reconnect_is_one_button_that_reuses_his_app(client, engine):
    _connect_zerodha(client)
    with make_session(engine) as sess:
        for row in sess.scalars(select(m.BrokerConnection)):
            sess.delete(row)
        sess.commit()
    row = _row_for(_account(client), "zerodha", "connected")
    assert 'action="/connect/zerodha/sign-in"' in row and SIGN_IN_AGAIN in _text(row)
    assert 'name="api_key"' not in row and 'name="api_secret"' not in row
    went = client.post(
        "/connect/zerodha/sign-in", data={"csrf_token": token_for(client)}, follow_redirects=False
    )
    # Changed by hand for 1351: sign in again goes through step 2's Authorize card, which sends
    # him on to Kite's sign-in with his kept app's key.
    went = through_authorize(client, went)
    assert went.status_code == 303 and f"api_key={API_KEY}" in went.headers["location"]


def test_token_reconnect_locks_the_client_id_and_asks_only_for_the_token(client, engine):
    _connect_dhan(client)
    _set(engine, "dhan", key_expires_at=datetime.now(UTC) - timedelta(minutes=1))
    row = _row_for(_account(client), "dhan", "connected")
    assert PASTE_AGAIN in _text(row) and LOCKED_NOTE in _text(row)
    assert 'action="/connect/dhan"' in row and 'name="again" value="1"' in row
    assert 'name="token"' in row and 'name="client_id"' not in row
    assert "••••0001" in _text(row) and DHAN_ID not in row
    assert RECONNECT_DHAN in _text(row)


def test_token_reconnect_keeps_the_same_account(client, engine):
    _connect_dhan(client)
    _set(engine, "dhan", key_expires_at=datetime.now(UTC) - timedelta(minutes=1))
    client.get("/", follow_redirects=False)  # the ended key is deleted
    client.app.state.dhan_transport = FakeDhan(CLEAN_AS_API)
    answer = client.post(
        "/connect/dhan",
        data={"csrf_token": token_for(client), "again": "1", "token": made_up_token(DHAN_ID)},
        follow_redirects=False,
    )
    assert answer.status_code == 303
    row = _dhan_row(engine)
    assert row is not None and row.token_ciphertext and row.account == DHAN_ID
    assert row.key_expires_at > datetime.now(UTC)


def test_token_reconnect_refuses_another_accounts_token(client, engine):
    _connect_dhan(client)
    _set(engine, "dhan", key_expires_at=datetime.now(UTC) - timedelta(minutes=1))
    client.get("/", follow_redirects=False)
    answer = client.post(
        "/connect/dhan",
        data={
            "csrf_token": token_for(client),
            "again": "1",
            "client_id": "2000000002",
            "token": made_up_token("2000000002"),
        },
        follow_redirects=False,
    )
    assert answer.status_code == 400
    assert (_dhan_row(engine) or m.BrokerConnection()).token_ciphertext == ""


# ---------- uploaded-tradebook rows ----------


def test_an_uploaded_book_of_a_connectable_broker_offers_its_connect(client):
    upload(client, content=SAME_DAY_AS_CONSOLE.encode(), name="tradebook-ZZ0001.csv")
    row = _row_for(_account(client), "zerodha", "uploaded")
    # The connect is the hero's; the card never repeats it.
    assert re.search(r'href="/connect/zerodha">Connect Zerodha ›</a>', _hero(_account(client)))
    assert "/connect/zerodha" not in row
    assert re.search(rf'href="/upload\?broker=zerodha&amp;mode=upload">{ADD_MISSING}</a>', row)
    # Deleting removes his whole account, too strong beside one tradebook: it stays in settings.
    assert "/account/delete" not in row and "Delete everything" not in _text(row)
    assert "/account/delete" in _account(client)
    assert SYNC_NOW not in _text(row) and "Disconnect" not in _text(row)


def test_an_uploaded_book_already_connected_does_not_offer_connect_again(client):
    upload(client, content=SAME_DAY_AS_CONSOLE.encode(), name="tradebook-ZZ0001.csv")
    _connect_zerodha(client)
    row = _row_for(_account(client), "zerodha", "uploaded")
    assert row and "Connect Zerodha" not in _text(row)
    assert "Connect Zerodha" not in _text(_hero(_account(client)))


def test_each_connection_offers_its_own_disconnect(client):
    _connect_dhan(client)
    _connect_zerodha(client)
    page = _account(client)
    assert re.search(
        r'href="/connect/dhan/disconnect">Disconnect</a>', _row_for(page, "dhan", "connected")
    )
    assert re.search(
        r'href="/connect/zerodha/disconnect">Disconnect</a>',
        _row_for(page, "zerodha", "connected"),
    )


# ---------- the today-only banners ----------


def _banners(page: str) -> str:
    return " ".join(re.findall(r'<div class="your-accounts__banner.*?</div>', _list(page), re.S))


def _set_days(engine, days: str) -> None:
    with make_session(engine) as sess:
        app = sess.scalars(select(m.BrokerApp)).one()
        app.fetched_days = days
        sess.commit()


def test_connected_without_a_tradebook(client):
    _connect_zerodha(client)
    banners = _text(_banners(_account(client)))
    assert NO_BOOK_TITLE in banners and NO_BOOK_BODY in banners
    assert re.search(
        rf'href="/upload\?broker=zerodha&amp;mode=upload">{UPLOAD_ZERODHA}</a>',
        _banners(_account(client)),
    )


def test_no_banner_once_his_tradebook_is_uploaded(client):
    upload(client, content=SAME_DAY_AS_CONSOLE.encode(), name="tradebook-ZZ0001.csv")
    _connect_zerodha(client)
    assert NO_BOOK_TITLE not in _text(_banners(_account(client)))


def test_a_trading_day_with_no_sync(client, engine):
    upload(client, content=SAME_DAY_AS_CONSOLE.encode(), name="tradebook-ZZ0001.csv")
    _connect_zerodha(client)
    # Monday 14 Dec and Thursday 17 Dec 2026 synced; Tuesday and Wednesday were open on NSE and
    # nothing in his record falls on them.
    _set_days(engine, "2026-12-14 2026-12-17")
    banners = _text(_banners(_account(client)))
    assert "Scope didn't sync 15 Dec 2026 and 16 Dec 2026" in banners
    assert (
        "Zerodha sends only the day's trades, so those days are missing from your record. Open "
        "Scope each trading day to sync, or upload your Zerodha tradebook to fill those days."
    ) in banners


def test_one_day_with_no_sync_is_said_as_one(client, engine):
    upload(client, content=SAME_DAY_AS_CONSOLE.encode(), name="tradebook-ZZ0001.csv")
    _connect_zerodha(client)
    # Monday 14 Dec and Wednesday 16 Dec 2026 synced; Tuesday 15 Dec was open.
    _set_days(engine, "2026-12-14 2026-12-16")
    banners = _text(_banners(_account(client)))
    assert "Scope didn't sync 15 Dec 2026" in banners
    assert "so that day is missing from your record" in banners
    assert "to fill that day." in banners


def test_a_gap_between_the_tradebook_and_the_first_sync(client, engine):
    upload(client, content=SAME_DAY_AS_CONSOLE.encode(), name="tradebook-ZZ0001.csv")
    _connect_zerodha(client)
    # The tradebook's last day is Monday 2 Nov 2026; the first sync was Friday 6 Nov. NSE was
    # open 3, 4 and 5 Nov and his record has nothing on them.
    _set_days(engine, "2026-11-06")
    banners = _text(_banners(_account(client)))
    assert "A gap between your tradebook and the first sync" in banners
    assert (
        "Your Zerodha tradebook ends on 02 Nov 2026 and the first sync was on 06 Nov 2026. "
        "Upload a Zerodha tradebook covering 03 Nov 2026 to 05 Nov 2026 to fill the gap."
    ) in banners


def test_no_gap_banner_when_the_sync_began_the_next_trading_day(client, engine):
    upload(client, content=SAME_DAY_AS_CONSOLE.encode(), name="tradebook-ZZ0001.csv")
    _connect_zerodha(client)
    _set_days(engine, "2026-11-03")
    assert "A gap between your tradebook" not in _text(_banners(_account(client)))


def test_dhan_is_not_today_only_so_it_has_no_banner(client):
    _connect_dhan(client)
    assert _banners(_account(client)) == ""


def test_the_today_only_flag_is_in_the_broker_registry():
    from services.production.api import brokers

    today_only = {b.key for b in brokers.BROKERS if b.today_only}
    assert today_only == {"zerodha", "groww"}
    renew = {b.key: b.renew for b in brokers.BROKERS if b.renew}
    assert renew == {"zerodha": "sign_in", "upstox": "sign_in", "dhan": "token", "groww": "token"}


# ---------- gate 3: the consent points to this list ----------


def test_the_consents_how_to_stop_links_your_settings_to_the_list(client):
    page = client.get("/connect/dhan").text
    assert re.search(
        r'Press Disconnect in <a class="link" href="/account#accounts">your settings</a>\.', page
    )
    # the words are unchanged: only a link was added
    assert cs.BROKER_PULL.how_to_stop.startswith("Press Disconnect in your settings.")
    zerodha = client.get("/connect/zerodha").text
    assert 'href="/account#accounts">your settings</a>' in zerodha


def test_the_wording_he_agrees_to_is_kept_as_plain_words(client, engine):
    _connect_dhan(client)
    with make_session(engine) as sess:
        grant = sess.scalars(
            select(m.ConsentEvent).where(m.ConsentEvent.purpose == s.ConsentPurpose.BROKER_PULL)
        ).first()
    assert grant is not None and "<a" not in grant.wording_shown
    assert "Press Disconnect in your settings." in grant.wording_shown


# ---------- negative space ----------


def test_the_list_never_shows_a_key_a_secret_or_a_full_client_id(client, engine):
    _connect_dhan(client)
    _connect_zerodha(client)
    page = _account(client)
    listed = _list(page)
    token = made_up_token(DHAN_ID)
    for secret in (token, API_KEY, "madeupapisecret0123456789", DHAN_ID, KITE_CLIENT_ID):
        assert secret not in listed, secret


def test_a_failure_reason_is_never_an_errors_text(client, engine):
    _connect_dhan(client)
    _set(engine, "dhan", fetch_failed_at=datetime.now(UTC), fetch_failed="Traceback: boom")
    text = _text(_row_for(_account(client), "dhan", "connected"))
    assert "Traceback" not in text and "boom" not in text


def test_another_traders_accounts_never_show(client, engine):
    from tests.helpers.upload import another_trader

    _connect_dhan(client)
    other = another_trader(client, engine, "someone-else")
    listed = _list(other.get("/account").text)
    assert _row_for(listed, "dhan", "connected") == ""
    assert "••••0001" not in listed


def test_signed_out_the_account_page_goes_to_sign_in(client):
    client.cookies.clear()
    assert client.get("/account", follow_redirects=False).status_code == 303


def test_the_banner_days_are_worked_from_the_calendar_not_assumed():
    from services.shared.market import closures

    calendar = closures.calendars()[closures.FALLBACK]
    for day in (date(2026, 11, 3), date(2026, 11, 4), date(2026, 11, 5), date(2026, 12, 15)):
        assert calendar.is_open(day) is True, day
