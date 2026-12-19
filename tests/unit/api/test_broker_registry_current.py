"""TICKET-1305: the broker registry brought up to date.

Seven brokers join the "Other broker" list, each with its own export guide; four guides are
refreshed; Groww's step-1 line says how Groww connects. The words below are typed from the D9
request on the ticket (comment 18610, signed by rikk in 18611), never read back from brokers.py.
Each broker's own web domain is typed from the walk of 19 Dec 2026, so a link that points
anywhere else fails here.
"""

from __future__ import annotations

import re
from html import unescape
from urllib.parse import urlparse

import pytest

from services.production.api import brokers

NEW = {
    "geojit": (
        "Geojit",
        "https://my.geojit.com/report/trade-book",
        [
            "Log in to MyGeojit; you land on Reports, then Trade Book.",
            "On the Trade Report tab, pick the segment, the exchange and the dates, then tap "
            "Submit.",
            "Tap the download icon at the top right and choose Excel.",
            "Drop it here.",
        ],
        "",
    ),
    "hdfc": (
        "HDFC Securities",
        "https://investright.hdfcsec.com/profile",
        [
            "Log in to InvestRight and open Reports. It is also under the profile icon at the "
            "top right.",
            "Under Trade Details/Order Details, open Equity Trade Details (Equity Derivative "
            "Trade Details for F&O).",
            "Set the dates and download it as Excel.",
            "On HDFC SKY, the report is Reports & Statements, then Trade Summary.",
            "Drop the files here.",
        ],
        "",
    ),
    "icici": (
        "ICICI Direct",
        "https://secure.icicidirect.com/trading/equity/tradebook",
        [
            "Open Stocks, then Trade Book. F&O trades have their own page: F&O, then Trade Book.",
            "Set the Period and tap View.",
            "Download it as Excel or CSV.",
            "The P&L Statement and Equity Capital Gain reports don't list each trade.",
            "Drop the files here.",
        ],
        "",
    ),
    "iifl": (
        "IIFL Securities",
        "https://markets.iiflcapital.com/",
        [
            "Open the menu at the top right, then Reports.",
            "Under Account related, open Trade Listing.",
            "Pick the duration and the product, tap Show, then download it as Excel.",
            "A day's contract note in Excel works too, and it has each trade's time.",
            "Don't drop both for the same day: that day would count twice.",
        ],
        "",
    ),
    "indmoney": (
        "INDmoney",
        "https://www.indmoney.com/",
        [
            "Log in on INDmoney's website, open the reports page, then Transaction Statement.",
            "Download the statement for each financial year you traded in, or set a custom date "
            "range.",
        ],
        "INDmoney gives its statements as PDF files, and Scope can't read a PDF yet.",
    ),
    "mstock": (
        "mStock",
        "https://trade.miraeassetmaps.in/",
        [
            "Log in; you land on Trade History. From the menu, it is Intelligent Reports, then "
            "Trade History Report.",
            "Pick the dates, up to 600 days at a time, and tap Download. Email sends the same "
            "file.",
            "Drop it here.",
        ],
        "",
    ),
    "sbi": (
        "SBI Securities",
        "",
        [
            "Open your broker's reports or back office.",
            "Find the tradebook: every trade, not the P&L or the ledger, as CSV or Excel.",
            "Drop the files here.",
        ],
        "We haven't walked SBI Securities' reports yet, so these are the general steps.",
    ),
}

REFRESHED = {
    "5paisa": (
        "https://myreports.5paisa.com/Trade/Transactions",
        [
            "Open Trade Report, then Transactions. In the app, it is your profile icon, then "
            "Reports & Statements.",
            "Set the dates.",
            "Download it as Excel, not PDF. The P&L and Tax Report are not the trade list.",
        ],
    ),
    "motilal": (
        "https://invest.motilaloswal.com/riseapp_pilot/ReportsNew",
        [
            "In Riise Web, open Reports.",
            "Under Stock, open P&L Report. Not Trade History: it leaves out the strike and expiry "
            "of F&O trades.",
            "Set Duration to one financial year and tap Apply.",
            "Tap the download icon to save the Excel file. Repeat for each year.",
        ],
    ),
    "sharekhan": (
        "https://newtrade.sharekhan.com/skweb/",
        [
            "Open Reports, then Transaction Reports, then Equity, then Trade Listing Summary.",
            "Download Excel. If it saves as .xls, save it again as .xlsx or CSV.",
            "For F&O: Transaction Reports, then FNO, then Trade List.",
            "The Ledger, Scrip and Bill Summaries are not the trade list.",
            "Drop the files here.",
        ],
    ),
}

# Each broker's own web domain, typed from the walk of 19 Dec 2026.
OWN = {
    "zerodha": {"zerodha.com"},
    "dhan": {"dhan.co"},
    "upstox": {"upstox.com"},
    "groww": {"groww.in"},
    "angelone": {"angelone.in"},
    "fyers": {"fyers.in"},
    "kotak": {"kotakneo.com", "kotaksecurities.com"},
    "sahi": {"sahi.com"},
    "5paisa": {"5paisa.com"},
    "motilal": {"motilaloswal.com"},
    "paytm": {"paytmmoney.com"},
    "sharekhan": {"sharekhan.com"},
    "axis": {"axisdirect.in"},
    "aliceblue": {"aliceblueonline.com"},
    "nuvama": {"nuvamawealth.com"},
    "geojit": {"geojit.com"},
    "hdfc": {"hdfcsec.com"},
    "icici": {"icicidirect.com"},
    "iifl": {"iiflcapital.com"},
    "indmoney": {"indmoney.com"},
    "mstock": {"miraeassetmaps.in"},
    "sbi": set(),
}

GROWW_LINE = "Connect · paste a Groww token each day"

# Each caution sits in a step of its own that doesn't begin with "Drop", so a page with no drop
# box (a broker Scope can't read yet) still shows it (review on the PR, 19 Dec).
CAUTIONS = {
    "hdfc": "On HDFC SKY, the report is Reports & Statements, then Trade Summary.",
    "sharekhan": "The Ledger, Scrip and Bill Summaries are not the trade list.",
    "icici": "The P&L Statement and Equity Capital Gain reports don't list each trade.",
}
IIFL_NOTE = "A day's contract note in Excel works too, and it has each trade's time."
IIFL_TWICE = "Don't drop both for the same day: that day would count twice."


def said(html: str) -> str:
    html = re.sub(r"<(script|style)\b.*?</\1>", " ", html, flags=re.DOTALL)
    return " ".join(unescape(re.sub(r"<[^>]+>", " ", html)).split())


def guide_of(html: str) -> str:
    found = re.search(r'<section class="guide"[^>]*>(.*?)</section>', html, re.DOTALL)
    assert found, "the page has no export guide"
    return found.group(1)


def steps_of(html: str) -> list[str]:
    listed = re.search(r'<ol class="guide__steps[^"]*">(.*?)</ol>', guide_of(html), re.DOTALL)
    if not listed:
        return []
    return [said(i) for i in re.findall(r"<li[^>]*>(.*?)</li>", listed.group(1), re.DOTALL)]


def _site(url: str) -> str:
    host = urlparse(url).hostname or ""
    return ".".join(host.split(".")[-2:])


# ---------- gate 1: seven brokers, each with its own guide ----------


@pytest.mark.parametrize("key", list(NEW))
def test_each_new_broker_is_in_the_registry_with_its_signed_guide(key):
    name, url, steps, note = NEW[key]
    b = brokers.BY_KEY[key]
    assert (b.name, b.card, b.open_url) == (name, False, url)
    assert list(b.steps) == steps
    assert b.note == note


@pytest.mark.parametrize("key", list(NEW))
def test_each_new_broker_shows_its_guide_on_step_2(client, key):
    name, url, steps, note = NEW[key]
    html = client.get(f"/upload?broker={key}").text
    guide = said(guide_of(html))
    assert f"Export your {name} tradebook" in guide
    # A broker Scope can't read yet has no drop box, so its steps that say to drop the files
    # (or not to) are left off the page; the rest show as signed.
    shown = [s for s in steps if not s.startswith(("Drop", "Don't drop"))]
    assert steps_of(html) == (steps if brokers.BY_KEY[key].reader else shown)
    if note:
        assert note in guide
    if url:
        assert f'href="{url}"' in html
    else:
        assert "guide__open" not in guide_of(html), "no link for a broker we haven't walked"


def test_step_1_lists_every_other_broker_in_the_registry_order(client):
    html = client.get("/connect").text
    fold = re.search(r'<details class="broker-others".*?</details>', html, re.DOTALL).group(0)
    names = [
        unescape(n) for n in re.findall(r'<span class="broker-chip__name">([^<]+)</span>', fold)
    ]
    for key in NEW:
        assert NEW[key][0] in names, key


# ---------- gate 2: four guides refreshed ----------


@pytest.mark.parametrize("key", list(REFRESHED))
def test_each_refreshed_guide_says_the_signed_words(key):
    url, steps = REFRESHED[key]
    b = brokers.BY_KEY[key]
    assert b.open_url == url
    assert list(b.steps) == steps


# ---------- gate 3: Groww's step-1 line ----------


def test_groww_says_it_connects_by_a_pasted_token():
    assert brokers.BY_KEY["groww"].connect_line == GROWW_LINE


# ---------- gate 4: every broker in the registry ----------


def test_the_registry_holds_exactly_the_brokers_walked():
    assert sorted(b.key for b in brokers.BROKERS) == sorted(OWN)


@pytest.mark.parametrize("b", brokers.BROKERS, ids=lambda b: b.key)
def test_every_broker_has_a_guide_and_a_link_only_to_its_own_site(b):
    assert b.steps or b.note, "a broker with neither steps nor a note leaves him with nothing"
    if b.open_url:
        assert b.open_url.startswith("https://"), b.open_url
        assert "?" not in b.open_url, "no query string: it would carry another session's state"
        assert _site(b.open_url) in OWN[b.key], (b.key, b.open_url)
    else:
        assert not OWN[b.key] or b.note, "a broker with no link says why"


@pytest.mark.parametrize("b", brokers.BROKERS, ids=lambda b: b.key)
def test_no_guide_names_another_broker_or_carries_a_web_address(b):
    others = [o.name for o in brokers.BROKERS if o.key != b.key]
    words = " ".join([b.note, *b.steps])
    for name in others:
        # "Alice Blue" and the like are whole names; HDFC SKY is HDFC's own app.
        assert not re.search(rf"\b{re.escape(name)}\b", words), (b.key, name)
    assert not re.search(r"https?://|www\.|\.com\b|\.in\b", words), b.key


# ---------- each caution survives on a page with no drop box ----------


@pytest.mark.parametrize("key", list(CAUTIONS))
def test_each_caution_shows_on_the_page_in_a_step_of_its_own(client, key):
    html = client.get(f"/upload?broker={key}").text
    assert not brokers.BY_KEY[key].reader
    assert CAUTIONS[key] in steps_of(html), key


def test_iifl_says_not_to_drop_both_only_where_there_is_a_drop_box(client, monkeypatch):
    html = client.get("/upload?broker=iifl").text
    assert not brokers.BY_KEY["iifl"].reader
    assert "upload__input" not in html
    assert IIFL_NOTE in steps_of(html)
    assert IIFL_TWICE not in said(html), "no drop box, so no word about dropping"
    # Once Scope reads IIFL's files, the page has a drop box and the caution comes back.
    monkeypatch.setattr(brokers, "READABLE", brokers.READABLE | {"IIFL Securities"})
    html = client.get("/upload?broker=iifl").text
    assert "upload__input" in html
    assert steps_of(html)[-2:] == [IIFL_NOTE, IIFL_TWICE]
