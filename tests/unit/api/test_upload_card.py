"""TICKET-1335: the Upload tradebook tab is one card with a drop box, and the export steps beside it.

Gate 1 (tests): the card, the chip, the one-off box only where Connect is open to him (the brokers
that connect), the fresh-export line for the rest, the button's count words, the panel's
footnote. Gate 2: at phone width the panel stacks under the card. Gate 3: D9 for every new
sentence, signed on the ticket.

The one-off box follows the same switch as the Connect tab (``brokers.connect_page``), never the
broker's name alone. Since the ruling of 20 Dec 2026 (comment 18773) Connect is open to every
trader for a broker the reviewed consent in force names, so a real trader sees the box for Dhan;
a broker that consent does not name, or a consent still in draft, leaves the fresh-export line.

Every sentence below is typed from the D9 request on this ticket, never read back from
brokers.py, the route modules or the template. The panel's footnote is the guide's last line,
already D9-signed on 1272. The files are made up: the repo's synthetic samples and one-line
headers written here.
"""

from __future__ import annotations

import dataclasses
import re
from html import unescape
from pathlib import Path

import pytest
from sqlalchemy import func, select, update

from services.production.accounts import consent as cs
from services.production.api import brokers
from services.production.db import models as m
from services.production.db.session import make_session
from tests.helpers import worlds
from tests.helpers.form_token import token_for

# ---------- the words, typed from the D9 request ----------

CARD_TITLE = "Upload your {name} tradebook"
CARD_SUB = "CSV or Excel, shares and F&O, as many files as you have."
DROP_TITLE = "Drop your {name} files here"
CHIP = "More than one file? Drop them in together"
TOGETHER = (
    "A file for each year or segment is fine: Scope reads them together, and your earlier "
    "{name} trades stay in your record."
)
CHOOSE = "Choose files"
HELP = (
    "CSV or Excel (.xlsx), up to 10 MB in all. If a file is from a broker Scope reads, it is "
    "read as that broker's file."
)
ONE_OFF = (
    "An upload is a one-off: after each trading session you'd upload a fresh file. Connect "
    "{name} and Scope fetches your trades from it instead."
)
ONE_OFF_LINK = "Go to Connect broker"
FRESH = "To keep your record current, upload a fresh {name} tradebook after each trading session."
BUTTON_ONE = "Read my {name} tradebook"
# Changed by hand for TICKET-1457: Dhan has no file called a tradebook, so its card, button and
# guide title name the Global Transactions file (390 px read, 25 Dec 2026; D9 on that ticket).
NAMED = {
    "dhan": (
        "Upload your Dhan Global Transactions file",
        "Read my Dhan file",
        "Download your Dhan Global Transactions file",
    )
}
BUTTON_MANY = "Read my {n} {name} files"
NO_FILE = "Choose a file first. Nothing was added."
REPORT_TAIL = "It isn't a tradebook: export the tradebook from your broker instead."
# The panel's footnote: the guide's last line, D9-signed on 1272 (comment 18499).
FOOTNOTE = (
    "If your broker limits the dates, download one file per year or segment and drop them all "
    "together."
)
DATE_LABEL = "When did you download this file?"
DATE_HINT = "Your last trading day gets its Journal only if you downloaded the file after that day."

# The cards whose Connect is open on main: the consent in force (3.1) names them and their
# connect pages are built. Upstox is read-first: its Connect opens once Scope reads its file.
OPEN = ["zerodha", "dhan", "groww", "fyers"]
PAGES = {key: f"/connect/{key}" for key in [*OPEN, "upstox"]}
NAMES = {
    "zerodha": "Zerodha",
    "dhan": "Dhan",
    "upstox": "Upstox",
    "groww": "Groww",
    "angelone": "Angel One",
    "fyers": "Fyers",
}


# ---------- helpers ----------


def said(html: str) -> str:
    html = re.sub(r"<(script|style)\b.*?</\1>", " ", html, flags=re.DOTALL)
    return " ".join(unescape(re.sub(r"<[^>]+>", " ", html)).split())


def main_of(html: str) -> str:
    return html.split("<main", 1)[1].split("</main>", 1)[0]


def tab(client, key: str, name: str | None = None) -> str:
    query = f"broker={key}" + (f"&name={name}" if name else "") + "&mode=upload"
    page = client.get(f"/upload?{query}")
    assert page.status_code == 200
    return page.text


def card_of(html: str) -> str:
    found = re.search(
        r'<section class="card card--white upload-box"[^>]*>(.*?)</section>', html, re.DOTALL
    )
    assert found, "the drop box sits in a card"
    return found.group(1)


def panel_of(html: str) -> str:
    found = re.search(r'<section class="guide"[^>]*>(.*?)</section>', html, re.DOTALL)
    assert found, "the page has no export guide"
    return found.group(1)


def drop_of(html: str) -> str:
    found = re.search(r'<label class="upload-drop"[^>]*>(.*?)</label>', card_of(html), re.DOTALL)
    assert found, "the card has a drop box"
    return found.group(1)


def one_off_of(html: str) -> str | None:
    found = re.search(r'<p class="[^"]*upload-box__one-off[^"]*"[^>]*>(.*?)</p>', html, re.DOTALL)
    return found.group(1) if found else None


def submit_of(html: str) -> str:
    found = re.search(r"<button\b[^>]*data-upload-button[^>]*>.*?</button>", card_of(html), re.S)
    assert found, "the card's button names the broker"
    return found.group(0)


def in_draft(monkeypatch):
    """The consent in force as a draft: not yet reviewed, so Connect is open to no real trader."""
    monkeypatch.setattr(cs, "BROKER_PULL", dataclasses.replace(cs.BROKER_PULL, reviewed=False))


def upstox_unread(monkeypatch):
    """Upstox is read-first: its Connect opens only once Scope reads its file, so here it does not."""
    monkeypatch.setattr(brokers, "READABLE", brokers.READABLE - {"Upstox"})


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


def imports(engine) -> int:
    with make_session(engine) as sess:
        return sess.scalar(select(func.count()).select_from(m.Import)) or 0


# ---------- the card ----------


@pytest.mark.parametrize("key", list(NAMES))
def test_the_card_names_the_broker_with_its_sub_line(client, key):
    card = said(card_of(tab(client, key)))
    title = NAMED[key][0] if key in NAMED else CARD_TITLE.format(name=NAMES[key])
    assert card.startswith(title + " " + CARD_SUB)


def test_guide_me_sits_in_the_card_and_the_open_button_in_the_panel(client):
    html = tab(client, "zerodha")
    assert "data-guide-me" in card_of(html)
    assert "data-guide-me" not in panel_of(html)
    assert "guide__open" in panel_of(html) and "guide__open" not in card_of(html)


def test_a_typed_broker_has_its_card_and_no_guide_me(client):
    html = tab(client, "other", "Hill Securities")
    assert said(card_of(html)).startswith(CARD_TITLE.format(name="Hill Securities"))
    assert re.search(r"<button\b[^>]*data-guide-me", html) is None


def test_sahi_has_no_card(client):
    assert "upload-box" not in tab(client, "sahi")


# ---------- the drop box ----------


@pytest.mark.parametrize("key", ["dhan", "angelone", "fyers"])
def test_the_drop_box_says_its_words_in_order(client, key):
    name = NAMES[key]
    words = said(drop_of(tab(client, key)))
    expected = [DROP_TITLE.format(name=name), CHIP, TOGETHER.format(name=name), CHOOSE]
    at = [words.find(w) for w in expected]
    assert -1 not in at, (words, expected)
    assert at == sorted(at)


def test_the_drop_box_is_the_file_input_itself_so_it_works_without_a_script(client):
    zone = drop_of(tab(client, "dhan"))
    field = re.search(r"<input\b[^>]*>", zone).group(0)
    assert 'type="file"' in field and 'name="file"' in field
    assert " multiple" in field and " required" in field
    from services.production.api import file_accept

    assert f'accept="{file_accept.ACCEPT}"' in field


def test_no_xls_is_offered_since_no_reader_takes_one(client):
    """Checked on the branch's base: no reader opens an .xls workbook (only .xlsx through the
    workbook reader), so the picker does not offer the extension."""
    field = re.search(r"<input\b[^>]*>", drop_of(tab(client, "dhan"))).group(0)
    assert ".xls," not in field and not field.split('accept="')[1].startswith(".xls,")


def test_the_help_line_sits_under_the_drop_box(client):
    card = said(card_of(tab(client, "groww")))
    assert HELP in card
    assert card.index(CHOOSE) < card.index(HELP)


def test_the_download_date_stays_in_the_card_with_its_hint(client):
    card = card_of(tab(client, "dhan"))
    assert DATE_LABEL in said(card) and DATE_HINT in said(card)
    date = re.search(r'<input\b[^>]*name="export_date"[^>]*>', card).group(0)
    assert 'type="date"' in date and " required" in date


# ---------- the one-off box and the fresh-export line ----------


@pytest.mark.parametrize("key", OPEN)
def test_where_connect_is_open_the_card_says_an_upload_is_a_one_off(client, key):
    html = tab(client, key)
    box = one_off_of(card_of(html))
    assert box is not None, key
    assert said(box) == ONE_OFF.format(name=NAMES[key]) + " " + ONE_OFF_LINK
    link = re.search(r'<a\b[^>]*href="([^"]+)"[^>]*>', box).group(1)
    assert unescape(link) == PAGES[key], "the link goes where the Connect tab goes"
    assert FRESH.format(name=NAMES[key]) not in said(main_of(html))


@pytest.mark.parametrize("key", ["angelone"])
def test_an_upload_only_broker_gets_the_fresh_export_line_and_no_box(client, key):
    html = tab(client, key)
    assert one_off_of(html) is None
    assert said(main_of(html)).count(FRESH.format(name=NAMES[key])) == 1
    assert "one-off:" not in said(main_of(html))


def test_a_typed_broker_gets_the_fresh_export_line(client):
    html = tab(client, "other", "Hill Securities")
    assert one_off_of(html) is None
    assert FRESH.format(name="Hill Securities") in said(card_of(html))


def test_a_read_first_broker_gets_the_box_only_once_scope_reads_its_file(client, monkeypatch):
    upstox_unread(monkeypatch)
    html = tab(client, "upstox")
    assert one_off_of(html) is None
    assert FRESH.format(name="Upstox") in said(card_of(html))


def test_a_real_trader_sees_the_one_off_box_where_connect_is_open_to_him(client, engine):
    """Ruling of 20 Dec 2026 (comment 18773): Connect is open to every trader for a broker the
    reviewed consent in force names, so a real trader sees Dhan's box."""
    real(client, engine)
    html = tab(client, "dhan")
    box = one_off_of(card_of(html))
    assert box is not None
    assert said(box) == ONE_OFF.format(name="Dhan") + " " + ONE_OFF_LINK
    assert FRESH.format(name="Dhan") not in said(main_of(html))
    for key in OPEN:
        assert one_off_of(tab(client, key)) is not None, key


def test_a_real_trader_sees_the_fresh_line_for_a_broker_the_consent_does_not_name(client, engine):
    real(client, engine)
    html = tab(client, "angelone")
    assert one_off_of(html) is None
    assert FRESH.format(name="Angel One") in said(card_of(html))


def test_a_real_trader_sees_the_fresh_line_while_the_consent_is_a_draft(
    client, engine, monkeypatch
):
    in_draft(monkeypatch)
    real(client, engine)
    for key in OPEN:
        html = tab(client, key)
        assert one_off_of(html) is None, key
        assert FRESH.format(name=NAMES[key]) in said(card_of(html)), key


def test_the_dormant_pointer_is_gone(client, monkeypatch):
    """The 1272 pointer keyed on ``Broker.connect``, which nothing sets; the one-off box takes
    its place, keyed on where Connect is open to him."""
    live = dataclasses.replace(brokers.BY_KEY["angelone"], connect=True)
    monkeypatch.setitem(brokers.BY_KEY, "angelone", live)
    text = said(main_of(tab(client, "angelone")))
    assert "This file is a one-off." not in text
    assert one_off_of(tab(client, "angelone")) is None


# ---------- the button ----------


@pytest.mark.parametrize("key", ["dhan", "fyers"])
def test_the_button_names_the_broker_and_carries_its_count_words(client, key):
    button = submit_of(tab(client, key))
    name = NAMES[key]
    one = NAMED[key][1] if key in NAMED else BUTTON_ONE.format(name=name)
    assert said(button) == one
    assert unescape(re.search(r'data-one="([^"]+)"', button).group(1)) == one
    many = unescape(re.search(r'data-many="([^"]+)"', button).group(1))
    assert many == BUTTON_MANY.format(n="{n}", name=name)
    assert " disabled" not in button, "without a script the button is live"
    assert 'type="submit"' in button


def test_the_script_waits_for_a_file_and_counts_them(client):
    html = tab(client, "dhan")
    script = "".join(re.findall(r"<script\b[^>]*>(.*?)</script>", html, re.DOTALL))
    assert "data-upload-button" in script
    assert ".disabled" in script, "the button waits until a file is chosen"
    assert "data-many" in script and "{n}" in script
    assert "dataTransfer" in script, "a drop on the box fills the file input"


def test_the_server_refuses_an_upload_with_no_file_in_plain_words(client, engine):
    before = imports(engine)
    response = client.post(
        "/upload",
        data={"csrf_token": token_for(client), "broker": "dhan"},
        files=[("file", ("", b"", "application/octet-stream"))],
        follow_redirects=False,
    )
    assert response.status_code == 400
    assert NO_FILE in said(main_of(response.text))
    assert "detail" not in response.text[:20]
    assert imports(engine) == before


def test_the_server_refuses_a_form_with_no_file_part_in_plain_words(client, engine):
    before = imports(engine)
    response = client.post(
        "/upload",
        data={"csrf_token": token_for(client), "broker": "dhan"},
        follow_redirects=False,
    )
    assert response.status_code == 400
    assert NO_FILE in said(main_of(response.text))
    assert imports(engine) == before


# ---------- the panel ----------


@pytest.mark.parametrize("key", ["dhan", "zerodha", "fyers", "angelone"])
def test_the_panel_ends_with_its_footnote(client, key):
    panel = panel_of(tab(client, key))
    foot = re.search(r'<p class="[^"]*guide__foot[^"]*"[^>]*>(.*?)</p>', panel, re.DOTALL)
    assert foot and said(foot.group(1)) == FOOTNOTE
    assert panel.rstrip().endswith("</p>") and panel.rindex("guide__foot") > panel.rindex("</ol>")
    title = NAMED[key][2] if key in NAMED else f"Export your {NAMES[key]} tradebook"
    assert title in said(panel)


def test_the_card_comes_before_the_panel_in_one_tab(client):
    html = tab(client, "dhan")
    found = re.search(r'<div class="upload-tab">(.*?)</div>\s*<!-- /upload-tab -->', html, re.S)
    assert found
    inside = found.group(1)
    assert inside.index("upload-box") < inside.index('class="guide"')


# ---------- gate 2: phone width ----------


def test_at_phone_width_the_panel_stacks_under_the_card():
    css = Path("services/production/api/static/css/pages/upload-tab.css").read_text()
    base = css.split("@media", 1)[0]
    assert re.search(r"\.upload-tab\s*\{[^}]*display:\s*grid", base)
    assert "grid-template-columns" not in re.search(r"\.upload-tab\s*\{([^}]*)\}", base).group(1)
    wide = re.search(r"@media \(min-width: 900px\)\s*\{([^@]*)\}", css).group(1)
    assert "grid-template-columns" in wide
    assert re.search(r"\.upload-tab\s*>\s*\*\s*\{[^}]*min-width:\s*0", css), "no sideways scroll"


# ---------- wrong files, said plainly ----------

REPORTS = {
    "a holdings statement": b"Symbol,ISIN,Quantity,Avg. cost,LTP,Cur. val,P&L\nWIDGET,X,1,1,1,1,1\n",
    "a contract note": b"CONTRACT NOTE CUM TAX INVOICE\nOrder No,Trade No\n1,2\n",
    "a profit-and-loss statement": b"Symbol,Buy Qty,Sell Qty,Realised P&L\nWIDGETOIL,1,1,5\n",
    "a tax statement": b"Scrip,Capital Gain,Tax\nWIDGET,2,3\n",
    "a funds ledger": b"Date,Narration,Debit,Credit,Balance\n1,2,3,4,5\n",
}


@pytest.mark.parametrize("looks", list(REPORTS))
def test_a_report_that_is_no_tradebook_is_named_and_sends_him_for_the_tradebook(client, looks):
    response = client.post(
        "/upload",
        data={"csrf_token": token_for(client), "broker": "zerodha"},
        files=[("file", ("report.csv", REPORTS[looks], "text/csv"))],
        follow_redirects=True,
    )
    text = said(main_of(response.text))
    assert f"This looks like {looks}, and it has no " in text
    assert REPORT_TAIL in text


def test_a_pnl_file_with_a_holding_period_column_is_not_named_a_holdings_statement(client):
    body = b"Symbol,Holding period,Buy Qty,Sell Qty,Realised P&L\nWIDGETOIL,3,1,1,5\n"
    response = client.post(
        "/upload",
        data={"csrf_token": token_for(client), "broker": "zerodha"},
        files=[("file", ("report.csv", body, "text/csv"))],
        follow_redirects=True,
    )
    text = said(main_of(response.text))
    assert "This looks like a profit-and-loss statement, and it has no " in text
    assert "holdings statement" not in text


# A contract note's title sits above its table, so where he confirms columns the table is what
# is read; a holdings statement's own columns name it.
@pytest.mark.parametrize("looks", ["a holdings statement", "a profit-and-loss statement"])
def test_a_report_is_refused_too_where_he_would_confirm_columns(client, looks):
    response = client.post(
        "/upload",
        data={"csrf_token": token_for(client), "broker": "kotak"},
        files=[("file", ("report.csv", REPORTS[looks], "text/csv"))],
        follow_redirects=False,
    )
    assert response.status_code == 400
    text = said(main_of(response.text))
    assert f"This looks like {looks}" in text and REPORT_TAIL in text


def test_a_file_scope_does_not_know_keeps_the_general_sentence(client):
    response = client.post(
        "/upload",
        data={"csrf_token": token_for(client), "broker": "zerodha"},
        files=[("file", ("x.csv", b"Alpha,Beta\n1,2\n", "text/csv"))],
        follow_redirects=True,
    )
    text = said(main_of(response.text))
    assert "This looks like a file we do not recognise" in text
    assert REPORT_TAIL not in text


def test_another_brokers_file_is_read_as_that_brokers(client, engine):
    """The help line's claim, walked: a Dhan file dropped on Zerodha's tab is read as Dhan's."""
    dhan = Path("data/fixtures/dhan_tradebook_sample.csv").read_bytes()
    response = client.post(
        "/upload",
        data={"csrf_token": token_for(client), "broker": "zerodha"},
        files=[("file", ("tradebook.csv", dhan, "text/csv"))],
        follow_redirects=False,
    )
    assert response.status_code in (200, 303)
    with make_session(engine) as sess:
        latest = sess.scalars(select(m.Import).order_by(m.Import.id.desc())).first()
        assert latest is not None and latest.adapter_id.startswith("dhan_")


# ---------- what must never be on the tab ----------


@pytest.mark.parametrize("key", list(NAMES))
def test_the_tab_names_no_other_product_and_no_old_words(client, key):
    text = said(main_of(tab(client, key))).lower()
    assert "tradometer" not in text and "tradomate" not in text
    assert "as many as you have: one per year" not in text
    assert "import " not in text


def test_the_page_with_no_broker_keeps_its_own_form(client):
    html = client.get("/upload").text
    assert "Your export file" in said(main_of(html))
    assert "upload-box" not in html


def test_guide_me_stays_hidden_without_its_script_and_on_a_phone():
    """Found in the page read: the kit's .btn display beat the hidden attribute, so Guide me
    showed with no script and on a phone, where it does nothing."""
    css = Path("services/production/api/static/css/pages/upload-tab.css").read_text()
    assert re.search(r"\.upload-box \[data-guide-me\]\[hidden\]\s*\{\s*display:\s*none", css)
