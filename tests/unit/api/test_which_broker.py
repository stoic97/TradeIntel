"""TICKET-1270: step 1, "Which broker do you trade with?", before a trader adds his trades.

Gate 1: every upload entry opens one page with a three-step bar and the heading. Gate 2: seven
cards, each with a logo (a letter mark until the logo ticket lands) and its line; a broker whose
connection is not live says "Upload its tradebook". Gate 3: "Other broker" offers the nine named
brokers as taps, and any other name of 3 letters or more goes on and is recorded for the admin
page. Gate 4: the trust lines are the consent text's own, shown only while a connection is live
(none is today, so a page claiming "we fetch your trades" would claim a behaviour Scope doesn't
have). Gate 5: "See a demo instead" opens the sample; the chosen broker is kept, and "Change
broker" comes back here with it chosen.

The names and lines below are typed from the ticket's gate, not read from the registry.
"""

from __future__ import annotations

import re
from html import unescape

import pytest
from sqlalchemy import select

from services.production.accounts import consent as cs
from services.production.api import admin_view, brokers
from services.production.db import models as m
from services.production.db.session import make_session
from tests.helpers.upload import token_for

CARDS = ["Zerodha", "Dhan", "Upstox", "Groww", "Angel One", "Fyers", "Other broker"]
NINE = [
    "Kotak Securities",
    "Sahi",
    "5paisa",
    "Motilal Oswal",
    "Paytm Money",
    "Sharekhan",
    "Axis Direct",
    "Alice Blue",
    "Nuvama",
    # Changed by hand: seven more brokers listed on 19 Dec 2026, in the registry's order.
    "Geojit",
    "HDFC Securities",
    "ICICI Direct",
    "IIFL Securities",
    "INDmoney",
    "mStock",
    "SBI Securities",
]
STEPS = ["Choose broker", "Add your trades", "Sync & review"]


def said(html: str) -> str:
    html = re.sub(r"<(script|style)\b.*?</\1>", " ", html, flags=re.DOTALL)
    return " ".join(unescape(re.sub(r"<[^>]+>", " ", html)).split())


def main_of(html: str) -> str:
    return html.split("<main", 1)[1].split("</main>", 1)[0]


def pick(client, **data):
    data.setdefault("csrf_token", token_for(client))
    return client.post("/connect", data=data, follow_redirects=False)


def asks(engine) -> list[tuple[str | None, str | None]]:
    with make_session(engine) as sess:
        rows = sess.scalars(select(m.BrokerAsked).order_by(m.BrokerAsked.id)).all()
        return [(r.broker_key, r.name) for r in rows]


# ---------- gate 1: one page, three steps, one question ----------


def test_the_page_asks_which_broker_under_a_three_step_bar(client):
    page = client.get("/connect")
    assert page.status_code == 200
    text = said(main_of(page.text))
    assert "Which broker do you trade with?" in text
    bar = re.search(r'<ol class="steps-bar"[^>]*>(.*?)</ol>', page.text, re.DOTALL).group(1)
    assert [w for w in said(bar).split() if not w.isdigit()] == " ".join(STEPS).split()
    assert 'aria-current="step"' in bar.split("</li>", 1)[0], "step 1 is the current one"


@pytest.mark.parametrize("where", ["/account", "/mirror", "/journals"])
def test_upload_buttons_lead_to_step_one(client, where):
    html = client.get(where).text
    assert 'href="/upload"' not in html, where


def test_signed_out_goes_to_login(client):
    client.cookies.clear()
    assert client.get("/connect", follow_redirects=False).headers["location"] == "/login"


# ---------- gate 2: seven cards, each a tap with a logo and its line ----------


def test_seven_cards_in_order_each_with_a_mark_and_a_line(client):
    html = client.get("/connect").text
    cards = re.findall(
        r'<button class="broker-card"[^>]*value="([^"]+)"[^>]*>(.*?)</button>', html, re.DOTALL
    )
    names = [
        re.search(r'<span class="broker-card__name">([^<]+)</span>', c).group(1) for _, c in cards
    ]
    assert [unescape(n) for n in names] == CARDS
    for key, body in cards:
        assert 'class="broker-logo' in body, key
        if key != "other":
            assert "Upload its tradebook" in said(body), "no connection is live today"


def test_a_card_line_becomes_the_connect_line_once_its_connection_is_live(monkeypatch):
    live = brokers.Broker(
        "zerodha",
        "Zerodha",
        card=True,
        connect=True,
        connect_line="Connect · sign in on Kite each day",
    )
    assert live.line == "Connect · sign in on Kite each day"
    assert brokers.BY_KEY["zerodha"].line == "Upload its tradebook"


def test_cards_are_buttons_in_one_form_so_they_work_without_javascript(client):
    html = client.get("/connect").text
    form = re.search(
        r'<form class="broker-pick"[^>]*method="post"[^>]*action="/connect"[^>]*>', html
    )
    assert form, "a plain form: a tap posts, no script needed"
    assert "<script" not in main_of(html)


# ---------- gate 3: Other broker ----------


def test_other_broker_offers_the_nine_as_taps(client):
    html = client.get("/connect").text
    fold = re.search(r'<details class="broker-others".*?</details>', html, re.DOTALL).group(0)
    names = [
        unescape(n) for n in re.findall(r'<span class="broker-chip__name">([^<]+)</span>', fold)
    ]
    assert names == NINE
    assert fold.count('class="broker-logo') == len(NINE)


def test_a_named_broker_goes_on_to_add_your_trades_with_it_chosen(client, engine):
    r = pick(client, broker="dhan")
    assert (r.status_code, r.headers["location"]) == (303, "/upload?broker=dhan")
    assert asks(engine) == [], "Scope reads Dhan: nothing to ask for"


def test_a_broker_scope_cannot_read_yet_is_counted(client, engine):
    r = pick(client, broker="kotak")
    assert r.headers["location"] == "/upload?broker=kotak"
    assert asks(engine) == [("kotak", None)]


def test_a_typed_name_that_is_in_the_list_is_that_broker(client, engine):
    r = pick(client, broker_name="  paytm   money ")
    assert r.headers["location"] == "/upload?broker=paytm"


def test_any_other_name_goes_on_and_is_recorded_for_the_admin_page(client, engine):
    r = pick(client, broker_name="ICICI Direct<script>")
    assert r.headers["location"] == "/upload?broker=other&name=ICICI+Directscript"
    assert asks(engine) == [(None, "ICICI Directscript")]
    page = client.get(r.headers["location"]).text
    assert "<script>" not in main_of(page)
    assert "ICICI Directscript" in said(main_of(page))


def test_a_name_under_three_letters_says_so_and_records_nothing(client, engine):
    r = pick(client, broker_name="ab")
    assert r.status_code == 400
    assert "at least 3 letters" in said(main_of(r.text))
    assert asks(engine) == []


def test_a_post_without_its_form_token_is_refused(client, engine):
    r = client.post("/connect", data={"broker": "kotak"}, follow_redirects=False)
    assert r.status_code == 403 and asks(engine) == []


def test_the_admin_page_counts_what_traders_asked_for(client, engine):
    pick(client, broker="kotak")
    pick(client, broker="kotak")
    pick(client, broker_name="ICICI Direct")
    with make_session(engine) as sess:
        view = admin_view.build(sess, running_version="t", production=False)
    assert view["broker_asks"] == [("Kotak Securities", 2), ("ICICI Direct", 1)]


# ---------- gate 4: the trust lines are the consent's own, and only while a connection is live ----------


def test_no_trust_line_claims_a_connection_while_none_is_live(client):
    assert not brokers.any_connect_live()
    text = said(main_of(client.get("/connect").text))
    assert cs.READ_ONLY_PROMISE not in text
    assert "fetch" not in text.lower()


def test_once_a_connection_is_live_the_lines_are_the_consent_text_word_for_word(
    client, monkeypatch
):
    monkeypatch.setattr(brokers, "any_connect_live", lambda: True)
    text = said(main_of(client.get("/connect").text))
    assert cs.READ_ONLY_PROMISE in text
    assert cs.BROKER_PULL.how_to_stop in text


# ---------- gate 5: the demo, and the broker kept ----------


def test_see_a_demo_instead_opens_the_sample(client):
    html = main_of(client.get("/connect").text)
    assert re.search(r'<a [^>]*href="/sample"[^>]*>See a demo instead</a>', html)


def test_change_broker_comes_back_with_it_chosen(client):
    step2 = client.get("/upload?broker=fyers").text
    assert re.search(r'<a [^>]*href="/connect\?broker=fyers"[^>]*>Change broker</a>', step2)
    back = client.get("/connect?broker=fyers").text
    chosen = re.search(r'<button class="broker-card[^"]*"[^>]*value="fyers"[^>]*>', back).group(0)
    assert 'aria-pressed="true"' in chosen


def test_step_two_names_the_broker_and_says_plainly_when_its_file_cannot_be_read_yet(client):
    text = said(main_of(client.get("/upload?broker=angelone").text))
    assert "Angel One" in text
    # 1288: read from the columns he confirms, until a checked reader exists.
    assert "Scope has no checked reader for Angel One's file yet" in text
    dhan = said(main_of(client.get("/upload?broker=dhan").text))
    assert "can't read" not in dhan


def test_an_unknown_key_on_step_two_is_ignored_not_shown(client):
    text = said(main_of(client.get("/upload?broker=nope").text))
    assert "Change broker" not in text and "nope" not in text
