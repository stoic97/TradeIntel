"""TICKET-1306: "Guide me" on the connect tab, and step 2 says plainly when a file is the only way.

Gate 1: a connect tab carries "Guide me", the same mechanism as the upload tab's: hidden
until a script on a wide screen shows it, opening the broker's own page (for Dhan, the API
page where the token is made) in a window beside Scope from his tap, with the blocked-window
line and its plain link. Gate 2: for a broker with no connect at all, step 2 says under the
title that his trades come in from the broker's tradebook, and shows no connect tab. Gate 3:
the pointer line for a live connect is kept (pinned in test_upload_tab.py). Gate 4: without a
script, the plain "Open" link is all there is, in a new tab.

The new sentence is typed from the D9 request on the ticket (comment 18617, signed by rikk in
18618), not read back from brokers.py.
"""

from __future__ import annotations

import re
from html import unescape

import pytest

from services.production.api import brokers

DHAN_API_PAGE = "https://web.dhan.co/index/profile"
FILE_ONLY = "Scope reads your {name} trades from the tradebook you download from {name}."
BLOCKED = "Your browser kept {name} from opening."


def said(html: str) -> str:
    html = re.sub(r"<(script|style)\b.*?</\1>", " ", html, flags=re.DOTALL)
    return " ".join(unescape(re.sub(r"<[^>]+>", " ", html)).split())


def main_of(html: str) -> str:
    return html.split("<main", 1)[1].split("</main>", 1)[0]


def scripts_of(html: str) -> str:
    return "".join(re.findall(r"<script\b[^>]*>(.*?)</script>", html, re.DOTALL))


# ---------- gate 1: "Guide me" on the Dhan connect tab ----------


def test_dhan_keeps_its_api_page_apart_from_its_report_page():
    """The connect tab opens where the token is made; the upload guide opens the report page."""
    assert brokers.BY_KEY["dhan"].connect_url == DHAN_API_PAGE


def test_the_dhan_connect_tab_has_guide_me_with_the_blocked_line(client):
    """Changed by hand for TICKET-1339: on a connect tab the side window gave way to the docked
    guide, which opens the same API page in a new tab and collects the values step by step. It
    keeps the hidden button, the blocked-window line and its plain link; its own tests are in
    test_connect_guide.py."""
    html = client.get("/connect/dhan").text
    button = re.search(r"<button\b[^>]*data-guide-open[^>]*>(.*?)</button>", html, re.DOTALL)
    assert button, "the connect tab has a guide button"
    assert " hidden" in button.group(0), "without a script there is only the plain link"
    assert "data-guide-me" not in main_of(html), "the side window's button is gone from it"
    guide = re.search(r"<section\b[^>]*data-connect-guide[^>]*>", html)
    assert guide and f'data-url="{DHAN_API_PAGE}"' in guide.group(0)
    blocked = re.search(
        r'<p\b[^>]*class="[^"]*guide__blocked[^"]*"[^>]*>(.*?)</p>', html, re.DOTALL
    )
    assert blocked and " hidden" in blocked.group(0)
    assert BLOCKED.format(name="Dhan") in said(blocked.group(1))
    assert f'href="{DHAN_API_PAGE}"' in blocked.group(1)
    assert "Open it here" in said(blocked.group(1))
    assert re.search(r'<script src="/static/js/connect-guide\.js', html)


def test_without_a_script_the_dhan_api_page_is_a_plain_link_in_a_new_tab(client):
    html = main_of(client.get("/connect/dhan").text)
    # Changed by hand for TICKET-1333: the frame's intro links to the same API page, so the
    # Open Dhan link is found among every link there, not as the first.
    links = list(
        re.finditer(r'<a\b[^>]*href="' + re.escape(DHAN_API_PAGE) + r'"[^>]*>(.*?)</a>', html)
    )
    opens = [m for m in links if said(m.group(1)) == "Open Dhan"]
    assert opens, "the Open Dhan link goes to the API page"
    for link in links:
        assert 'target="_blank"' in link.group(0) and 'rel="noopener noreferrer"' in link.group(0)


def test_the_upload_tab_and_the_connect_tab_share_one_mechanism(client):
    """One script, whichever page carries it: the same guard, so it never runs twice.

    Changed by hand for TICKET-1339: the connect tab now runs the docked guide's script, with
    its own guard; the upload tab keeps the side window."""
    # Changed by hand for 1351: step 2 opens a broker that connects on its Connect tab, which
    # Zerodha's now is on the frame; the upload tab is named by mode=upload.
    upload = scripts_of(client.get("/upload?broker=zerodha&mode=upload").text)
    connect = client.get("/connect/dhan").text
    assert "window.scopeGuideMe" in upload
    assert "window.scopeGuideMe" not in scripts_of(connect)
    assert re.search(r'<script src="/static/js/connect-guide\.js', connect)


# ---------- gate 2: a broker with no connect says a file is how his trades come in ----------


# Changed by hand for 1342: Fyers, the one readable broker that had no connect, now has its
# connect tab (as Zerodha), so its upload tab carries the tab and not the file-only line.
@pytest.mark.parametrize("key", ["fyers"])
def test_a_broker_with_a_connect_has_its_tab_and_no_file_only_line(client, key):
    html = client.get(f"/upload?broker={key}").text
    name = brokers.BY_KEY[key].name
    text = said(main_of(html))
    assert FILE_ONLY.format(name=name) not in text
    assert "broker-tabs" in html and f'href="/connect/{key}"' in html


# Review of 19 Dec: a broker Scope cannot read yet printed "Scope reads your X trades from the
# tradebook" straight above "Scope can't read X's file yet". The line is only true where a
# reader exists, so a broker with none (and a typed name) keeps only the can't-read line.
# Changed by hand for TICKET-1288 (founder's ruling, 18 Dec 2026): a broker with no checked
# reader no longer says "Scope can't read X's file yet"; its step 2 says "Scope has no checked
# reader for X's file yet." and takes the file by the columns he confirms. Sahi stays closed
# with the ruling's own sentence. The file-only line stays absent, as this review asked.
NO_CHECKED_READER = "Scope has no checked reader for {name}'s file yet."
SAHI = (
    "Sahi gives a profit-and-loss statement, not a list of your trades, so Scope can't read it yet."
)


@pytest.mark.parametrize("key", ["angelone", "kotak", "sahi"])
def test_a_broker_scope_cannot_read_does_not_say_scope_reads_it(client, key):
    html = client.get(f"/upload?broker={key}").text
    text = said(main_of(html))
    assert "tradebook you download from" not in text
    name = brokers.BY_KEY[key].name
    assert (SAHI if key == "sahi" else NO_CHECKED_READER.format(name=name)) in text


def test_a_typed_broker_name_does_not_say_scope_reads_it(client):
    text = said(main_of(client.get("/upload?broker=other&name=Zebu Trade").text))
    assert FILE_ONLY.format(name="Zebu Trade") not in text
    assert NO_CHECKED_READER.format(name="Zebu Trade") in text


# Changed by hand for 1334: the file-only line now goes wherever Connect is not open to him and
# Scope reads the file, so Zerodha (no connect page yet) gets it; Dhan, whose Connect is open to
# this development account, says connect-or-upload instead.
@pytest.mark.parametrize("key", ["dhan"])
def test_a_broker_that_connects_does_not_get_the_file_only_line(client, key):
    html = client.get(f"/upload?broker={key}&mode=upload").text
    assert "tradebook you download from" not in said(main_of(html))
