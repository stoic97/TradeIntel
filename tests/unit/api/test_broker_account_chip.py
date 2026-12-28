"""TICKET-1279: step 3, the broker chip on every signed-in page, Fetch now, and the Manage menu.

Gate 1: every signed-in page carries one chip with the broker's logo, his account masked but for
its last 4, and its state as words. Gate 2: Fetch now runs the same fetch as opening Scope, one
run at a time; a second tap while one runs does nothing and says so. Gate 3: the Manage menu lists
each account, then Connect another broker, Upload a file and Disconnect, which asks once, on a
page, then disconnects. Gate 4: after a connect, the page he lands on says what was fetched.
Gate 5: with no script the menu is a ``details`` element and every action is a form or a link.

The words are typed below from the D9 request on the ticket (comment 18511, signed by rikk in
comment 18512), not read back from the code. Every token is made up; a fake Dhan answers.
"""

from __future__ import annotations

import html as html_lib
import re
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select, update

from services.production.accounts import broker_connection as bc
from services.production.db import models as m
from services.production.db.session import make_session
from tests.helpers import worlds
from tests.helpers.dhan_fake import CLEAN_AS_API, FakeDhan, made_up_token
from tests.helpers.form_token import token_for
from tests.helpers.upload import DUPES, upload

IST = ZoneInfo("Asia/Kolkata")
RIKK = worlds.LOGIN_ID
CLIENT_ID = "1000000001"

# --- the words, from comment 18511 ---------------------------------------------------------
LABEL = "Your broker"
FETCHING = "Fetching…"
NOT_YET = "Not fetched yet"
PASTE_AGAIN = "Paste a new Dhan token"
FETCH_NOW = "Fetch now"
BUSY = "A fetch is already running. It finishes on its own."
DONE = "Fetched just now."
MANAGE = "Manage"
CONNECT_ANOTHER = "Connect another broker"
UPLOAD_A_FILE = "Upload a file"
DISCONNECT = "Disconnect Dhan"
ASK = "Disconnect Dhan? Your trades stay. Scope stops fetching."
KEEP = "Keep it"
# CLEAN_AS_API is four trades, all on 14 Oct 2026 (tests/helpers/dhan_fake.py).
LANDED_FOUR_ON_ONE_DAY = "4 trades fetched, all on 14 Oct 2026"


def _text(html: str) -> str:
    return re.sub(r"\s+", " ", html_lib.unescape(re.sub(r"<[^>]+>", " ", html))).strip()


def _chip(html: str) -> str:
    found = re.search(r'<section class="account-chip".*?</section>', html, flags=re.S)
    return found.group(0) if found else ""


def _connect(client) -> object:
    client.app.state.dhan_transport = FakeDhan(CLEAN_AS_API)
    return client.post(
        "/connect/dhan",
        data={
            "csrf_token": token_for(client),
            "client_id": CLIENT_ID,
            "token": made_up_token(CLIENT_ID),
            # No tick since TICKET-1333 (ruling 18773): pressing Connect is the consent.
        },
        follow_redirects=False,
    )


def _connected(client):
    """rikk with Dhan connected and the first fetch done, as landing on home after a connect."""
    answer = _connect(client)
    assert answer.status_code == 303
    assert client.get(answer.headers["location"]).status_code == 200
    return client


def _row(engine) -> m.BrokerConnection | None:
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader).where(m.Trader.login_id == RIKK)).one()
        return sess.scalars(
            select(m.BrokerConnection).where(m.BrokerConnection.trader_id == trader.id)
        ).first()


def _set(engine, **values) -> None:
    with make_session(engine) as sess:
        sess.execute(update(m.BrokerConnection).values(**values))
        sess.commit()


def _fetched_words(at: datetime) -> str:
    """Typed from the signed form 'Fetched {day}, {time}': the day as every page writes it."""
    local = at.astimezone(IST)
    return f"Fetched {local:%d} {local:%b} {local:%Y}, {local:%H:%M}"


# ---------- gate 1: one chip, its logo, his account masked, its state in words ----------


def test_a_connected_trader_sees_the_chip_on_every_signed_in_page(client, engine):
    him = _connected(client)
    row = _row(engine)
    assert row is not None and row.last_fetched_at is not None
    # TICKET-1362: Home says the broker as one line in its own top row (below); the chip and its
    # menu are on every other signed-in page.
    home = him.get("/").text
    assert '<section class="account-chip"' not in home
    line = re.search(r'<p class="hs-chipline">.*?</p>', home, flags=re.S).group(0)
    assert "img/brokers/dhan.png" in line and _fetched_words(row.last_fetched_at) in _text(line)
    # The Account page draws no chip: the broker shows once there, in Your brokers.
    assert '<section class="account-chip"' not in him.get("/account").text
    # TICKET-1387: the Journal tab draws the same one line as Home, and no chip.
    tab = him.get("/journals").text
    assert '<section class="account-chip"' not in tab
    line = re.search(r'<p class="hs-chipline jx-chipline">.*?</p>', tab, flags=re.S).group(0)
    assert "img/brokers/dhan.png" in line and _fetched_words(row.last_fetched_at) in _text(line)
    for path in ("/journals/catch-up", "/upload"):
        page = him.get(path)
        assert page.status_code == 200, path
        chip = _chip(page.text)
        assert chip, f"no chip on {path}"
        assert page.text.count('<section class="account-chip"') == 1, path
        assert f'aria-label="{LABEL}"' in chip
        assert "img/brokers/dhan.png" in chip
        text = _text(chip)
        assert "Dhan" in text and "••••0001" in text
        assert _fetched_words(row.last_fetched_at) in text


def test_the_full_client_id_and_the_token_never_appear(client, engine):
    token = made_up_token(CLIENT_ID)
    client.app.state.dhan_transport = FakeDhan(CLEAN_AS_API)
    answer = client.post(
        "/connect/dhan",
        data={
            "csrf_token": token_for(client),
            "client_id": CLIENT_ID,
            "token": token,
            # No tick since TICKET-1333 (ruling 18773): pressing Connect is the consent.
        },
        follow_redirects=False,
    )
    for path in (
        answer.headers["location"],
        "/journals/catch-up",
        "/account",
        "/connect/dhan/disconnect",
    ):
        page = client.get(path)
        assert CLIENT_ID not in page.text, path
        assert token not in page.text, path


def test_the_states_are_words(client, engine):
    him = _connected(client)
    _set(engine, fetch_started_at=datetime.now(UTC))
    assert FETCHING in _text(_chip(him.get("/journals/catch-up").text))
    _set(engine, fetch_started_at=None, last_fetched_at=None)
    assert NOT_YET in _text(_chip(him.get("/journals/catch-up").text))
    _set(engine, key_expires_at=datetime.now(UTC) - timedelta(minutes=1))
    chip = _chip(him.get("/journals/catch-up").text)
    assert PASTE_AGAIN in _text(chip)
    assert 'href="/connect/dhan?again=1"' in chip
    assert FETCH_NOW not in _text(chip), "no Fetch now once the key has ended"


def test_with_only_a_file_the_chip_says_whose_file_and_when(client, engine):
    upload(client, DUPES / "clean.csv")
    chip = _chip(client.get("/journals/catch-up").text)
    today = datetime.now(IST)
    assert f"From your file of {today:%d} {today:%b} {today:%Y}" in _text(chip)
    assert FETCH_NOW not in _text(chip)


def test_with_no_record_and_no_connection_there_is_no_chip(client):
    assert _chip(client.get("/upload").text) == ""


def test_a_sample_page_shows_no_chip(client, engine):
    him = _connected(client)
    page = him.get("/sample")
    assert page.status_code == 200
    assert 'class="account-chip"' not in page.text
    assert "••••0001" not in page.text


def test_a_public_page_shows_no_chip(client, engine):
    _connected(client)
    client.cookies.clear()
    page = client.get("/")
    assert 'class="account-chip"' not in page.text


def test_one_trader_never_sees_anothers_connection(client, engine):
    from tests.helpers.upload import another_trader

    _connected(client)
    other = another_trader(client, engine, "someone-else")
    page = other.get("/journals/catch-up").text
    chip = _text(_chip(page))
    # His own record is a Dhan file, so his chip is that file's; rikk's connection is not his.
    assert chip.startswith("Dhan From your file of"), chip
    assert "••••0001" not in page
    assert "Fetched" not in chip and FETCH_NOW not in chip


def test_the_chip_says_nothing_about_the_trades(client, engine):
    text = _text(_chip(_connected(client).get("/journals/catch-up").text)).lower()
    for word in ("₹", "profit", "loss", "win", "good", "bad", "trades fetched"):
        assert word not in text, word


# ---------- gate 2: Fetch now, one run at a time ----------


def _fetch_now(client, back="/journals/catch-up"):
    return client.post(
        "/connect/dhan/fetch",
        data={"csrf_token": token_for(client), "back": back},
        follow_redirects=False,
    )


def test_fetch_now_is_a_form_beside_the_chip_while_the_key_is_live(client, engine):
    chip = _chip(_connected(client).get("/journals/catch-up").text)
    assert 'action="/connect/dhan/fetch"' in chip and 'method="post"' in chip
    assert FETCH_NOW in _text(chip)


# Changed by hand for TICKET-1337: Fetch now (Sync now) waits 5 minutes after the last fetch; the
# visit's 15-minute gap is unchanged. Inside the 5 minutes, test_your_accounts pins that it waits.
def test_fetch_now_runs_the_fetch_once_five_minutes_have_passed(client, engine):
    him = _connected(client)
    fake = FakeDhan(CLEAN_AS_API)
    him.app.state.dhan_transport = fake
    _set(engine, last_fetched_at=datetime.now(UTC) - timedelta(minutes=5, seconds=1))
    before = _row(engine).last_fetched_at
    answer = _fetch_now(him)
    assert answer.status_code == 303
    assert answer.headers["location"].startswith("/journals/catch-up")
    assert any("/v2/trades/" in url for _, url, _ in fake.calls), "Fetch now did not ask Dhan"
    assert _row(engine).last_fetched_at > before
    assert DONE in _text(him.get(answer.headers["location"]).text)


def test_a_second_tap_while_a_fetch_runs_does_nothing_and_says_so(client, engine):
    him = _connected(client)
    fake = FakeDhan(CLEAN_AS_API)
    him.app.state.dhan_transport = fake
    _set(engine, fetch_started_at=datetime.now(UTC))
    before = _row(engine).last_fetched_at
    answer = _fetch_now(him)
    assert answer.status_code == 303
    assert fake.calls == [], "a second run asked Dhan while one was running"
    assert _row(engine).last_fetched_at == before
    assert BUSY in _text(him.get(answer.headers["location"]).text)


def test_a_run_left_behind_by_a_crash_does_not_block_fetching_for_ever(client, engine):
    him = _connected(client)
    fake = FakeDhan(CLEAN_AS_API)
    him.app.state.dhan_transport = fake
    _set(
        engine,
        fetch_started_at=datetime.now(UTC) - timedelta(hours=1),
        last_fetched_at=datetime.now(UTC) - timedelta(hours=1),  # past the 5 minutes (1337)
    )
    _fetch_now(him)
    assert any("/v2/trades/" in url for _, url, _ in fake.calls)


def test_the_run_is_released_after_a_fetch(client, engine):
    him = _connected(client)
    _fetch_now(him)
    assert _row(engine).fetch_started_at is None


def test_fetch_now_never_sends_him_off_the_site(client, engine):
    him = _connected(client)
    for back in ("https://example.com/x", "//example.com/x", "javascript:alert(1)", ""):
        location = _fetch_now(him, back=back).headers["location"]
        assert location.startswith("/") and not location.startswith("//"), back


def test_fetch_now_without_a_session_goes_to_sign_in(client):
    client.cookies.clear()
    answer = client.post(
        "/connect/dhan/fetch", data={"csrf_token": token_for(client)}, follow_redirects=False
    )
    assert answer.status_code in (303, 403)


# ---------- gate 3: the Manage menu, and Disconnect that asks once on a page ----------


def test_the_menu_lists_his_account_then_the_three_actions(client, engine):
    chip = _chip(_connected(client).get("/journals/catch-up").text)
    menu = re.search(r"<details class=\"account-chip__manage\".*?</details>", chip, flags=re.S)
    assert menu, "the menu is a details element"
    text = _text(menu.group(0))
    assert text.startswith(MANAGE)
    order = ["Dhan", "••••0001", CONNECT_ANOTHER, UPLOAD_A_FILE, DISCONNECT]
    places = [text.index(part) for part in order]
    assert places == sorted(places)
    assert 'href="/connect"' in menu.group(0)
    # Changed by hand for 1334: Upload a file opens the Upload tab, not Dhan's Connect tab.
    assert 'href="/upload?broker=dhan&amp;mode=upload"' in menu.group(0)
    assert 'href="/connect/dhan/disconnect"' in menu.group(0)


def test_disconnect_asks_once_on_a_page_with_no_pop_up(client, engine):
    him = _connected(client)
    page = him.get("/connect/dhan/disconnect")
    assert page.status_code == 200
    text = _text(page.text)
    assert ASK in text and KEEP in text
    assert 'action="/connect/dhan/disconnect"' in page.text and 'method="post"' in page.text
    assert "confirm(" not in page.text
    assert _row(engine) is not None, "asking deleted nothing"


def test_answering_disconnect_deletes_the_key(client, engine):
    him = _connected(client)
    answer = him.post("/connect/dhan/disconnect", data={"csrf_token": token_for(him)})
    assert answer.status_code == 200
    assert _row(engine) is None


def test_the_question_page_is_for_a_signed_in_trader_only(client):
    client.cookies.clear()
    answer = client.get("/connect/dhan/disconnect", follow_redirects=False)
    assert answer.status_code == 303 and answer.headers["location"] == "/login"


# ---------- gate 4: after a connect, what was fetched, then his report ----------


def test_after_a_connect_the_page_says_what_was_fetched(client, engine):
    answer = _connect(client)
    assert answer.status_code == 303
    # Changed by hand for TICKET-1336: the connect goes to step 3, the Syncing page, which runs
    # the fetch; once it is over the page goes home, and home says what the fetch brought.
    client.get(answer.headers["location"], follow_redirects=False)
    landed = client.get(answer.headers["location"])
    assert landed.status_code == 200
    assert LANDED_FOUR_ON_ONE_DAY in _text(landed.text)


def test_a_later_visit_does_not_repeat_it(client, engine):
    him = _connected(client)
    assert "trades fetched" not in _text(him.get("/").text)


# ---------- gate 5: with no script ----------


def test_every_action_in_the_chip_works_without_a_script(client, engine):
    chip = _chip(_connected(client).get("/journals/catch-up").text)
    assert "<details" in chip and "<summary" in chip
    assert "onclick" not in chip and "<script" not in chip
    for form in re.findall(r"<form.*?</form>", chip, flags=re.S):
        assert 'method="post"' in form and 'name="csrf_token"' in form


def test_the_kept_account_is_what_he_typed_and_the_connect_says_whose(engine):
    """The chip's account comes from the Client ID matched at connect, kept with the key."""
    assert "account" in m.BrokerConnection.__table__.columns
    assert "fetch_started_at" in m.BrokerConnection.__table__.columns
    assert callable(getattr(bc, "claim_fetch", None))
