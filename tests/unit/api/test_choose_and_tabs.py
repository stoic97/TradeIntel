"""TICKET-1334: step 1 says each broker's mode; step 2 has "Upload tradebook | Connect broker".

Gate 1: per broker, the card line; the tab strip only for the four brokers that connect (Zerodha,
Dhan, Upstox, Groww), and only where Connect is open to him; Upload is the tab open from step 1;
a link with only ``?broker=X`` opens Connect, ``&mode=upload`` forces Upload; Change broker
comes back to step 1 with his pick kept. Gate 2: without a script the tabs are links and Next is
a form's submit. Gate 3 (D9) is on the ticket.

The founders' rulings on the epic narrow two things. A card says how he connects ("sign in daily",
"paste a token"), never "Auto-sync", until the after-close sync is live (19 Dec, 18758 ruling 3).
And a broker's Connect is open to every trader once its connect page is on main and the consent
in force names it and is reviewed (20 Dec, 18773, which supersedes ruling 5 of 18758 and marks
consent version 3 reviewed). Today that is Dhan; a development account sees every page that
exists even under a draft consent.

The words below are typed from the D9 request on this ticket (comment 18763, signed by rikk in
18764), never read back from brokers.py or the route modules. The card lines of the four that connect are the registry's existing ones
(Groww's D9-signed on the registry ticket); Fyers' upload-only line on step 2 is the signed one.
"""

from __future__ import annotations

import dataclasses
import re
from html import unescape
from urllib.parse import urlencode

import pytest
from sqlalchemy import update

from services.production.accounts import consent as cs
from services.production.api import brokers
from services.production.db import models as m
from services.production.db.session import make_session
from tests.helpers import worlds
from tests.helpers.upload import token_for
from tests.helpers.upstox_fake import as_if_read

# ---------- the words, typed from the ticket and the D9 request ----------

CONNECT_LINES = {
    "zerodha": "Connect · sign in on Kite each day",
    "dhan": "Connect · paste a Dhan token each day",
    "upstox": "Connect · sign in on Upstox each day",
    "groww": "Connect · paste a Groww token each day",
    "fyers": "Connect · sign in on Fyers each day",
}
NOT_OPEN_LINE = "Upload its tradebook"
UPLOAD_ONLY_LINE = "Upload only · its tradebook file"
OTHER_LINE = "Upload · find yours by name"
CHOOSE = "Pick yours to see how to bring its trades in. If it isn't here, pick Other broker."
CHOOSE_CONNECT = (
    "Pick yours to see how to bring its trades in, from a connection or from its tradebook. "
    "If it isn't here, pick Other broker."
)
TRUST = [
    "Read-only: Scope never places an order",
    "Your password stays with your broker",
    "Disconnect whenever you like",
]
NO_PICK = "Pick your broker first."
CONNECT_SUB = (
    "Connect {name} and Scope fetches your trades from it. Or upload a tradebook for a one-off "
    "review."
)
FILE_ONLY = "Scope reads your {name} trades from the tradebook you download from {name}."
UPLOAD_TAB = "Upload tradebook"
CONNECT_TAB = "Connect broker"
TABS = 'aria-label="How to add your trades"'

FOUR = ["zerodha", "dhan", "upstox", "groww"]
PAGES = {key: f"/connect/{key}" for key in FOUR}
"""Where each connect page will live once its ticket lands; only Dhan's is on main."""


# ---------- helpers ----------


def said(html: str) -> str:
    html = re.sub(r"<(script|style)\b.*?</\1>", " ", html, flags=re.DOTALL)
    return " ".join(unescape(re.sub(r"<[^>]+>", " ", html)).split())


def main_of(html: str) -> str:
    return html.split("<main", 1)[1].split("</main>", 1)[0]


def real(client, engine):
    """The same signed-in trader, as a real account: development data off."""
    with make_session(engine) as sess:
        sess.execute(
            update(m.Trader)
            .where(m.Trader.login_id == worlds.LOGIN_ID)
            .values(development_data=False)
        )
        sess.commit()
    return client


def every_page_built(monkeypatch):
    """The four connect pages as if their tickets had landed: the registry says where each is,
    and Scope reads Upstox's file, which its Connect waits for (``brokers.READ_FIRST``)."""
    monkeypatch.setattr(brokers, "CONNECT_PAGES", dict(PAGES), raising=False)
    as_if_read(monkeypatch)


def draft(monkeypatch):
    """The consent in force as an unreviewed draft, as version 3 was until 18773."""
    monkeypatch.setattr(cs, "BROKER_PULL", dataclasses.replace(cs.BROKER_PULL, reviewed=False))


def card_lines(html: str) -> dict[str, str]:
    cards = re.findall(r'<label class="broker-card"[^>]*>(.*?)</label>', html, re.DOTALL)
    out = {}
    for body in cards:
        key = re.search(r'name="broker" value="([^"]+)"', body).group(1)
        line = re.search(r'<span class="broker-card__line">([^<]*)</span>', body).group(1)
        out[key] = unescape(line)
    return out


def tabs(html: str) -> list[tuple[str, str, bool]]:
    """The tab strip as (label, href, current) per tab; [] when there is none."""
    nav = re.search(r'<nav class="broker-tabs"[^>]*>(.*?)</nav>', html, re.DOTALL)
    if nav is None:
        return []
    return [
        (
            said(body),
            unescape(re.search(r'href="([^"]*)"', attrs).group(1)),
            "aria-current" in attrs,
        )
        for attrs, body in re.findall(r"<a\b([^>]*)>(.*?)</a>", nav.group(1), re.DOTALL)
    ]


def pick(client, **data):
    data.setdefault("csrf_token", token_for(client))
    return client.post("/connect", data=data, follow_redirects=False)


# ---------- gate 1: each card says its mode ----------


def test_each_card_says_its_mode_for_a_development_account(client):
    """Dhan's, Zerodha's and Groww's connect pages are on main, so each says how he connects;
    Upstox says "Upload its tradebook" until Scope reads its file."""
    lines = card_lines(client.get("/connect").text)
    assert lines == {
        "zerodha": CONNECT_LINES["zerodha"],
        "dhan": CONNECT_LINES["dhan"],
        "upstox": NOT_OPEN_LINE,
        "groww": CONNECT_LINES["groww"],
        "angelone": UPLOAD_ONLY_LINE,
        "fyers": CONNECT_LINES["fyers"],
        "other": OTHER_LINE,
    }


def test_once_each_page_is_built_the_four_say_how_they_connect(client, monkeypatch):
    every_page_built(monkeypatch)
    lines = card_lines(client.get("/connect").text)
    for key in FOUR:
        assert lines[key] == CONNECT_LINES[key], key
    assert lines["angelone"] == UPLOAD_ONLY_LINE


# Changed by hand for 18773: a real account sees Dhan's connect line now (consent version 3
# reviewed, Dhan's page on main); before, no real trader saw one.


def test_a_real_trader_sees_dhans_mode_line(client, engine):
    lines = card_lines(real(client, engine).get("/connect").text)
    assert lines["dhan"] == CONNECT_LINES["dhan"]
    assert lines["zerodha"] == CONNECT_LINES["zerodha"]
    assert lines["groww"] == CONNECT_LINES["groww"]
    assert lines["upstox"] == NOT_OPEN_LINE
    assert "Auto-sync" not in said(main_of(client.get("/connect").text))


def test_switch_on_is_per_broker_by_its_page_on_main(client, engine, monkeypatch):
    monkeypatch.setattr(
        brokers, "CONNECT_PAGES", {"dhan": PAGES["dhan"], "groww": PAGES["groww"]}, raising=False
    )
    lines = card_lines(real(client, engine).get("/connect").text)
    assert (lines["dhan"], lines["groww"]) == (CONNECT_LINES["dhan"], CONNECT_LINES["groww"])
    assert (lines["zerodha"], lines["upstox"]) == (NOT_OPEN_LINE, NOT_OPEN_LINE)


def test_under_a_draft_consent_a_real_trader_sees_no_connect_line(client, engine, monkeypatch):
    every_page_built(monkeypatch)
    draft(monkeypatch)
    lines = card_lines(real(client, engine).get("/connect").text)
    for key in FOUR:
        assert lines[key] == NOT_OPEN_LINE, key


def test_a_broker_the_consent_does_not_name_never_connects(client, monkeypatch):
    monkeypatch.setattr(
        brokers, "CONNECT_PAGES", {**PAGES, "angelone": "/connect/angelone"}, raising=False
    )
    assert card_lines(client.get("/connect").text)["angelone"] == UPLOAD_ONLY_LINE
    assert tabs(client.get("/upload?broker=angelone").text) == []


# ---------- step 1: sub-line, Next, trust row ----------


def test_the_sub_line_names_connecting_only_where_he_can(client, engine, monkeypatch):
    assert CHOOSE_CONNECT in said(main_of(client.get("/connect").text))
    assert CHOOSE_CONNECT in said(main_of(real(client, engine).get("/connect").text))
    draft(monkeypatch)  # changed by hand for 18773: only a draft consent hides connecting now
    text = said(main_of(client.get("/connect").text))
    assert CHOOSE in text and "connection" not in text


def test_a_tap_on_a_card_does_not_go_on_next_does(client):
    html = main_of(client.get("/connect").text)
    form = re.search(r'<form class="broker-pick" id="broker-pick".*?</form>', html, re.DOTALL)
    assert form, "the cards sit in one form"
    body = form.group(0)
    assert '<button class="broker-card"' not in body, "a card is a choice, not a submit"
    radios = re.findall(r'<input class="broker-card__pick" type="radio" name="broker"[^>]*>', body)
    assert len(radios) == 7 and all("required" in r for r in radios)
    assert not any("checked" in r for r in radios), "nothing is picked for him"
    nxt = re.search(r'<button class="btn btn--primary broker-next"[^>]*>Next</button>', html)
    assert nxt and 'type="submit"' in nxt.group(0) and 'form="broker-pick"' in nxt.group(0)
    assert "disabled" not in nxt.group(0), "without a script, Next is a plain submit"


def test_a_script_keeps_next_off_until_a_pick(client):
    html = client.get("/connect").text
    script = re.search(r"<script>(.*?broker-next.*?)</script>", html, re.DOTALL)
    assert script, "the script that turns Next off until a card is picked"
    assert ".disabled" in script.group(1)
    assert "<script" not in main_of(html), "the script sits after the page, not in it"


def test_next_goes_on_to_the_upload_tab(client):
    # Changed by hand for TICKET-1457: Dhan leads with Connect, so Zerodha shows the rule.
    r = pick(client, broker="zerodha")
    assert (r.status_code, r.headers["location"]) == (303, "/upload?broker=zerodha&mode=upload")


def test_next_on_dhan_opens_connect_and_under_a_draft_its_upload(client, engine, monkeypatch):
    """TICKET-1457: Dhan's choice leads with Connect Dhan where it is open to him."""
    assert pick(client, broker="dhan").headers["location"] == "/connect/dhan"
    draft(monkeypatch)
    him = real(client, engine)
    assert pick(him, broker="dhan").headers["location"] == "/upload?broker=dhan&mode=upload"


def test_next_with_nothing_picked_says_so(client):
    r = pick(client)
    assert r.status_code == 400
    assert NO_PICK in said(main_of(r.text))


def test_the_trust_row_is_three_short_items_where_a_connect_is_open(client, engine):
    html = main_of(client.get("/connect").text)
    row = re.search(r'<ul class="broker-trust[^"]*"[^>]*>(.*?)</ul>', html, re.DOTALL)
    assert row
    assert [said(li) for li in re.findall(r"<li>(.*?)</li>", row.group(1))] == TRUST
    # Changed by hand for 18773: a real account sees the row now; a draft consent hides it.
    real_html = main_of(real(client, engine).get("/connect").text)
    assert [said(li) for li in re.findall(r"<li>(.*?)</li>", real_html)][-3:] == TRUST


def test_under_a_draft_consent_a_real_trader_has_no_trust_row(client, engine, monkeypatch):
    draft(monkeypatch)
    real_html = main_of(real(client, engine).get("/connect").text)
    assert "broker-trust" not in real_html
    for item in TRUST:
        assert item not in said(real_html)


def test_other_broker_keeps_its_named_chips_and_typed_name(client):
    html = client.get("/connect").text
    fold = re.search(
        r'<div class="broker-others".*?<!-- /broker-others -->', html, re.DOTALL
    ).group(0)
    assert fold.count('class="broker-chip"') == len(brokers.OTHERS)
    assert 'name="broker_name"' in fold


# ---------- step 2: sub-line per mode ----------


def test_step_two_says_connect_or_upload_where_connect_is_open(client):
    # Changed by hand for TICKET-1457: Dhan says what each way gives instead, so Zerodha here.
    text = said(main_of(client.get("/upload?broker=zerodha&mode=upload").text))
    assert CONNECT_SUB.format(name="Zerodha") in text
    assert FILE_ONLY.format(name="Zerodha") not in text


# Changed by hand on merging 1342: Fyers connects now, so every broker Scope reads has a Connect;
# where it is not open to him (a real account under a draft consent), step 2 says upload only.
@pytest.mark.parametrize("key", ["fyers", "groww"])
def test_step_two_says_upload_only_where_connect_is_not_open(client, engine, monkeypatch, key):
    draft(monkeypatch)
    name = brokers.BY_KEY[key].name
    text = said(main_of(real(client, engine).get(f"/upload?broker={key}").text))
    assert FILE_ONLY.format(name=name) in text
    assert CONNECT_SUB.format(name=name) not in text


# Changed by hand for 18773: a real trader's Dhan says connect-or-upload now; under a draft
# consent it says upload only, as it did before.
def test_a_real_traders_dhan_says_connect_or_upload(client, engine):
    # Changed by hand for TICKET-1457: Dhan's two ways, each with what it gives, Connect first.
    text = said(main_of(real(client, engine).get("/upload?broker=dhan&mode=upload").text))
    assert "Connect Dhan and Scope fetches every trade with its time of day" in text
    assert CONNECT_SUB.format(name="Dhan") not in text


def test_under_a_draft_consent_a_real_traders_dhan_says_upload_only(client, engine, monkeypatch):
    draft(monkeypatch)
    text = said(main_of(real(client, engine).get("/upload?broker=dhan").text))
    assert FILE_ONLY.format(name="Dhan") in text
    assert "Connect" not in text.replace("Change broker", "")


# ---------- step 2: the tab strip ----------


def test_dhan_has_both_tabs_as_links_with_upload_open(client):
    assert tabs(client.get("/upload?broker=dhan&mode=upload").text) == [
        (UPLOAD_TAB, "/upload?broker=dhan&mode=upload", True),
        (CONNECT_TAB, "/connect/dhan", False),
    ]


def test_the_connect_page_carries_the_same_strip_with_connect_open(client):
    assert tabs(client.get("/connect/dhan").text) == [
        (UPLOAD_TAB, "/upload?broker=dhan&mode=upload", False),
        (CONNECT_TAB, "/connect/dhan", True),
    ]


@pytest.mark.parametrize("key", FOUR)
def test_each_of_the_four_has_the_tabs_once_its_page_is_built(client, monkeypatch, key):
    every_page_built(monkeypatch)
    assert [
        label for label, _, _ in tabs(client.get(f"/upload?broker={key}&mode=upload").text)
    ] == [
        UPLOAD_TAB,
        CONNECT_TAB,
    ]


@pytest.mark.parametrize("key", ["angelone", "kotak", "sahi"])
def test_an_upload_only_broker_has_no_tabs(client, monkeypatch, key):
    every_page_built(monkeypatch)
    html = client.get(f"/upload?broker={key}").text
    assert TABS not in html and tabs(html) == []


def test_a_typed_broker_has_no_tabs(client):
    assert tabs(client.get("/upload?broker=other&name=Zebu Trade").text) == []


@pytest.mark.parametrize("key", ["upstox"])
def test_a_broker_whose_page_is_not_built_shows_the_upload_card_alone(client, key):
    html = client.get(f"/upload?broker={key}").text
    assert tabs(html) == []
    assert '<form class="upload"' in html or "upload__not-yet" in html


def test_a_real_trader_has_dhans_tabs_and_none_under_a_draft(client, engine, monkeypatch):
    """Changed by hand for 18773: the switch is the reviewed consent and the page on main."""
    him = real(client, engine)
    assert tabs(him.get("/upload?broker=dhan&mode=upload").text) == [
        (UPLOAD_TAB, "/upload?broker=dhan&mode=upload", True),
        (CONNECT_TAB, "/connect/dhan", False),
    ]
    draft(monkeypatch)
    assert tabs(him.get("/upload?broker=dhan").text) == []


# ---------- deep links ----------


def test_from_step_one_the_upload_tab_is_open(client):
    # Changed by hand for TICKET-1457: Dhan opens on Connect; Zerodha shows the rule.
    r = client.get(pick(client, broker="zerodha").headers["location"])
    assert r.status_code == 200
    assert [t for t in tabs(r.text) if t[2]] == [
        (UPLOAD_TAB, "/upload?broker=zerodha&mode=upload", True)
    ]


def test_a_link_naming_only_the_broker_opens_connect(client):
    r = client.get("/upload?broker=dhan", follow_redirects=False)
    assert (r.status_code, r.headers["location"]) == (303, "/connect/dhan")


@pytest.mark.parametrize("key", ["dhan", "zerodha", "groww", "fyers"])
def test_the_upload_tab_on_a_connect_page_does_not_loop_back_to_connect(client, key):
    """The Upload tab on each connect page is the shared strip's, which says mode=upload: a link
    naming the broker alone would send him straight back to Connect."""
    connect = client.get(f"/connect/{key}")
    assert tabs(connect.text) == [
        (UPLOAD_TAB, f"/upload?broker={key}&mode=upload", False),
        (CONNECT_TAB, f"/connect/{key}", True),
    ]
    upload_href = tabs(connect.text)[0][1]
    r = client.get(upload_href, follow_redirects=False)
    assert r.status_code == 200
    assert [t for t in tabs(r.text) if t[2]] == [(UPLOAD_TAB, upload_href, True)]


# ---------- Upstox: Connect opens only once Scope reads its file ----------


def test_upstox_connect_stays_closed_while_its_file_map_is_unverified(client):
    """Upstox's page says Connect is closed until Scope reads Upstox's trades, so step 1 and
    step 2 say the same: its card says upload, it has no tabs, and its link opens the upload."""
    assert not brokers.BY_KEY["upstox"].reader
    assert brokers.connect_page("upstox", development_data=True) == ""
    assert card_lines(client.get("/connect").text)["upstox"] == NOT_OPEN_LINE
    r = client.get("/upload?broker=upstox", follow_redirects=False)
    assert r.status_code == 200 and tabs(r.text) == []
    assert "Connect Upstox" not in said(main_of(r.text))


def test_upstox_connect_opens_once_scope_reads_its_file(client, monkeypatch):
    as_if_read(monkeypatch)
    assert card_lines(client.get("/connect").text)["upstox"] == CONNECT_LINES["upstox"]
    r = client.get("/upload?broker=upstox", follow_redirects=False)
    assert (r.status_code, r.headers["location"]) == (303, "/connect/upstox")
    upload_tab = tabs(client.get("/connect/upstox").text)[0]
    assert upload_tab == (UPLOAD_TAB, "/upload?broker=upstox&mode=upload", False)
    assert client.get(upload_tab[1], follow_redirects=False).status_code == 200


def test_mode_upload_forces_the_upload_tab(client):
    r = client.get("/upload?broker=dhan&mode=upload", follow_redirects=False)
    assert r.status_code == 200
    assert '<form class="upload"' in r.text


@pytest.mark.parametrize("key", ["angelone", "kotak", "upstox"])
def test_a_link_to_a_broker_with_no_connect_opens_its_upload(client, key):
    r = client.get(f"/upload?broker={key}", follow_redirects=False)
    assert r.status_code == 200


def test_a_real_traders_link_opens_connect_and_upload_under_a_draft(client, engine, monkeypatch):
    """Changed by hand for 18773: a real trader's deep link opens Dhan's Connect now."""
    him = real(client, engine)
    r = him.get("/upload?broker=dhan", follow_redirects=False)
    assert (r.status_code, r.headers["location"]) == (303, "/connect/dhan")
    draft(monkeypatch)
    assert him.get("/upload?broker=dhan", follow_redirects=False).status_code == 200


def test_asking_for_a_reader_comes_back_to_the_upload_tab(client):
    r = client.post(
        "/upload/ask",
        data={"csrf_token": token_for(client), "broker": "kotak"},
        follow_redirects=False,
    )
    assert r.headers["location"] == "/upload?broker=kotak&mode=upload&asked=1"


# ---------- Change broker keeps the pick ----------


@pytest.mark.parametrize("key", ["dhan", "fyers", "angelone"])
def test_change_broker_comes_back_with_the_card_picked(client, key):
    step2 = client.get(f"/upload?broker={key}&mode=upload").text
    assert re.search(rf'<a [^>]*href="/connect\?broker={key}"[^>]*>Change broker</a>', step2)
    back = client.get(f"/connect?broker={key}").text
    radio = re.search(rf'<input class="broker-card__pick"[^>]*value="{key}"[^>]*>', back).group(0)
    assert "checked" in radio
    assert len(re.findall(r'<input class="broker-card__pick"[^>]*checked', back)) == 1


def test_change_broker_keeps_a_typed_name(client):
    step2 = client.get("/upload?" + urlencode({"broker": "other", "name": "Zebu Trade"})).text
    href = unescape(re.search(r'<a [^>]*href="([^"]+)"[^>]*>Change broker</a>', step2).group(1))
    assert href == "/connect?broker=other&name=Zebu+Trade"
    back = client.get(href).text
    radio = re.search(r'<input class="broker-card__pick"[^>]*value="other"[^>]*>', back).group(0)
    assert "checked" in radio
    assert re.search(r'<div class="broker-others" id="other-broker">', back), "shown, not hidden"
    field = re.search(r'<input [^>]*name="broker_name"[^>]*>', back).group(0)
    assert 'value="Zebu Trade"' in field


def test_change_broker_keeps_a_named_other_broker(client):
    back = client.get("/connect?broker=kotak").text
    radio = re.search(r'<input class="broker-card__pick"[^>]*value="other"[^>]*>', back).group(0)
    assert "checked" in radio
    chip = re.search(r'<button class="broker-chip"[^>]*value="kotak"[^>]*>', back).group(0)
    assert 'aria-pressed="true"' in chip


# ---------- what must never show ----------


def test_no_page_says_auto_sync_before_the_sync_exists(client, monkeypatch):
    every_page_built(monkeypatch)
    for path in ["/connect", "/upload?broker=dhan&mode=upload", "/upload?broker=zerodha"]:
        assert "auto-sync" not in said(main_of(client.get(path).text)).lower(), path


def test_a_real_traders_pages_never_point_at_a_connect_he_cannot_use(client, engine, monkeypatch):
    draft(monkeypatch)  # changed by hand for 18773: only a draft consent closes Dhan now
    him = real(client, engine)
    for path in ["/connect", "/upload?broker=dhan", "/upload?broker=zerodha"]:
        html = main_of(him.get(path).text)
        assert 'href="/connect/' not in html, path
        assert CONNECT_TAB not in said(html), path


# ---------- another broker turns on by its registry entry alone ----------


def test_a_broker_turns_on_by_its_entry_alone(client, monkeypatch):
    """Fyers is upload only today; given a connect line, a page and the consent naming it, its
    card says how it connects and step 2 has both tabs, with no list of brokers in the code."""
    line = "Connect · a made-up way in"
    fyers = dataclasses.replace(brokers.BY_KEY["fyers"], connect_line=line)
    monkeypatch.setitem(brokers.BY_KEY, "fyers", fyers)
    monkeypatch.setattr(
        brokers, "CARDS", tuple(fyers if b.key == "fyers" else b for b in brokers.CARDS)
    )
    monkeypatch.setattr(
        brokers, "CONNECT_PAGES", {**PAGES, "fyers": "/connect/fyers"}, raising=False
    )
    terms = dataclasses.replace(cs.BROKER_PULL.brokers[0], key="fyers", name="Fyers")
    monkeypatch.setattr(
        cs,
        "BROKER_PULL",
        dataclasses.replace(cs.BROKER_PULL, brokers=(*cs.BROKER_PULL.brokers, terms)),
    )
    assert card_lines(client.get("/connect").text)["fyers"] == line
    assert tabs(client.get("/upload?broker=fyers&mode=upload").text) == [
        (UPLOAD_TAB, "/upload?broker=fyers&mode=upload", True),
        (CONNECT_TAB, "/connect/fyers", False),
    ]


def test_fyers_connects_now_its_page_is_on_main(client):
    """Changed by hand on merging 1342: Fyers' page is on main and consent 3.1 names it."""
    assert card_lines(client.get("/connect").text)["fyers"] == CONNECT_LINES["fyers"]
    assert tabs(client.get("/upload?broker=fyers&mode=upload").text) == [
        (UPLOAD_TAB, "/upload?broker=fyers&mode=upload", True),
        (CONNECT_TAB, "/connect/fyers", False),
    ]


# ---------- Other broker: its field opens in place, under the cards ----------


def _fold(html: str) -> str:
    return re.search(r'<div class="broker-others".*?<!-- /broker-others -->', html, re.DOTALL)[0]


def test_other_broker_has_no_second_way_in(client):
    """Picking the Other card is the only way to its field: no summary link repeats it."""
    html = main_of(client.get("/connect").text)
    assert "<details" not in html and "<summary" not in html
    assert said(html).count("Other broker") == 2, "the card's name and the sub-line's"


def test_the_field_sits_under_the_cards_before_next_hidden_until_other(client):
    html = main_of(client.get("/connect").text)
    cards_end = html.index("</form>")
    fold_at = html.index('<div class="broker-others"')
    next_at = html.index('id="broker-next"')
    assert cards_end < fold_at < next_at, "cards, then Other's field, then Next"
    assert '<div class="broker-others" id="other-broker" hidden>' in html
    fold = _fold(html)
    assert fold.count('class="broker-chip"') == len(brokers.OTHERS)
    assert 'name="broker_name"' in fold


def test_with_a_script_picking_other_opens_its_field(client):
    script = re.search(r"<script>(.*?broker-next.*?)</script>", client.get("/connect").text, re.S)
    body = script.group(1)
    assert 'on.value === "other"' in body
    assert "fold.hidden = !other" in body, "Other shows the field, any other card hides it"
    assert "next.hidden = other" in body, "Other goes on from its own field"


def test_without_a_script_other_and_next_come_back_with_the_field_open(client):
    r = pick(client, broker="other")
    assert r.status_code == 200
    html = main_of(r.text)
    radio = re.search(r'<input class="broker-card__pick"[^>]*value="other"[^>]*>', html).group(0)
    assert "checked" in radio, "Other is still picked"
    assert '<div class="broker-others" id="other-broker">' in html, "the field is shown"
    fold = _fold(html)
    assert fold.count('class="broker-chip"') == len(brokers.OTHERS)
    assert 'name="broker_name"' in fold
    # A named tap and a typed name go on exactly as before.
    assert pick(client, broker="kotak").headers["location"] == "/upload?broker=kotak&mode=upload"
    typed = pick(client, broker_name="Zebu Trade").headers["location"]
    assert typed == "/upload?broker=other&name=Zebu+Trade&mode=upload"
