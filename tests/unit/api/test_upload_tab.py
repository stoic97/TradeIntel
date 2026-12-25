"""TICKET-1272: step 2, the upload tab, with the broker's own export guide.

Gate 1: after step 1, "Add your {broker} trades" shows a drop zone that takes several CSV or XLSX
files at once, and a card "Export your {broker} tradebook" with the step count, "about two
minutes", an "Open {broker}" button to the broker's own report page and the numbered steps.
Gate 2: files dropped together are one record; a trade is never counted twice or overwritten,
across files of different years and segments. Gate 3: a broker Scope can't read yet gets one line
saying so and one tap that records the ask; nothing is read. Gate 4: "Guide me" opens the broker
beside Scope from his tap, says so plainly when the browser blocks it, and is a plain link without
a script. Gate 5: a broker whose connection is live points to it.

The steps and links below are typed from the ticket's guide table (and Dhan's from the 18 Dec walk
recorded on 1274), in Scope's words as D9-signed on the ticket (comment 18498, signed in comment
18499), not read from the registry. The trade files are made up: the
repo's synthetic Dhan sample, split and shifted.
"""

from __future__ import annotations

import re
from html import unescape

import pytest
from sqlalchemy import select

from services.production.api import admin_view, brokers
from services.production.db import models as m
from services.production.db.session import make_session
from tests.helpers import worlds
from tests.helpers.form_token import token_for

OPEN = {
    "zerodha": "https://console.zerodha.com/reports/tradebook",
    # Changed by hand for TICKET-1304: Dhan Web's Global Transactions page (D9 comment 18614).
    "dhan": "https://journal.dhan.co/Statements-And-Reports/equity-fno/global",
    "groww": "https://groww.in/user/profile/report",
    "upstox": "https://account.upstox.com/reports/trade",
    "angelone": "https://www.angelone.in/trade/reports/trades-charges",
    "fyers": "https://fyers.in/web/reports/trade-book",
    "kotak": "https://www.kotakneo.com/statement/market-tran",
    "sahi": "https://web.sahi.com/",
    "5paisa": "https://myreports.5paisa.com/Trade/Transactions",
    "motilal": "https://invest.motilaloswal.com/riseapp_pilot/ReportsNew",
    "paytm": "https://www.paytmmoney.com/stocks/profile/statements/tradebook",
    "sharekhan": "https://newtrade.sharekhan.com/skweb/",
    "axis": "https://login.axisdirect.in/",
    "aliceblue": "https://bot.aliceblueonline.com/reports/trade-book",
    "nuvama": "https://www.nuvamawealth.com/reports/transaction-history",
}

STEPS = {
    "zerodha": [
        "Open Console, then Reports, then Tradebook.",
        "Pick a segment (Equity, then F&O, Currency or Commodity) and a date range.",
        "Download it as CSV or Excel. If Console limits the dates, download one file per year.",
        "Drop them all here.",
    ],
    # Changed by hand for TICKET-1304: signed in comments 18614 and 18615.
    "dhan": [
        # Changed by hand for TICKET-1457: Dhan Web as walked on 25 Dec 2026 (Statements &
        # Reports opens Journal by Dhan in a new tab); D9 on that ticket.
        # Changed again for TICKET-1457: Dhan shows a round initial, not a name (25 Dec walk).
        "On Dhan Web, open your profile (the round initial at the top right, or "
        "web.dhan.co/index/profile). In its left menu, tap Statements & Reports. Journal by Dhan "
        "opens in a new tab.",
        "In its left menu, open Statements & Reports, then Equity & F&O, then Global Transactions.",
        "Choose the financial year (like FY 2026 - 27) and the dates, then tap CSV above the "
        "table.",
        "Drop the files here, one for each financial year.",
    ],
    "groww": [
        "Open Profile, then Reports.",
        "Download the stocks order history, and the F&O one if you trade F&O, for each year.",
        "Drop them all here.",
    ],
    "upstox": [
        "Log in; you land on Reports, then Trade.",
        "Pick the segment and the dates, then Download XLSX. The PDF can't be read.",
        "Drop the files here, one for each range.",
    ],
    "angelone": [
        "Open Trades and Charges. The Ledger is money in and out, not trades.",
        "Pick Week, 15 Days, Month, 3 Months or Custom.",
        "Download Trade History. Repeat for each period.",
    ],
    "fyers": [
        "On Reports, then Trade Book, pick the financial year at the top right.",
        "Tap the download icon just left of the year.",
        "Repeat for each earlier year, then drop them all here.",
    ],
    "kotak": [
        "Open Profile, then Statements, then Transaction Statement.",
        "On the Equity tab, pick a year under Select Year. If it says there are too many "
        "records, pick a quarter; a custom range stops at 90 days.",
        "Download CSV or EXCEL. Repeat on the Derivative tab for F&O.",
    ],
    # 1288: Sahi stays upload-closed (rikk's ruling on 1283, comment 18529), so its guide no
    # longer tells him to drop its P&L statements here.
    "sahi": [],
    # 5paisa, Motilal Oswal and Sharekhan changed by hand: refreshed on 19 Dec 2026, words
    # signed on the registry's own ticket.
    "5paisa": [
        "Open Trade Report, then Transactions. In the app, it is your profile icon, then "
        "Reports & Statements.",
        "Set the dates.",
        "Download it as Excel, not PDF. The P&L and Tax Report are not the trade list.",
    ],
    "motilal": [
        "In Riise Web, open Reports.",
        "Under Stock, open P&L Report. Not Trade History: it leaves out the strike and expiry "
        "of F&O trades.",
        "Set Duration to one financial year and tap Apply.",
        "Tap the download icon to save the Excel file. Repeat for each year.",
    ],
    "paytm": [
        "Open Statements, then Trade Book.",
        "Pick Equity or F&O and a date range.",
        "Choose Email; the Excel file arrives by email.",
        "Drop it here.",
    ],
    "sharekhan": [
        "Open Reports, then Transaction Reports, then Equity, then Trade Listing Summary.",
        "Download Excel. If it saves as .xls, save it again as .xlsx or CSV.",
        "For F&O: Transaction Reports, then FNO, then Trade List.",
        # The caution is a step of its own (1305); since 1288 Sharekhan has a drop box (read
        # from the columns he confirms), so the "Drop the files here." step shows too.
        "The Ledger, Scrip and Bill Summaries are not the trade list.",
        "Drop the files here.",
    ],
    "axis": [
        "In Swift Trade, open Reports, then Equity Reports, then Trade Details (Trade Details "
        "F&O for F&O).",
        "Set the dates and tap View Report: up to 365 days after market hours, 15 during them.",
        "Export to Excel.",
    ],
    "aliceblue": [
        "In the back office, open Reports, then Trade Book.",
        "Pick the segment and the dates.",
        "Download it.",
    ],
    "nuvama": [
        "Open Reports, then Transaction History.",
        "Set the dates, then Download as Excel, not PDF.",
        "Drop it here.",
    ],
}
OTHER_STEPS = [
    "Open your broker's reports or back office.",
    "Find the tradebook: every trade, not the P&L or the ledger, as CSV or Excel.",
    "Drop the files here.",
]
NOTES = {
    # Changed by hand for TICKET-1304: Dhan Web does give a download (comment 18614).
    # Changed by hand: both Dhan files can be dropped together (D9, comment 18648).
    "dhan": (
        # Changed by hand for TICKET-1457: names the file and says it has no trade times.
        "Dhan's Global Transactions file has one line for each contract on each day, with "
        "Dhan's own charges, but no trade times. A TRADE_HISTORY_CSV file you downloaded "
        "before still works: drop both together, and for the days it covers, its times are "
        "used."
    ),
    "sahi": "Sahi has no tradebook: it sends P&L statements by email.",
}
LAST_LINE = (
    "If your broker limits the dates, download one file per year or segment and drop them all "
    "together."
)
KEEP = "Keep these files. Once Scope reads files from {name}, you can add them all at once."
ASK = "Ask Scope to read {name}"
ASKED = "Asked. Every ask is counted when we choose the next broker to read."
BLOCKED = "Your browser kept {name} from opening."


def said(html: str) -> str:
    html = re.sub(r"<(script|style)\b.*?</\1>", " ", html, flags=re.DOTALL)
    return " ".join(unescape(re.sub(r"<[^>]+>", " ", html)).split())


def main_of(html: str) -> str:
    return html.split("<main", 1)[1].split("</main>", 1)[0]


def guide_of(html: str) -> str:
    found = re.search(r'<section class="guide"[^>]*>(.*?)</section>', html, re.DOTALL)
    assert found, "the page has no export guide"
    return found.group(1)


def steps_of(html: str) -> list[str]:
    listed = re.search(r'<ol class="guide__steps[^"]*">(.*?)</ol>', guide_of(html), re.DOTALL)
    if not listed:
        return []
    return [said(i) for i in re.findall(r"<li[^>]*>(.*?)</li>", listed.group(1), re.DOTALL)]


def tab(client, key: str, name: str | None = None) -> str:
    # Changed by hand for 1334: mode=upload is how step 1 opens the Upload tab; a link with the
    # broker alone opens Connect where Connect is open to him (Dhan, for this account).
    query = f"broker={key}" + (f"&name={name}" if name else "") + "&mode=upload"
    page = client.get(f"/upload?{query}")
    assert page.status_code == 200
    return page.text


def drop_zone(html: str) -> str | None:
    found = re.search(r'<input[^>]*class="[^"]*upload__input[^"]*"[^>]*>', html)
    return found.group(0) if found else None


# ---------- gate 1: the tab, the drop zone and the guide card ----------


@pytest.mark.parametrize("key", list(STEPS))
def test_each_broker_has_its_own_guide_with_its_steps(client, key):
    html = tab(client, key)
    name = brokers.BY_KEY[key].name
    text = said(main_of(html))
    assert f"Add your {name} trades" in text
    guide = said(guide_of(html))
    # Changed by hand for TICKET-1457: Dhan's guide names the Global Transactions file.
    title = (
        "Download your Dhan Global Transactions file"
        if key == "dhan"
        else f"Export your {name} tradebook"
    )
    assert title in guide
    assert steps_of(html) == STEPS[key]
    if STEPS[key]:
        assert f"{len(STEPS[key])} steps · about two minutes" in guide
        assert LAST_LINE in guide
    if key in NOTES:
        assert NOTES[key] in guide


@pytest.mark.parametrize("key", list(OPEN))
def test_open_goes_to_the_brokers_own_report_page_in_a_new_tab(client, key):
    name = brokers.BY_KEY[key].name
    link = re.search(r'<a\b[^>]*class="[^"]*guide__open[^"]*"[^>]*>(.*?)</a>', tab(client, key))
    assert link, key
    assert said(link.group(1)) == f"Open {name}"
    tag = link.group(0)
    assert f'href="{OPEN[key]}"' in tag
    assert 'target="_blank"' in tag
    assert 'rel="noopener noreferrer"' in tag


def test_another_brokers_guide_is_scopes_own_and_has_no_open_button(client):
    html = tab(client, "other", "Hill Securities")
    assert "Add your Hill Securities trades" in said(main_of(html))
    assert "Export your Hill Securities tradebook" in said(guide_of(html))
    assert steps_of(html) == OTHER_STEPS
    assert "guide__open" not in html


@pytest.mark.parametrize("key", ["dhan", "groww"])
def test_a_reader_broker_takes_several_csv_or_xlsx_files_at_once(client, key):
    zone = drop_zone(tab(client, key))
    assert zone is not None
    assert " multiple" in zone
    accept = re.search(r'accept="([^"]+)"', zone).group(1)
    assert ".csv" in accept and ".xlsx" in accept
    assert "When did you download this file?" in said(main_of(tab(client, key)))


def test_the_guide_sits_beside_the_drop_zone_in_one_tab(client):
    html = tab(client, "groww")
    found = re.search(
        r'<div class="upload-tab">(.*?)</div>\s*<!-- /upload-tab -->', html, re.DOTALL
    )
    assert found, "the drop zone and the guide share one tab"
    inside = found.group(1)
    assert "upload__input" in inside and 'class="guide"' in inside


# ---------- gate 3: a broker Scope can't read yet ----------
# Since 1288 (rikk's ruling on 1283, comment 18529) a broker with no checked reader takes its
# file, read from the columns the trader confirms; only Sahi, whose file is no list of trades,
# has no drop zone. The line and the ask stay.


@pytest.mark.parametrize("key", ["upstox", "angelone", "kotak"])
def test_a_broker_with_no_reader_has_one_line_its_guide_and_its_ask(client, key):
    html = tab(client, key)
    name = brokers.BY_KEY[key].name
    assert drop_zone(html) is not None, "read from the columns he confirms (1288)"
    assert f"Scope has no checked reader for {name}'s file yet." in said(main_of(html))
    assert steps_of(html) == STEPS[key], "the guide stays so he knows what to have ready"
    assert ASK.format(name=name) in said(main_of(html))


def test_sahi_has_no_drop_zone(client):
    html = tab(client, "sahi")
    assert drop_zone(html) is None
    assert ASK.format(name="Sahi") in said(main_of(html))


def test_the_other_broker_has_its_ask_too(client):
    html = tab(client, "other", "Hill Securities")
    assert ASK.format(name="Hill Securities") in said(main_of(html))


def _ask(client, **data):
    data.setdefault("csrf_token", token_for(client))
    return client.post("/upload/ask", data=data, follow_redirects=False)


def test_one_tap_records_the_ask_for_the_admin_page_and_says_so(client, engine):
    response = _ask(client, broker="kotak")
    assert response.status_code == 303
    # Changed by hand for 1334: the ask comes back to the Upload tab.
    assert response.headers["location"] == "/upload?broker=kotak&mode=upload&asked=1"
    with make_session(engine) as sess:
        rows = sess.scalars(select(m.BrokerAsked).where(m.BrokerAsked.tapped.is_(True))).all()
        assert [(r.broker_key, r.name) for r in rows] == [("kotak", None)]
        assert ("Kotak Securities", 1) in admin_view.broker_taps(sess)
    after = said(main_of(client.get(response.headers["location"]).text))
    assert ASKED in after
    assert ASK.format(name="Kotak Securities") not in after


def test_a_typed_name_is_asked_for_as_typed_and_a_reader_broker_is_not(client, engine):
    assert _ask(client, broker="other", name="Hill Securities").status_code == 303
    assert _ask(client, broker="dhan").status_code == 400
    assert _ask(client, broker="zerodha").status_code == 400, "Zerodha's file is read (1281)"
    assert _ask(client, broker="nonsense").status_code == 400
    with make_session(engine) as sess:
        taps = [
            (r.broker_key, r.name)
            for r in sess.scalars(select(m.BrokerAsked).where(m.BrokerAsked.tapped.is_(True)))
        ]
    assert taps == [(None, "Hill Securities")]


def test_the_ask_needs_the_form_token(client):
    assert _ask(client, broker="zerodha", csrf_token="wrong").status_code == 403


def test_a_file_posted_for_a_broker_with_no_reader_is_not_read_before_its_columns(client, engine):
    """1288: it waits for the trader to confirm its columns; nothing is read until he has."""
    with make_session(engine) as sess:
        before = sess.scalar(select(m.Import.id).order_by(m.Import.id.desc()).limit(1))
    unknown = b"Contract,B/S,Traded Qty,Trade Price,Trade Date Time\nRELIANCE,B,1,1.00,x\n"
    response = client.post(
        "/upload",
        data={"csrf_token": token_for(client), "broker": "kotak"},
        files=[("file", ("tradebook.csv", unknown, "text/csv"))],
        follow_redirects=False,
    )
    assert response.status_code == 303
    assert response.headers["location"].startswith("/upload/columns/")
    with make_session(engine) as sess:
        assert sess.scalar(select(m.Import.id).order_by(m.Import.id.desc()).limit(1)) == before


# ---------- gate 4: "Guide me" beside Scope, and when the browser blocks it ----------


def test_guide_me_opens_the_broker_from_his_tap_and_says_when_the_browser_blocks_it(client):
    html = tab(client, "zerodha")
    button = re.search(r"<button\b[^>]*data-guide-me[^>]*>(.*?)</button>", html, re.DOTALL)
    assert button, "there is a Guide me button"
    assert said(button.group(1)) == "Guide me"
    assert " hidden" in button.group(0), "without a script there is only the plain link"
    assert f'data-url="{OPEN["zerodha"]}"' in button.group(0)
    blocked = re.search(
        r'<p\b[^>]*class="[^"]*guide__blocked[^"]*"[^>]*>(.*?)</p>', html, re.DOTALL
    )
    assert blocked and " hidden" in blocked.group(0)
    assert BLOCKED.format(name="Zerodha") in said(blocked.group(1))
    assert f'href="{OPEN["zerodha"]}"' in blocked.group(1)
    assert "Open it here" in said(blocked.group(1))
    script = "".join(re.findall(r"<script\b[^>]*>(.*?)</script>", html, re.DOTALL))
    assert "window.open(" in script and "opener = null" in script
    assert "matchMedia" in script, "a phone keeps the plain link"


def test_on_a_phone_the_link_leaves_scope_open_with_the_broker_kept(client):
    """A new tab keeps Scope's tab, its address (the broker) and any files already chosen."""
    html = tab(client, "groww")
    link = re.search(r'<a\b[^>]*class="[^"]*guide__open[^"]*"[^>]*>', html).group(0)
    assert 'target="_blank"' in link
    form = re.search(r'<form class="upload"[^>]*>(.*?)</form>', html, re.DOTALL).group(1)
    assert '<input type="hidden" name="broker" value="groww">' in form


# ---------- gate 5: a live connection is pointed to ----------


def test_no_pointer_while_no_connection_is_live(client):
    # Changed by hand for 1335: Zerodha's Connect is open on main, so its card has the one-off
    # box; Angel One connects to nothing, so its card never says an upload is a one-off.
    assert "is a one-off" not in said(main_of(tab(client, "angelone")))


def test_a_live_connection_gets_one_pointer_line(client):
    # Changed by hand for 1335: the pointer keyed on ``Broker.connect`` (which nothing set) is
    # the upload card's one-off box now, keyed on where Connect is open to him; Dhan's is, for
    # this development account. Its words are pinned in test_upload_card.py.
    html = tab(client, "dhan")
    assert said(main_of(html)).count("An upload is a one-off") == 1
    assert 'href="/connect/dhan">Go to Connect broker</a>' in html


# ---------- gate 2: several files, one record, nothing twice, nothing overwritten ----------

HEADER = (
    "Date,Time,Name,Buy/Sell,Order,Exchange,Segment,Quantity/Lot,Trade Price,Trade Value,Status"
)
# Made-up trades in the repo's made-up contract (data/fixtures/duplicates/clean.csv) and in
# shares. October: two option round trips and one in shares. November: one option round trip.
OCT_OPTIONS = [
    "2026-10-14,09:20:01,WIDGETOIL 19 NOV 5000 CALL,BUY,INTRADAY,MCX,Commodity,100,52.00,5200.00,Traded",
    "2026-10-14,10:11:30,WIDGETOIL 19 NOV 5000 CALL,SELL,INTRADAY,MCX,Commodity,100,52.15,5215.00,Traded",
    "2026-10-14,13:40:07,WIDGETOIL 19 NOV 5000 CALL,BUY,INTRADAY,MCX,Commodity,200,51.90,10380.00,Traded",
    "2026-10-14,14:55:44,WIDGETOIL 19 NOV 5000 CALL,SELL,INTRADAY,MCX,Commodity,200,52.05,10410.00,Traded",
]
OCT_SHARES = [
    "2026-10-20,10:00:00,RELIANCE,BUY,DELIVERY,NSE,Equity,10,2500.00,25000.00,Traded",
    "2026-10-23,10:00:00,RELIANCE,SELL,DELIVERY,NSE,Equity,10,2600.00,26000.00,Traded",
]
NOV_OPTIONS = [
    "2026-11-12,09:30:00,WIDGETOIL 17 DEC 5000 CALL,BUY,INTRADAY,MCX,Commodity,100,50.00,5000.00,Traded",
    "2026-11-12,11:00:00,WIDGETOIL 17 DEC 5000 CALL,SELL,INTRADAY,MCX,Commodity,100,51.00,5100.00,Traded",
]


def _file(rows: list[str]) -> bytes:
    return ("\n".join([HEADER, *rows]) + "\n").encode()


WHOLE = _file(OCT_OPTIONS + OCT_SHARES + NOV_OPTIONS)
EARLY = _file(OCT_OPTIONS + OCT_SHARES)
LATE = _file(NOV_OPTIONS)
SHARES_ONLY = _file(OCT_SHARES)
DERIVS_ONLY = _file(OCT_OPTIONS + NOV_OPTIONS)
# A year earlier: one round trip in shares, bought at 2,500 and sold at 2,600, ten shares, so
# its gross is (2,600 - 2,500) x 10 = 1,000.
YEAR_BEFORE = _file(
    [
        "2025-02-03,10:00:00,RELIANCE,BUY,DELIVERY,NSE,Equity,10,2500.00,25000.00,Traded",
        "2025-02-07,10:00:00,RELIANCE,SELL,DELIVERY,NSE,Equity,10,2600.00,26000.00,Traded",
    ]
)


@pytest.fixture()
def fresh(engine):
    """rikk, signed up and consented with nothing uploaded; "other" is signed up beside him."""
    return worlds.client_of(worlds.TWO_TRADERS, engine)


def drop(client, *files: tuple[str, bytes], broker: str = "dhan"):
    return client.post(
        "/upload",
        data={"csrf_token": token_for(client), "broker": broker},
        files=[("file", (name, content, "text/csv")) for name, content in files],
        follow_redirects=False,
    )


def latest(engine) -> m.Import:
    with make_session(engine) as sess:
        return sess.scalars(select(m.Import).order_by(m.Import.id.desc())).first()


def trips(engine, imp: m.Import) -> list[tuple]:
    with make_session(engine) as sess:
        rows = sess.scalars(select(m.Trip).where(m.Trip.import_id == imp.id)).all()
        return sorted((t.symbol, t.segment, str(t.gross)) for t in rows)


def files_of(engine, imp: m.Import) -> list[str]:
    import json

    with make_session(engine) as sess:
        ids = json.loads(imp.reads_files) if imp.reads_files else [imp.raw_file_id]
        return [sess.get(m.RawFile, i).original_name for i in ids]


def whole_alone(engine, app) -> list[tuple]:
    """The reference: the whole sample, uploaded alone by another trader."""
    other = worlds.log_in(app, "other")
    assert drop(other, ("whole.csv", WHOLE)).status_code == 303
    return trips(engine, latest(engine))


def test_two_files_of_different_months_dropped_together_are_the_whole_record(fresh, engine):
    reference = whole_alone(engine, fresh.app)
    assert drop(fresh, ("early.csv", EARLY), ("late.csv", LATE)).status_code == 303
    record = latest(engine)
    assert trips(engine, record) == reference
    assert files_of(engine, record) == ["early.csv", "late.csv"]


def test_shares_and_derivatives_dropped_together_are_the_whole_record(fresh, engine):
    reference = whole_alone(engine, fresh.app)
    assert drop(fresh, ("eq.csv", SHARES_ONLY), ("fno.csv", DERIVS_ONLY)).status_code == 303
    assert trips(engine, latest(engine)) == reference


def test_an_overlapping_file_dropped_with_the_whole_counts_nothing_twice(fresh, engine):
    reference = whole_alone(engine, fresh.app)
    assert drop(fresh, ("whole.csv", WHOLE), ("early.csv", EARLY)).status_code == 303
    assert trips(engine, latest(engine)) == reference


def test_a_year_earlier_adds_its_one_trade(fresh, engine):
    reference = whole_alone(engine, fresh.app)
    assert drop(fresh, ("2025.csv", YEAR_BEFORE), ("2026.csv", WHOLE)).status_code == 303
    record = trips(engine, latest(engine))
    assert len(record) == len(reference) + 1
    assert ("RELIANCE", "EQ", "1000.00") in record or ("RELIANCE", "EQ", "1000") in record


def test_a_later_file_on_its_own_keeps_the_earlier_months(fresh, engine):
    """A trade already in his record is never overwritten: a file of other months adds to it."""
    reference = whole_alone(engine, fresh.app)
    assert drop(fresh, ("early.csv", EARLY)).status_code == 303
    assert drop(fresh, ("late.csv", LATE)).status_code == 303
    record = latest(engine)
    assert trips(engine, record) == reference
    assert files_of(engine, record) == ["early.csv", "late.csv"]


def test_files_from_two_brokers_in_one_drop_are_refused_and_nothing_is_read(fresh, engine):
    from scripts import make_groww_fixture as groww

    response = drop(fresh, ("dhan.csv", WHOLE), ("groww.xlsx", groww.build()))
    assert response.status_code == 400
    assert "come from different brokers" in said(response.text)
    assert latest(engine) is None or latest(engine).trader_id != _id(engine, worlds.LOGIN_ID)


def test_more_files_than_the_day_allows_are_refused_before_reading(fresh, engine, monkeypatch):
    from services.production.journal import constants as k

    monkeypatch.setattr(k, "UPLOADS_PER_ACCOUNT_PER_DAY", 1)
    response = drop(fresh, ("early.csv", EARLY), ("late.csv", LATE))
    assert response.status_code == 429


def test_one_file_still_uploads_as_before(fresh, engine):
    assert drop(fresh, ("whole.csv", WHOLE)).status_code == 303
    assert files_of(engine, latest(engine)) == ["whole.csv"]


def _id(engine, login_id: str) -> int:
    with make_session(engine) as sess:
        return sess.scalar(select(m.Trader.id).where(m.Trader.login_id == login_id))


# ---------- what must never appear ----------

ABSOLUTE_ASSET = re.compile(
    r"""(?:src|action)\s*=\s*["'](https?:)?//|<link\b[^>]*href\s*=\s*["'](https?:)?//""", re.I
)


@pytest.mark.parametrize("key", [*OPEN, "other"])
def test_the_tab_fetches_nothing_from_a_broker_and_links_only_to_its_own_page(client, key):
    html = tab(client, key, "Hill Securities" if key == "other" else None)
    assert not ABSOLUTE_ASSET.search(html)
    for href in re.findall(r"""href\s*=\s*["'](https?:[^"']+)["']""", html):
        assert href == OPEN.get(key) or href.startswith("https://plusev.in"), href


def test_one_traders_tab_shows_nothing_of_another_traders_files(fresh, engine):
    drop(fresh, ("Secret Name 2026.csv", WHOLE))
    other = worlds.log_in(fresh.app, "other")
    assert "Secret Name 2026" not in tab(other, "dhan")
