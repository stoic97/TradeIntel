"""The brokers a trader can pick on step 1, and what Scope can do with each one today.

One registry, read by the choose-broker page, the upload page and the admin page, so a broker's
name, its card line, whether its file can be read and where its export lives are said once.

``reader`` is True only where Scope has a checked file reader: a verified file map in the
reader registry (``outcomes.readable_brokers``). A card's line says the broker's mode
(``card_line``, at the end): how he connects where Connect is open to him, else how its trades
come in by file. ``steps`` and ``open_url`` are each broker's export guide,
as walked on 18 Dec 2026 (the epic's research file); the upload tab renders them, with ``note``
above the steps where an export needs a word first (Dhan's Global Transactions file has no times).
``logo`` names the file under ``static/img/brokers/``, taken from the broker's own website and
listed with its source in ``docs/design/broker_logos.md``; a broker without one gets a letter
mark.

Step 1's connect lines and "Upload its tradebook" are pending their own D9 on #408; the mode lines
and step 2's connect line at the end are D9-signed on their ticket, 19 Dec 2026; step 2's guide
words are D9-signed by rikk on the ticket, 18 Dec 2026; the upload card's words are D9-signed
on the upload tab's own ticket, 20 Dec 2026.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from services.production.accounts import consent as cs
from services.production.ctr.adapters import dhan_global
from services.production.ctr.intake import outcomes

PASSWORD_STAYS = "Your password stays with your broker. Scope never asks for it."
"""A trust line on step 1, shown once a connection is live. New words, pending D9."""

UPLOAD_LINE = "Upload its tradebook"
"""The card line for every broker whose connection is not live."""


@dataclass(frozen=True)
class Broker:
    key: str
    name: str
    card: bool  # one of the seven cards; the rest are under "Other broker"
    connect: bool = False
    connect_line: str = ""  # the card line once its connection is live
    open_url: str = ""
    connect_url: str = ""  # where he makes the app a connection needs, opened from the connect tab
    steps: tuple[str, ...] = ()
    logo: str | None = None
    note: str = ""  # said above the steps, where the broker's export needs a word first
    file_name: str = ""
    """The broker's own name for the file, where it has none called a tradebook: the upload card,
    its button and the guide's title name it instead."""
    closed: str = ""
    """Why no file of this broker's is taken at all, where its export is not a list of trades:
    the page says it, there is no drop zone, and an upload is refused with it."""
    renew: str = ""
    """How a connection to this broker is renewed once its key ends (the 18 Dec ruling):
    ``sign_in`` (his kept app, one sign-in on the broker's page) or ``token`` (a fresh pasted
    token for the same account). Empty for a broker with no connection."""
    today_only: bool = False
    """Its API gives only the day's trades, so a day not synced is missing and the days before
    the first sync come from his tradebook: the accounts list says so in its banners."""
    ways: tuple[str, ...] = ()
    """What each way in gives, Connect first, where its file and its connection differ: said on
    both tabs of step 2 in place of the general connect-or-upload line."""
    connect_first: bool = False
    """Step 1 opens its Connect tab, not its upload, where Connect is open to him."""

    @property
    def reader(self) -> bool:
        """Whether Scope reads this broker's file: its file map is verified (the registry's
        ``readable_brokers``, the list the upload page's "Works with" says)."""
        return self.name in READABLE

    @property
    def line(self) -> str:
        return self.connect_line if self.connect and self.connect_line else UPLOAD_LINE

    @property
    def mark(self) -> str:
        """The letter mark drawn until the broker's own logo is in place."""
        return (re.sub(r"[^A-Za-z]", "", self.name)[:1] or "?").upper()


GENERAL_STEPS: tuple[str, ...] = (
    "Open your broker's reports or back office.",
    "Find the tradebook: every trade, not the P&L or the ledger, as CSV or Excel.",
    "Drop the files here.",
)
"""The general guide, for a broker whose own reports Scope hasn't walked: Scope's own words."""

READABLE = frozenset(outcomes.readable_brokers())
"""The brokers whose file Scope reads, read once from the reader registry."""

BROKERS: tuple[Broker, ...] = (
    Broker(
        "zerodha",
        "Zerodha",
        card=True,
        logo="zerodha.png",
        connect_line="Connect · sign in on Kite each day",
        open_url="https://console.zerodha.com/reports/tradebook",
        connect_url="https://developers.kite.trade/apps",
        renew="sign_in",
        today_only=True,
        steps=(
            "Open Console, then Reports, then Tradebook.",
            "Pick a segment (Equity, then F&O, Currency or Commodity) and a date range.",
            "Download it as CSV or Excel. If Console limits the dates, download one file per year.",
            "Drop them all here.",
        ),
    ),
    Broker(
        "dhan",
        "Dhan",
        card=True,
        logo="dhan.png",
        connect_line="Connect · paste a Dhan token each day",
        open_url="https://journal.dhan.co/Statements-And-Reports/equity-fno/global",
        connect_url="https://web.dhan.co/index/profile",
        renew="token",
        # Dhan Web as walked on a real account on 25 Dec 2026: Statements & Reports opens
        # Journal by Dhan in a new tab, and Global Transactions is its one CSV of trades.
        steps=(
            "On Dhan Web, open your profile (the round initial at the top right, or "
            "web.dhan.co/index/profile). In its left menu, tap Statements & Reports. Journal by "
            "Dhan opens in a new tab.",
            "In its left menu, open Statements & Reports, then Equity & F&O, then Global "
            "Transactions.",
            "Choose the financial year (like FY 2026 - 27) and the dates, then tap CSV above the "
            "table.",
            "Drop the files here, one for each financial year.",
        ),
        note=(
            "Dhan's Global Transactions file has one line for each contract on each day, with "
            "Dhan's own charges, but no trade times. A TRADE_HISTORY_CSV file you downloaded "
            "before still works: drop both together, and for the days it covers, its times are "
            "used."
        ),
        ways=(
            "Connect Dhan and Scope fetches every trade with its time of day, and Dhan's own "
            "charges on each.",
            "Upload Dhan's Global Transactions file instead and you get one line for each "
            "contract on each day, with Dhan's charges and no times.",
        ),
        connect_first=True,
        file_name="Global Transactions file",
    ),
    Broker(
        "upstox",
        "Upstox",
        card=True,
        logo="upstox.png",
        connect_line="Connect · sign in on Upstox each day",
        open_url="https://account.upstox.com/reports/trade",
        connect_url="https://account.upstox.com/developer/apps",
        renew="sign_in",
        steps=(
            "Log in; you land on Reports, then Trade.",
            "Pick the segment and the dates, then Download XLSX. The PDF can't be read.",
            "Drop the files here, one for each range.",
        ),
    ),
    Broker(
        "groww",
        "Groww",
        card=True,
        logo="groww.png",
        connect_line="Connect · paste a Groww token each day",
        open_url="https://groww.in/user/profile/report",
        connect_url="https://groww.in/trade-api/api-keys",
        renew="token",
        today_only=True,
        steps=(
            "Open Profile, then Reports.",
            "Download the stocks order history, and the F&O one if you trade F&O, for each year.",
            "Drop them all here.",
        ),
    ),
    Broker(
        "angelone",
        "Angel One",
        card=True,
        logo="angelone.png",
        open_url="https://www.angelone.in/trade/reports/trades-charges",
        steps=(
            "Open Trades and Charges. The Ledger is money in and out, not trades.",
            "Pick Week, 15 Days, Month, 3 Months or Custom.",
            "Download Trade History. Repeat for each period.",
        ),
    ),
    Broker(
        "fyers",
        "Fyers",
        card=True,
        logo="fyers.png",
        connect_line="Connect · sign in on Fyers each day",
        open_url="https://fyers.in/web/reports/trade-book",
        connect_url="https://fyers.in/web/api-dashboard/user-apps",
        steps=(
            "On Reports, then Trade Book, pick the financial year at the top right.",
            "Tap the download icon just left of the year.",
            "Repeat for each earlier year, then drop them all here.",
        ),
    ),
    Broker(
        "kotak",
        "Kotak Securities",
        card=False,
        logo="kotak.svg",
        open_url="https://www.kotakneo.com/statement/market-tran",
        steps=(
            "Open Profile, then Statements, then Transaction Statement.",
            "On the Equity tab, pick a year under Select Year. If it says there are too many "
            "records, pick a quarter; a custom range stops at 90 days.",
            "Download CSV or EXCEL. Repeat on the Derivative tab for F&O.",
        ),
    ),
    Broker(
        "sahi",
        "Sahi",
        card=False,
        logo="sahi.png",
        open_url="https://web.sahi.com/",
        note=("Sahi has no tradebook: it sends P&L statements by email."),
        # Founder's ruling on the epic, 18 Dec 2026: a P&L statement holds results per
        # instrument, not trades, so Sahi stays upload-closed, and its guide no longer says to
        # drop its statements here.
        closed=(
            "Sahi gives a profit-and-loss statement, not a list of your trades, so Scope can't "
            "read it yet."
        ),
    ),
    Broker(
        "5paisa",
        "5paisa",
        card=False,
        open_url="https://myreports.5paisa.com/Trade/Transactions",
        steps=(
            "Open Trade Report, then Transactions. In the app, it is your profile icon, then "
            "Reports & Statements.",
            "Set the dates.",
            "Download it as Excel, not PDF. The P&L and Tax Report are not the trade list.",
        ),
    ),
    Broker(
        "motilal",
        "Motilal Oswal",
        card=False,
        logo="motilal.png",
        open_url="https://invest.motilaloswal.com/riseapp_pilot/ReportsNew",
        steps=(
            "In Riise Web, open Reports.",
            "Under Stock, open P&L Report. Not Trade History: it leaves out the strike and expiry "
            "of F&O trades.",
            "Set Duration to one financial year and tap Apply.",
            "Tap the download icon to save the Excel file. Repeat for each year.",
        ),
    ),
    Broker(
        "paytm",
        "Paytm Money",
        card=False,
        logo="paytm.svg",
        open_url="https://www.paytmmoney.com/stocks/profile/statements/tradebook",
        steps=(
            "Open Statements, then Trade Book.",
            "Pick Equity or F&O and a date range.",
            "Choose Email; the Excel file arrives by email.",
            "Drop it here.",
        ),
    ),
    Broker(
        "sharekhan",
        "Sharekhan",
        card=False,
        logo="sharekhan.png",
        open_url="https://newtrade.sharekhan.com/skweb/",
        steps=(
            "Open Reports, then Transaction Reports, then Equity, then Trade Listing Summary.",
            "Download Excel. If it saves as .xls, save it again as .xlsx or CSV.",
            "For F&O: Transaction Reports, then FNO, then Trade List.",
            "The Ledger, Scrip and Bill Summaries are not the trade list.",
            "Drop the files here.",
        ),
    ),
    Broker(
        "axis",
        "Axis Direct",
        card=False,
        logo="axis.png",
        open_url="https://login.axisdirect.in/",
        steps=(
            "In Swift Trade, open Reports, then Equity Reports, then Trade Details (Trade Details "
            "F&O for F&O).",
            "Set the dates and tap View Report: up to 365 days after market hours, 15 during them.",
            "Export to Excel.",
        ),
    ),
    Broker(
        "aliceblue",
        "Alice Blue",
        card=False,
        logo="aliceblue.png",
        open_url="https://bot.aliceblueonline.com/reports/trade-book",
        steps=(
            "In the back office, open Reports, then Trade Book.",
            "Pick the segment and the dates.",
            "Download it.",
        ),
    ),
    Broker(
        "nuvama",
        "Nuvama",
        card=False,
        logo="nuvama.svg",
        open_url="https://www.nuvamawealth.com/reports/transaction-history",
        steps=(
            "Open Reports, then Transaction History.",
            "Set the dates, then Download as Excel, not PDF.",
            "Drop it here.",
        ),
    ),
    Broker(
        "geojit",
        "Geojit",
        card=False,
        logo="geojit.svg",
        open_url="https://my.geojit.com/report/trade-book",
        steps=(
            "Log in to MyGeojit; you land on Reports, then Trade Book.",
            "On the Trade Report tab, pick the segment, the exchange and the dates, then tap "
            "Submit.",
            "Tap the download icon at the top right and choose Excel.",
            "Drop it here.",
        ),
    ),
    Broker(
        "hdfc",
        "HDFC Securities",
        card=False,
        open_url="https://investright.hdfcsec.com/profile",
        steps=(
            "Log in to InvestRight and open Reports. It is also under the profile icon at the "
            "top right.",
            "Under Trade Details/Order Details, open Equity Trade Details (Equity Derivative "
            "Trade Details for F&O).",
            "Set the dates and download it as Excel.",
            "On HDFC SKY, the report is Reports & Statements, then Trade Summary.",
            "Drop the files here.",
        ),
    ),
    Broker(
        "icici",
        "ICICI Direct",
        card=False,
        logo="icici.png",
        open_url="https://secure.icicidirect.com/trading/equity/tradebook",
        steps=(
            "Open Stocks, then Trade Book. F&O trades have their own page: F&O, then Trade Book.",
            "Set the Period and tap View.",
            "Download it as Excel or CSV.",
            "The P&L Statement and Equity Capital Gain reports don't list each trade.",
            "Drop the files here.",
        ),
    ),
    Broker(
        "iifl",
        "IIFL Securities",
        card=False,
        logo="iifl.png",
        open_url="https://markets.iiflcapital.com/",
        steps=(
            "Open the menu at the top right, then Reports.",
            "Under Account related, open Trade Listing.",
            "Pick the duration and the product, tap Show, then download it as Excel.",
            "A day's contract note in Excel works too, and it has each trade's time.",
            "Don't drop both for the same day: that day would count twice.",
        ),
    ),
    Broker(
        "indmoney",
        "INDmoney",
        card=False,
        logo="indmoney.png",
        open_url="https://www.indmoney.com/",
        note="INDmoney gives its statements as PDF files, and Scope can't read a PDF yet.",
        steps=(
            "Log in on INDmoney's website, open the reports page, then Transaction Statement.",
            "Download the statement for each financial year you traded in, or set a custom date "
            "range.",
        ),
    ),
    Broker(
        "mstock",
        "mStock",
        card=False,
        logo="mstock.png",
        open_url="https://trade.miraeassetmaps.in/",
        steps=(
            "Log in; you land on Trade History. From the menu, it is Intelligent Reports, then "
            "Trade History Report.",
            "Pick the dates, up to 600 days at a time, and tap Download. Email sends the same "
            "file.",
            "Drop it here.",
        ),
    ),
    Broker(
        "sbi",
        "SBI Securities",
        card=False,
        logo="sbi.png",
        note="We haven't walked SBI Securities' reports yet, so these are the general steps.",
        steps=GENERAL_STEPS,
    ),
)

BY_KEY: dict[str, Broker] = {b.key: b for b in BROKERS}
CARDS: tuple[Broker, ...] = tuple(b for b in BROKERS if b.card)
OTHERS: tuple[Broker, ...] = tuple(b for b in BROKERS if not b.card)

OTHER = "other"
"""The key the page carries for a name that is not in the registry."""

# Step 2's export guide. D9-signed by rikk on the ticket, 18 Dec 2026.
OTHER_STEPS: tuple[str, ...] = GENERAL_STEPS
"""The guide for a broker not in the registry: Scope's own words, with no link."""
GUIDE_TIME = "about two minutes"
GUIDE_LAST_LINE = (
    "If your broker limits the dates, download one file per year or segment and drop them all "
    "together."
)
KEEP_LINE = "Keep these files. Once Scope reads files from {name}, you can add them all at once."
"""The guide's last line where step 2 has no drop box: what to keep, never "drop"."""
_DROP_STEP = re.compile(r"^(?:don['\u2019]t )?drop\b", re.IGNORECASE)
_DROP_TAIL = re.compile(r",? (?:then |and )?drop (?:them|it)(?: all)? here\b", re.IGNORECASE)
ASK = "Ask Scope to read {name}"
ASKED = "Asked. Every ask is counted when we choose the next broker to read."
BLOCKED = "Your browser kept {name} from opening."
# The upload card on step 2's Upload tab. D9-signed on the upload tab's ticket, 20 Dec 2026.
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
"""Said only where Connect is open to him (``connect_page``), with a link to the Connect tab."""
ONE_OFF_LINK = "Go to Connect broker"
FRESH = "To keep your record current, upload a fresh {name} tradebook after each trading session."
"""Said where Connect is not open to him: an upload-only broker, or one not switched on yet."""
BUTTON_ONE = "Read my {name} tradebook"
NAMED_FILE_CARD_TITLE = "Upload your {name} {file}"
NAMED_FILE_BUTTON = "Read my {name} file"
NAMED_FILE_GUIDE_TITLE = "Download your {name} {file}"
"""The card heading, button and guide title where the broker names its file (``file_name``)."""
BUTTON_MANY = "Read my {n} {name} files"
"""The button once several files are chosen; the page's script puts the count in for ``{n}``."""
FILE_ONLY = "Scope reads your {name} trades from the tradebook you download from {name}."
"""Step 2's line for a broker with no connect at all (D9-signed on the ticket)."""
SHORTEST_NAME = 3
LONGEST_NAME = 40


def find(name: str) -> Broker | None:
    """The registry broker a typed name means, by its name or key, case and spaces ignored."""
    want = re.sub(r"\s+", "", name).lower()
    for b in BROKERS:
        if want in (b.key, re.sub(r"\s+", "", b.name).lower()):
            return b
    return None


def clean_name(name: str) -> str | None:
    """A typed broker name as it is kept: letters, digits, spaces and & . - only, 3 to 40 long."""
    kept = re.sub(r"[^0-9A-Za-z &.\-]", "", name or "")
    kept = re.sub(r"\s+", " ", kept).strip()[:LONGEST_NAME]
    return kept if len(kept) >= SHORTEST_NAME else None


def chosen(key: str | None, name: str | None) -> dict | None:
    """The broker step 2 names, from the address step 1 sent him to; None for anything else.
    ``columns`` is whether his file is read from the columns he confirms: every broker with no
    checked reader, except one whose file is no list of trades (``closed``)."""
    if key in BY_KEY:
        b = BY_KEY[key]
        return {
            "key": b.key,
            "name": b.name,
            "reader": b.reader,
            "broker": b,
            "closed": b.closed,
            "columns": not b.reader and not b.closed,
        }
    if key == OTHER and (kept := clean_name(name or "")):
        return {
            "key": OTHER,
            "name": kept,
            "reader": False,
            "broker": None,
            "closed": "",
            "columns": True,
        }
    return None


NO_CHECKED_READER = (
    "Scope has no checked reader for {name}'s file yet. Drop it here and tap which column is "
    "which; nothing is read until you have confirmed every one."
)
"""Step 2's line for a broker with no checked reader. New words, pending D9."""


def _steps_shown(steps: tuple[str, ...], reader: bool) -> tuple[str, ...]:
    """The guide's steps as the page shows them. Where step 2 has no drop box (a broker Scope
    can't read yet), a step that says to drop the files, or not to drop them, is left off, and a
    step that ends by saying it loses that clause, so no sentence asks for a box that isn't
    there. So a caution that every page must show sits in a step of its own, never in a step
    that begins with "Drop"."""
    if reader:
        return steps
    return tuple(_DROP_TAIL.sub("", s) for s in steps if not _DROP_STEP.match(s))


def _file_words(name: str, file_name: str) -> dict[str, str]:
    """The guide's title, the card's heading and its button: the broker's own name for its file
    where it has one (``file_name``), else "tradebook"."""
    if file_name:
        return {
            "title": NAMED_FILE_GUIDE_TITLE.format(name=name, file=file_name),
            "card_title": NAMED_FILE_CARD_TITLE.format(name=name, file=file_name),
            "button_one": NAMED_FILE_BUTTON.format(name=name),
        }
    return {
        "title": f"Export your {name} tradebook",
        "card_title": CARD_TITLE.format(name=name),
        "button_one": BUTTON_ONE.format(name=name),
    }


def guide_for(chosen: dict | None) -> dict | None:
    """Step 2's export guide for the broker step 1 named, its words ready to print (T7)."""
    if chosen is None:
        return None
    name = chosen["name"]
    b = chosen["broker"]
    # A broker with no checked reader has a drop box too (his file is read from the
    # columns he confirms); only a closed broker has none.
    drop_box = bool(chosen["reader"] or chosen["columns"])
    steps = _steps_shown(b.steps if b else OTHER_STEPS, drop_box)
    if not steps:
        last_line = ""
    elif drop_box:
        last_line = GUIDE_LAST_LINE
    else:
        last_line = KEEP_LINE.format(name=name)
    return {
        **_file_words(name, b.file_name if b else ""),
        "note": b.note if b else "",
        "steps": steps,
        "time": GUIDE_TIME,
        "last_line": last_line,
        "open_url": b.open_url if b else "",
        "open_label": f"Open {name}",
        "blocked": BLOCKED.format(name=name),
        "ask": ASK.format(name=name),
        "asked": ASKED,
        "card_sub": CARD_SUB,
        "drop_title": DROP_TITLE.format(name=name),
        "chip": CHIP,
        "together": TOGETHER.format(name=name),
        "choose": CHOOSE,
        "help": HELP,
        "one_off": ONE_OFF.format(name=name),
        "one_off_link": ONE_OFF_LINK,
        "fresh": FRESH.format(name=name),
        # ``{n}`` stays for the script; the name is filled here.
        "button_many": BUTTON_MANY.replace("{name}", name),
        "heading": f"Add your {name} trades",
        # Only true where Scope has a reader and no connect: a broker it cannot read yet keeps
        # the can't-read line alone (review 19 Dec).
        # Only true where Scope has a reader; step 2 shows it where Connect is not open to him.
        "file_only": FILE_ONLY.format(name=name) if b and b.reader else "",
    }


# ---------- each broker's mode, and where Connect is open to him ----------
# The founders' rulings of 19 Dec 2026 on the broker setup rebuild. A card says how he connects
# ("sign in daily", "paste a token"), never "Auto-sync", until an after-close sync is live; it is
# the broker's ``connect_line`` above. Amended 20 Dec 2026: a broker's Connect is open to every
# trader once its connect page is on main and the consent in force names it and is reviewed (each
# connect page lands with its GET-only allow-list and order-rejection test in CI); a development
# account sees every Connect page that exists, even under a draft consent.
# A broker's connect spec is its ``connect_line`` (how he connects, said on its card) and its page
# here; nothing names the brokers that connect but this data, so another broker turns on by its
# entry alone (a line, a page, and the consent naming it).

CONNECT_PAGES: dict[str, str] = {
    "dhan": "/connect/dhan",
    "zerodha": "/connect/zerodha",
    "upstox": "/connect/upstox",
    "groww": "/connect/groww",
    "fyers": "/connect/fyers",
}
"""Each broker's connect page, where one is built: the Connect tab links there."""

READ_FIRST: frozenset[str] = frozenset({"upstox"})
"""Brokers whose Connect opens only once Scope reads their file (its map verified): their fetch
goes through the same intake as a file, and their connect page says it is closed until then
(``upstox_fetch.open_to_traders``). Step 1 and step 2 ask the same."""

UPLOAD_ONLY_LINE = "Upload only · its tradebook file"
"""The card line of a broker Scope never connects to (D9-signed on the ticket, 19 Dec 2026)."""
OTHER_LINE = "Upload · find yours by name"
"""The Other broker card's line (D9-signed on the ticket, 19 Dec 2026)."""
CONNECT_OR_UPLOAD = (
    "Connect {name} and Scope fetches your trades from it. Or upload a tradebook for a one-off "
    "review."
)
"""Step 2's line where Connect is open to him (D9-signed on the ticket, 19 Dec 2026), unless the
broker says what each way gives (``ways``)."""

GENERAL_PROMISE = (
    "The trade-level export from your broker — every executed trade, with the price and the "
    "quantity. Not the profit-and-loss statement."
)
"""The upload page's line when no broker is chosen: no time of day, which Dhan's file lacks."""
DHAN_FILE_NAME = "TRADE_HISTORY_CSV_<client>_<from>_<to>"
GENERAL_DHAN_STEPS: tuple[str, ...] = (
    "On Dhan Web, open your profile (the round initial at the top right, or "
    "web.dhan.co/index/profile). In its left menu, tap Statements & Reports. Journal by Dhan "
    "opens in a new tab.",
    "In its menu, open Statements & Reports, then Equity & F&O, then Global Transactions. Pick "
    "the financial year and the dates, then press CSV above the table.",
    f"Upload the CSV. It has no trade times. A file named {DHAN_FILE_NAME} from before also "
    "works, and its times are used.",
)
"""Dhan's steps on the upload page when no broker is chosen; the file name is set in mono."""

ADD_TIMES = "Connect {name} to add your trade times."
"""Said once, on the read screen, after an upload of a file with days and no times, where
Connect is open to him and he isn't connected. "Connect {name}" links to its Connect tab."""
ADD_TIMES_WORDS = "Connect {name}"
NO_TIMES_FILES: dict[str, str] = {dhan_global.FORMAT_ID: "dhan"}
"""The file readers whose trades have a day and no time, by the broker whose Connect adds them."""


def first_page(key: str, *, development_data: bool) -> str:
    """Where step 1 sends him for this broker: its Connect tab where the broker leads with it
    (``connect_first``) and Connect is open to him, else its upload tab."""
    b = BY_KEY.get(key)
    if b is not None and b.connect_first:
        connect_href = connect_page(key, development_data=development_data)
        if connect_href:
            return connect_href
    return ""


def connect_page(key: str, *, development_data: bool) -> str:
    """Where his Connect tab for this broker leads, or "" where Connect is not open to him."""
    b = BY_KEY.get(key)
    path = CONNECT_PAGES.get(key, "")
    if b is None or not b.connect_line or not path or not cs.BROKER_PULL.names(key):
        return ""
    if key in READ_FIRST and not b.reader:
        return ""
    if development_data or cs.BROKER_PULL.reviewed:
        return path
    return ""


def open_connects(*, development_data: bool) -> frozenset[str]:
    """The cards whose Connect is open to him."""
    return frozenset(b.key for b in CARDS if connect_page(b.key, development_data=development_data))


def card_line(b: Broker, open_keys: frozenset[str]) -> str:
    """A card's line: how he connects where he can, else how its trades come in by file."""
    if not b.connect_line:
        return UPLOAD_ONLY_LINE
    return b.connect_line if b.key in open_keys else UPLOAD_LINE
