"""TICKET-1457: Dhan's Connect is the main way in, with every step written as Dhan shows it today,
and the Global Transactions upload is the fallback.

Gate 1: the Dhan choice leads with Connect Dhan and says what each way gives; after a Global-only
upload, one line offers "Connect Dhan to add your trade times", once. Gate 2: the Connect guide
walks Dhan's screens as they are on 25 Dec 2026, one step each, plus a line on Dhan's algo-terms
notice. Gate 3: the token lasts 24 hours, and the expiry line says when he is asked again, and
that connecting again is the last three steps. Gate 4: the upload guide walks the Global
Transactions export through Journal by Dhan, says old TRADE_HISTORY_CSV files still join, and
the upload page no longer promises a Dhan trader "every executed trade, with the time of day".
Gate 5 (D9, the phone walk on staging) is on the ticket.

Every sentence below is typed from the ticket's gate and Dhan's screens as walked on a real
account on 25 Dec 2026 (the screen names in capitals are Dhan's own), never read back from
connect_guides.py or brokers.py. The files are the made-up pair in tests/helpers.
"""

from __future__ import annotations

import dataclasses
import re
from datetime import UTC, datetime, timedelta
from html import unescape
from pathlib import Path

from sqlalchemy import select, update

from services.production.accounts import consent as cs
from services.production.db import models as m
from services.production.db.session import make_session
from tests.helpers import worlds
from tests.helpers.dhan_fake import CLEAN_AS_API, FakeDhan, made_up_token
from tests.helpers.dhan_joined_files import GLOBAL_TEXT, TRADE_TEXT
from tests.helpers.form_token import token_for

APP_NAME = "PlusEV Scope"  # the epic's ruling, 18758 item 2

# ---------- the words, from the gate and Dhan's screens of 25 Dec 2026 ----------

CONNECT_GIVES = (
    "Connect Dhan and Scope fetches every trade with its time of day, and Dhan's own charges "
    "on each."
)
UPLOAD_GIVES = (
    "Upload Dhan's Global Transactions file instead and you get one line for each contract on "
    "each day, with Dhan's charges and no times."
)
ADD_TIMES = "Connect Dhan to add your trade times."

# Revised on rikk's review of the page against his own Dhan account (25 Dec 2026): Dhan shows a
# round initial, not a name, and no verified "My Profile" item; Generate works once the plan is
# on; the Client ID is digits, not the UCC in the Global Transactions file.
CONNECT_STEPS = [
    (
        "Open DhanHQ Trading APIs",
        "The button opens your Dhan profile (log in to Dhan Web if asked). In the left menu, "
        "under Manage Account, tap DhanHQ Trading APIs. No developer sign-up is needed.",
        [],
    ),
    (
        "Check the switch says Access Token",
        "Open the Generate Access Token / API Key tab. Check the switch at the top right says "
        "Access Token, not API Key. If you see a Redirect URL box, you're on API Key: tap the "
        "switch over to Access Token.",
        [],
    ),
    (
        "Fill in Dhan's form",
        "Fill in Dhan's boxes as below, then tap Generate Access Token. Dhan's note under the "
        "form is its standard wording for any token. Scope only reads your trades and never "
        "places an order.",
        [
            ("Application Name", APP_NAME, True),
            ("Token validity", "24 Hours", False),
            ("Postback URL (Optional)", "Leave empty", False),
        ],
    ),
    (
        "Copy the token and your Client ID",
        "Tap the copy button beside your new token in Dhan's list, and paste it here. Dhan's "
        "list shows when it expires, and you can revoke it there at any time. Your Client ID "
        "is on your Dhan profile, under Profile Details, labelled Client ID. It is digits only. "
        "Don't use the UCC next to it. Then tap Connect Dhan.",
        [],
    ),
]
# Walked live on rikk's Dhan account in Chrome, 25 Dec 2026: a token was generated with the free
# plan still unsubscribed; Dhan lists each token with a copy button, its time to expiry and
# Revoke; the Client ID is on the profile under Profile Details, next to the UCC.
CLIENT_ID_PLACEHOLDER = "Client ID on your Dhan profile, digits only"
CLIENT_ID_REFUSAL = (
    "That isn't a Dhan Client ID. It's the digits labelled Client ID on your Dhan profile, not "
    "the UCC."
)
FALLBACK_ASK = "Only see API Key on Dhan's page?"
FALLBACK_LINK = "Upload your Global Transactions file for now ›"
DROPPED = (
    "My Profile",
    "only once",
    "does nothing",
    "you can accept it",
    "your name (top right)",
    "Subscribe Plan",
    "free plan",
)
EXPIRY = (
    "Dhan's token lasts 24 hours. When it ends, Scope asks you to connect again the next time "
    "you open it: generate a new token, steps 2 to 4 once more."
)

UPLOAD_STEPS = [
    "On Dhan Web, open your profile (the round initial at the top right, or "
    "web.dhan.co/index/profile). In its left menu, tap Statements & Reports. Journal by Dhan "
    "opens in a new tab.",
    "In its left menu, open Statements & Reports, then Equity & F&O, then Global Transactions.",
    "Choose the financial year (like FY 2026 - 27) and the dates, then tap CSV above the table.",
    "Drop the files here, one for each financial year.",
]
UPLOAD_NOTE = (
    "Dhan's Global Transactions file has one line for each contract on each day, with Dhan's "
    "own charges, but no trade times. A TRADE_HISTORY_CSV file you downloaded before still "
    "works: drop both together, and for the days it covers, its times are used."
)
GENERAL_PROMISE = (
    "The trade-level export from your broker — every executed trade, with the price and the "
    "quantity. Not the profit-and-loss statement."
)
GENERAL_DHAN_STEPS = [
    "On Dhan Web, open your profile (the round initial at the top right, or "
    "web.dhan.co/index/profile). In its left menu, tap Statements & Reports. Journal by Dhan "
    "opens in a new tab.",
    "In its menu, open Statements & Reports, then Equity & F&O, then Global Transactions. Pick "
    "the financial year and the dates, then press CSV above the table.",
    "Upload the CSV. It has no trade times. A file named TRADE_HISTORY_CSV_<client>_<from>_<to> "
    "from before also works, and its times are used.",
]
OLD_PROMISE = "every executed trade, with the time of day"

# Never on a Dhan page: the API-key route and its one-time code, and partner apps by name.
NEVER = ("TOTP", "one-time password", "Choose API Key", "switch to API Key", "partner")
PARTNERS = ("Sensibull", "Tradetron", "Streak", "Opstra", "TradingView", "Smallcase", "Quantman")


def said(html: str) -> str:
    html = re.sub(r"<(script|style)\b.*?</\1>", " ", html, flags=re.DOTALL)
    return " ".join(unescape(re.sub(r"<[^>]+>", " ", html)).split())


def main_of(html: str) -> str:
    return html.split("<main", 1)[1].split("</main>", 1)[0]


def connect_steps(html: str) -> list[tuple[str, str, list[tuple[str, str, bool]]]]:
    """The panel's steps as (title, body, boxed rows), boxed as (label, value, has Copy)."""
    ol = re.search(r'<ol class="guide__steps connect-steps[^"]*"[^>]*>(.*?)</ol>', html, re.DOTALL)
    assert ol, "the connect panel has numbered steps"
    out = []
    for li in re.findall(r'<li class="connect-steps__step">(.*?)</li>', ol.group(1), re.DOTALL):
        title = said(re.search(r'<strong class="connect-steps__title">(.*?)</strong>', li).group(1))
        body = said(re.search(r'<p class="connect-steps__body">(.*?)</p>', li, re.DOTALL).group(1))
        rows = []
        for row in re.findall(r'<div class="connect-boxed__row">(.*?)</div>', li, re.DOTALL):
            label = said(re.search(r"<dt[^>]*>(.*?)</dt>", row, re.DOTALL).group(1))
            dd = re.search(r"<dd[^>]*>(.*?)</dd>", row, re.DOTALL).group(1)
            value = said(re.sub(r"<button\b.*?</button>", " ", dd, flags=re.DOTALL))
            rows.append((label, value, "data-copy=" in dd))
        out.append((title, body, rows))
    return out


def upload_steps(html: str) -> list[str]:
    guide = re.search(r'<section class="guide"[^>]*>(.*?)</section>', html, re.DOTALL)
    assert guide, "the upload tab has its export guide"
    ol = re.search(r'<ol class="guide__steps[^"]*">(.*?)</ol>', guide.group(1), re.DOTALL)
    assert ol
    return [said(li) for li in re.findall(r"<li>(.*?)</li>", ol.group(1), re.DOTALL)]


def pick(client, broker: str):
    return client.post(
        "/connect",
        data={"csrf_token": token_for(client), "broker": broker},
        follow_redirects=False,
    )


def upload_global(client, *files: tuple[str, str]):
    """An htmx upload of Dhan files, as the page's form sends it."""
    return client.post(
        "/upload",
        data={"csrf_token": token_for(client), "broker": "dhan", "export_date": "2026-04-30"},
        files=[("file", (name, text.encode(), "text/csv")) for name, text in files],
        headers={"HX-Request": "true"},
        follow_redirects=False,
    )


# ---------- gate 1: Connect Dhan leads, and each way says what it gives ----------


def test_picking_dhan_on_step_one_opens_connect_dhan(client):
    r = pick(client, "dhan")
    assert (r.status_code, r.headers["location"]) == (303, "/connect/dhan")


def test_picking_another_broker_still_opens_its_upload_tab(client):
    r = pick(client, "zerodha")
    assert r.headers["location"] == "/upload?broker=zerodha&mode=upload"


def test_the_connect_page_says_what_connect_gives_then_what_the_upload_gives(client):
    text = said(main_of(client.get("/connect/dhan").text))
    assert CONNECT_GIVES in text and UPLOAD_GIVES in text
    assert text.index(CONNECT_GIVES) < text.index(UPLOAD_GIVES)
    assert text.index(CONNECT_GIVES) < text.index("How to connect Dhan")


def test_the_upload_tab_says_the_same_two_ways_with_connect_first(client):
    text = said(main_of(client.get("/upload?broker=dhan&mode=upload").text))
    assert text.index(CONNECT_GIVES) < text.index(UPLOAD_GIVES) < text.index("Upload your Dhan")


def test_a_global_only_upload_offers_connect_dhan_once(client):
    page = upload_global(client, ("global.csv", GLOBAL_TEXT))
    assert page.status_code == 200 and "HX-Redirect" not in page.headers, page.text[:300]
    body = main_of(page.text)
    assert said(body).count(ADD_TIMES) == 1
    link = re.search(r'<a\b[^>]*href="([^"]*)"[^>]*>Connect Dhan</a>', body)
    assert link and link.group(1) == "/connect/dhan"


def test_an_upload_that_has_trade_times_does_not_offer_it(client):
    page = upload_global(
        client, ("TRADE_HISTORY_CSV_made_up.csv", TRADE_TEXT), ("global.csv", GLOBAL_TEXT)
    )
    assert ADD_TIMES not in said(page.text)


def test_a_trader_already_connected_to_dhan_is_not_offered_it(client, engine):
    client.app.state.dhan_transport = FakeDhan(CLEAN_AS_API)
    connected = client.post(
        "/connect/dhan",
        data={
            "csrf_token": token_for(client),
            "client_id": "1000000001",
            "token": made_up_token("1000000001"),
        },
        follow_redirects=False,
    )
    assert connected.status_code == 303, connected.text[:300]
    page = upload_global(client, ("global.csv", GLOBAL_TEXT))
    assert ADD_TIMES not in said(page.text)


def test_a_real_trader_whose_connect_is_not_open_is_not_offered_it(client, engine, monkeypatch):
    """Under a draft broker consent his Connect is closed, so nothing offers it."""
    monkeypatch.setattr(cs, "BROKER_PULL", dataclasses.replace(cs.BROKER_PULL, reviewed=False))
    with make_session(engine) as sess:
        sess.execute(
            update(m.Trader)
            .where(m.Trader.login_id == worlds.LOGIN_ID)
            .values(development_data=False)
        )
        sess.commit()
    page = upload_global(client, ("global.csv", GLOBAL_TEXT))
    assert ADD_TIMES not in said(page.text)
    assert pick(client, "dhan").headers["location"] == "/upload?broker=dhan&mode=upload"


# ---------- gate 2: the Connect guide, one step per Dhan screen ----------


def test_the_connect_guide_walks_dhans_screens_in_order(client):
    assert connect_steps(main_of(client.get("/connect/dhan").text)) == CONNECT_STEPS


def test_the_guide_counts_its_four_steps(client):
    assert "4 steps · about two minutes" in said(main_of(client.get("/connect/dhan").text))


def test_the_dhan_guide_has_no_redirect_box_of_its_own(client):
    html = main_of(client.get("/connect/dhan").text)
    assert "connect-frame__redirect" not in html
    assert "/connect/dhan/callback" not in html


def test_connect_again_shows_the_same_steps(client):
    again = main_of(client.get("/connect/dhan?again=1").text)
    assert connect_steps(again) == CONNECT_STEPS


# ---------- gate 3: 24 hours, and when he is asked again ----------


def test_the_expiry_line_says_24_hours_and_when_he_is_asked_again(client):
    html = main_of(client.get("/connect/dhan").text)
    expiry = re.search(r'<p class="[^"]*connect-frame__expiry[^"]*">(.*?)</p>', html, re.DOTALL)
    assert expiry and said(expiry.group(1)) == EXPIRY


def test_a_token_that_ended_asks_him_to_connect_again_when_he_opens_scope(client, engine):
    """The expiry line's claim, walked: a lapsed token sends Home to Connect Dhan again."""
    client.app.state.dhan_transport = FakeDhan(CLEAN_AS_API)
    client.post(
        "/connect/dhan",
        data={
            "csrf_token": token_for(client),
            "client_id": "1000000001",
            "token": made_up_token("1000000001"),
        },
        follow_redirects=False,
    )
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader).where(m.Trader.login_id == worlds.LOGIN_ID)).one()
        row = sess.scalars(
            select(m.BrokerConnection).where(m.BrokerConnection.trader_id == trader.id)
        ).one()
        row.key_expires_at = datetime.now(UTC) - timedelta(minutes=1)
        sess.commit()
    home = client.get("/", follow_redirects=False)
    assert home.status_code == 303
    again = said(main_of(client.get(home.headers["location"]).text))
    assert "Connect Dhan again" in again
    assert EXPIRY in again


# ---------- gate 4: the upload guide, through Journal by Dhan ----------


def test_the_upload_guide_walks_global_transactions_in_order(client):
    html = main_of(client.get("/upload?broker=dhan&mode=upload").text)
    assert upload_steps(html) == UPLOAD_STEPS
    assert UPLOAD_NOTE in said(html)


def test_the_dhan_upload_tab_never_promises_trade_times(client):
    text = said(main_of(client.get("/upload?broker=dhan&mode=upload").text))
    assert OLD_PROMISE not in text
    assert "with the time of day" not in text


def test_the_general_upload_page_no_longer_promises_times_beside_dhans_steps(client):
    html = main_of(client.get("/upload?mode=upload").text)
    text = said(html)
    assert OLD_PROMISE not in text
    assert GENERAL_PROMISE in text
    ol = re.search(r'<ol class="upload__steps body-small">(.*?)</ol>', html, re.DOTALL)
    assert ol
    assert [said(li) for li in re.findall(r"<li>(.*?)</li>", ol.group(1), re.DOTALL)] == (
        GENERAL_DHAN_STEPS
    )


# ---------- negative space: never the API-key route, a partner, or his token ----------


def test_no_dhan_page_suggests_the_api_key_route_or_names_a_partner(client):
    for path in ("/connect/dhan", "/connect/dhan?again=1", "/upload?broker=dhan&mode=upload"):
        text = said(main_of(client.get(path).text))
        for word in (*NEVER, *PARTNERS):
            assert word.lower() not in text.lower(), (path, word)


def test_a_refused_connect_never_writes_his_token_back(client):
    token = made_up_token("1000000001")
    r = client.post(
        "/connect/dhan",
        data={"csrf_token": token_for(client), "client_id": "not-a-number", "token": token},
        follow_redirects=False,
    )
    assert r.status_code == 400
    assert token not in r.text
    assert token.split(".")[1] not in r.text


def test_each_way_is_its_own_spaced_line_on_the_connect_card():
    """Page read at 390: the two ways ran together as one block; each sits apart now."""
    css = Path("services/production/api/static/css/pages/connect-broker.css").read_text("utf-8")
    rule = re.search(r"\.connect-frame__way \{([^}]*)\}", css)
    assert rule and "margin-top" in rule.group(1)


# ---------- rikk's review of 25 Dec: only what his own Dhan account showed ----------


def test_none_of_the_unverified_claims_is_on_the_connect_page(client):
    for path in ("/connect/dhan", "/connect/dhan?again=1"):
        text = said(main_of(client.get(path).text))
        for claim in DROPPED:
            assert claim not in text, (path, claim)


def test_the_steps_open_on_dhans_profile_page(client):
    html = main_of(client.get("/connect/dhan").text)
    button = re.search(r'<a class="btn btn--secondary guide__open" href="([^"]+)"', html)
    assert button and button.group(1) == "https://web.dhan.co/index/profile"


def test_the_client_id_box_warns_it_is_not_the_ucc(client):
    html = main_of(client.get("/connect/dhan").text)
    box = re.search(r'<input\b[^>]*name="client_id"[^>]*>', html).group(0)
    assert f'placeholder="{CLIENT_ID_PLACEHOLDER}"' in box
    assert "Don't use the UCC next to it." in said(html)


def test_a_client_id_that_is_not_digits_is_refused_with_the_ucc_warning(client):
    r = client.post(
        "/connect/dhan",
        data={
            "csrf_token": token_for(client),
            "client_id": "AB12CD",
            "token": made_up_token("1000000001"),
        },
        follow_redirects=False,
    )
    assert r.status_code == 400
    assert CLIENT_ID_REFUSAL in said(main_of(r.text))
    assert "AB12CD" not in said(main_of(r.text)), "what he typed is never written back"


def test_under_the_steps_an_api_key_only_page_points_to_the_upload_tab(client):
    html = main_of(client.get("/connect/dhan").text)
    panel = html.split('class="guide connect-frame__panel"', 1)[1]
    line = re.search(r'<p class="[^"]*connect-frame__fallback[^"]*">(.*?)</p>', panel, re.DOTALL)
    assert line, "the fallback line sits in the steps panel"
    assert said(line.group(1)) == f"{FALLBACK_ASK} {FALLBACK_LINK}"
    link = re.search(r'<a\b[^>]*href="([^"]*)"[^>]*>(.*?)</a>', line.group(1), re.DOTALL)
    assert link and unescape(link.group(1)) == "/upload?broker=dhan&mode=upload"
    assert said(link.group(2)) == FALLBACK_LINK
    assert panel.index("connect-frame__expiry") < panel.index("connect-frame__fallback")


def test_no_other_brokers_connect_page_carries_the_fallback(client):
    assert "connect-frame__fallback" not in client.get("/connect/zerodha").text


def test_the_fallback_line_sits_apart_from_the_expiry_line():
    """Page read at 390: it ran straight on from the expiry line."""
    css = Path("services/production/api/static/css/pages/connect-broker.css").read_text("utf-8")
    rule = re.search(r"\.connect-frame__fallback \{([^}]*)\}", css)
    assert rule and "margin-top" in rule.group(1)


def test_no_dhan_step_on_any_page_says_my_profile_or_your_name(client):
    """Walked on 25 Dec 2026: Dhan shows a round initial, not a name, and no "My Profile"."""
    pages = (
        "/connect/dhan",
        "/connect/dhan?again=1",
        "/upload?broker=dhan&mode=upload",
        "/upload?mode=upload",
    )
    for path in pages:
        text = said(main_of(client.get(path).text))
        for claim in ("My Profile", "tap your name"):
            assert claim not in text, (path, claim)


# ---------- the Dhan upload page names the file Dhan gives (390 px read of 25 Dec) ----------

DHAN_CARD_TITLE = "Upload your Dhan Global Transactions file"
DHAN_BUTTON = "Read my Dhan file"
DHAN_GUIDE_TITLE = "Download your Dhan Global Transactions file"


def _upload_parts(html: str) -> dict[str, str]:
    """The upload card's heading, its button and the guide's title, as he reads them."""
    card = re.search(r'<h2 class="[^"]*upload-box__title[^"]*"[^>]*>(.*?)</h2>', html, re.DOTALL)
    button = re.search(r"<button\b[^>]*data-upload-button[^>]*>(.*?)</button>", html, re.DOTALL)
    title = re.search(r'<h2 class="[^"]*guide__title[^"]*"[^>]*>(.*?)</h2>', html, re.DOTALL)
    assert card and button and title
    return {
        "card": said(card.group(1)),
        "button": said(button.group(1)),
        "title": said(title.group(1)),
    }


def test_dhans_upload_page_names_the_global_transactions_file(client):
    parts = _upload_parts(main_of(client.get("/upload?broker=dhan&mode=upload").text))
    assert parts == {"card": DHAN_CARD_TITLE, "button": DHAN_BUTTON, "title": DHAN_GUIDE_TITLE}


def test_dhans_upload_card_button_and_guide_title_never_say_tradebook(client):
    html = main_of(client.get("/upload?broker=dhan&mode=upload").text)
    for where, words in _upload_parts(html).items():
        assert "tradebook" not in words.lower(), where
    button = re.search(r"<button\b[^>]*data-upload-button[^>]*>", html).group(0)
    assert "tradebook" not in unescape(button).lower(), "the script's button words too"


def test_zerodhas_upload_page_keeps_its_tradebook_words(client):
    parts = _upload_parts(main_of(client.get("/upload?broker=zerodha&mode=upload").text))
    assert parts == {
        "card": "Upload your Zerodha tradebook",
        "button": "Read my Zerodha tradebook",
        "title": "Export your Zerodha tradebook",
    }


def test_the_upload_tab_label_stays_universal(client):
    html = client.get("/upload?broker=dhan&mode=upload").text
    nav = re.search(r'<nav class="broker-tabs"[^>]*>(.*?)</nav>', html, re.DOTALL).group(1)
    assert "Upload tradebook" in said(nav)
