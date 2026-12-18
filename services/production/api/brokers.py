"""The brokers a trader can pick on step 1, and what Scope can do with each one today.

One registry, read by the choose-broker page, the upload page and the admin page, so a broker's
name, its card line, whether its file can be read and where its export lives are said once.

``reader`` is True only where Scope has a checked file reader (Dhan and Groww today). ``connect``
is True only where a broker connection is live for traders; none is yet, so every card says
"Upload its tradebook" until one is. ``steps`` and ``open_url`` are each broker's export guide,
as walked on 18 Dec 2026 (the epic's research file); the upload tab renders them. ``logo`` names
the file under ``static/img/brokers/``, taken from the broker's own website and listed with its
source in ``docs/design/broker_logos.md``; a broker without one gets a letter mark.

The words a trader reads here are new and pending D9.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

PASSWORD_STAYS = "Your password stays with your broker. Scope never asks for it."
"""A trust line on step 1, shown once a connection is live. New words, pending D9."""

UPLOAD_LINE = "Upload its tradebook"
"""The card line for every broker whose connection is not live."""


@dataclass(frozen=True)
class Broker:
    key: str
    name: str
    card: bool  # one of the seven cards; the rest are under "Other broker"
    reader: bool = False
    connect: bool = False
    connect_line: str = ""  # the card line once its connection is live
    open_url: str = ""
    steps: tuple[str, ...] = ()
    logo: str | None = None

    @property
    def line(self) -> str:
        return self.connect_line if self.connect and self.connect_line else UPLOAD_LINE

    @property
    def mark(self) -> str:
        """The letter mark drawn until the broker's own logo is in place."""
        return (re.sub(r"[^0-9A-Za-z]", "", self.name)[:1] or "?").upper()


BROKERS: tuple[Broker, ...] = (
    Broker(
        "zerodha",
        "Zerodha",
        card=True,
        logo="zerodha.png",
        connect_line="Connect · sign in on Kite each day",
        open_url="https://console.zerodha.com/reports/tradebook",
        steps=(
            "Open Console, then Reports, then Tradebook.",
            "Pick a segment (Equity, then F&O, Currency or Commodity) and a date range.",
            "Download it as CSV or Excel. If Console limits the dates, one file per year.",
        ),
    ),
    Broker(
        "dhan",
        "Dhan",
        card=True,
        logo="dhan.png",
        reader=True,
        connect_line="Connect · sign in on Dhan each day",
        open_url="https://web.dhan.co/",
    ),
    Broker(
        "upstox",
        "Upstox",
        card=True,
        logo="upstox.png",
        connect_line="Connect · sign in on Upstox each day",
        open_url="https://account.upstox.com/reports/trade",
        steps=(
            "Log in; you land on Reports, then Trade.",
            "Pick the segment and the dates, then Download XLSX. The PDF can't be read.",
        ),
    ),
    Broker(
        "groww",
        "Groww",
        card=True,
        logo="groww.png",
        reader=True,
        open_url="https://groww.in/user/profile/report",
    ),
    Broker(
        "angelone",
        "Angel One",
        card=True,
        logo="angelone.png",
        open_url="https://www.angelone.in/trade/reports/trades-charges",
        steps=(
            "Log in; you land on Trades and Charges. The Ledger is money in and out, not trades.",
            "Pick Week, 15 Days, Month, 3 Months or Custom.",
            "Tap Download Trade History. Repeat for each period.",
        ),
    ),
    Broker(
        "fyers",
        "Fyers",
        card=True,
        logo="fyers.png",
        open_url="https://fyers.in/web/reports/trade-book",
        steps=(
            "On Reports, then Trade Book, pick the financial year at the top right.",
            "Tap the download icon just left of the year.",
            "Repeat for each earlier year.",
        ),
    ),
    Broker(
        "kotak",
        "Kotak Securities",
        card=False,
        logo="kotak.svg",
        open_url="https://www.kotakneo.com/statement/market-tran",
    ),
    Broker("sahi", "Sahi", card=False, logo="sahi.png", open_url="https://web.sahi.com/"),
    Broker(
        "5paisa", "5paisa", card=False, open_url="https://myreports.5paisa.com/Trade/Transactions"
    ),
    Broker("motilal", "Motilal Oswal", card=False, open_url="https://invest.motilaloswal.com/"),
    Broker(
        "paytm",
        "Paytm Money",
        card=False,
        logo="paytm.svg",
        open_url="https://www.paytmmoney.com/stocks/profile/statements/tradebook",
    ),
    Broker(
        "sharekhan",
        "Sharekhan",
        card=False,
        logo="sharekhan.png",
        open_url="https://newtrade.sharekhan.com/",
    ),
    Broker(
        "axis", "Axis Direct", card=False, logo="axis.png", open_url="https://login.axisdirect.in/"
    ),
    Broker(
        "aliceblue",
        "Alice Blue",
        card=False,
        logo="aliceblue.png",
        open_url="https://bot.aliceblueonline.com/reports/trade-book",
    ),
    Broker(
        "nuvama",
        "Nuvama",
        card=False,
        logo="nuvama.svg",
        open_url="https://www.nuvamawealth.com/reports/transaction-history",
    ),
)

BY_KEY: dict[str, Broker] = {b.key: b for b in BROKERS}
CARDS: tuple[Broker, ...] = tuple(b for b in BROKERS if b.card)
OTHERS: tuple[Broker, ...] = tuple(b for b in BROKERS if not b.card)

OTHER = "other"
"""The key the page carries for a name that is not in the registry."""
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
    """The broker step 2 names, from the address step 1 sent him to; None for anything else."""
    if key in BY_KEY:
        b = BY_KEY[key]
        return {"key": b.key, "name": b.name, "reader": b.reader, "broker": b}
    if key == OTHER and (kept := clean_name(name or "")):
        return {"key": OTHER, "name": kept, "reader": False, "broker": None}
    return None


def any_connect_live() -> bool:
    return any(b.connect for b in BROKERS)
