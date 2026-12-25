"""Step 3: the broker chip on every signed-in page, its Manage menu, and what a connect fetched.

The chip names the broker his record comes from: its logo, his account (the broker's id for it,
masked but for the last 4) and the state of the connection, always as words. With a kept key the
state is when Scope last fetched, that a fetch is running, that none has finished yet, or, once
the broker's key has ended, what he does to renew it. With no connection and a file read, it is
the file's date, under the file's broker: the broker of its checked reader, or, for a file read
from the columns he confirmed, the broker he chose on step 1, or "Other broker" (step 1's card)
for a name he typed that is not on the list. With neither, there is no chip.

How he renews follows how each broker connects (the founder's ruling of 18 Dec on the epic): a
broker he signs in to each morning (Zerodha, Upstox) says "Sign in on {broker} again"; one he
connects by a pasted token (Dhan, Groww) says "Paste a new {broker} token".

The Manage menu lists every connection he has, then the file's broker if no connection covers it.
Each account keeps its own review. Once two brokers have a record of his, the menu also offers
"All my brokers", one review across them (``all_brokers``), beside each broker's own. The chip
says nothing about the trades: no figure and no verdict.

The words are new and D9-signed on the chip's ticket.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from services.production.api import all_brokers, brokers, formatting
from services.production.ctr.intake import confirmed
from services.production.db import models as m
from services.production.mirror import across_brokers

LABEL = "Your broker"
FETCHED = "Fetched {day}, {time}"
FETCHING = "Fetching…"
NOT_YET = "Not fetched yet"
SIGN_IN_AGAIN = "Sign in on {broker} again"
PASTE_AGAIN = "Paste a new {broker} token"
FROM_FILE = "From your file of {day}"
FETCH_NOW = "Fetch now"
MANAGE = "Manage"
YOUR_ACCOUNTS = "Your accounts"
CONNECT_ANOTHER = "Connect another broker"
UPLOAD_A_FILE = "Upload a file"
ALL_BROKERS = across_brokers.ALL_BROKERS
ALL_BROKERS_AT = all_brokers.PATH
DISCONNECT = "Disconnect {broker}"
ASK = "Disconnect {broker}? Your trades stay. Scope stops fetching."
DISCONNECT_YES = "Disconnect"
KEEP = "Keep it"
SAID = {
    "busy": "A fetch is already running. It finishes on its own.",
    "done": "Fetched just now.",
    "failed": "{broker} didn't answer just now. Try again in a minute.",
    "soon": "{broker} synced less than 5 minutes ago. Sync again in a few minutes.",
    "not_carried": "{broker} didn't sync: your record has a file this sync can't add to.",
    "out_of_time": "{broker} took longer to send your trades than the sync could wait. Try again "
    "in a minute.",
}
LANDED = "{n} trades fetched, {first} to {last}"
LANDED_ONE_DAY = "{n} trades fetched, all on {day}"
LANDED_NONE = "Connected. {broker} had no trades to fetch yet."

PASTED_TOKEN = frozenset({"dhan", "groww"})
"""Brokers connected by a pasted token, renewed by pasting a new one (the 18 Dec ruling)."""

FETCHING_FOR = 10 * 60
"""Seconds a started fetch shows as running; after that the run went stale (FETCH_RUN_STALE)."""

ADAPTER_BROKER = {
    "dhan_tradebook_v1": "dhan",
    "dhan_global_v1": "dhan",
    "dhan_joined_v1": "dhan",
    "groww_orders_v1": "groww",
    "zerodha_tradebook_v1": "zerodha",
    "upstox_trades_v1": "upstox",
    "angelone_trades_v1": "angelone",
    "fyers_tradebook_v1": "fyers",
}
"""The broker each file reader reads: whose file a record read from a file came from. Every reader
in ``outcomes.ADAPTERS`` is here (a test holds it to that), so no record goes without its chip."""


@dataclass(frozen=True)
class _Other(brokers.Broker):
    """Step 1's "Other broker" card as the chip draws it: its name and its "+" mark."""

    @property
    def mark(self) -> str:
        return "+"


OTHER_BROKER = _Other(brokers.OTHER, "Other broker", card=False)
"""The chip's broker for a file read from columns he confirmed under a name not on the list:
step 1's card, not the name he typed."""

WHERE = {
    "dhan": "/connect/dhan",
    "zerodha": "/connect/zerodha",
    "upstox": "/connect/upstox",
    "groww": "/connect/groww",
    "fyers": "/connect/fyers",
}
"""Each broker's connect page. A broker with none yet links nowhere from the chip."""


@dataclass(frozen=True)
class Account:
    """One broker account as the chip and the menu show it."""

    broker: brokers.Broker
    account: str  # masked; empty when none is known
    state: str
    live: bool  # a kept key that still works: Fetch now is offered
    renew: str | None = None  # where he renews an ended key
    connected: bool = False  # a kept key, live or not: Disconnect is offered

    @property
    def disconnect(self) -> str:
        return DISCONNECT.format(broker=self.broker.name)

    @property
    def where(self) -> str | None:
        return WHERE.get(self.broker.key)


@dataclass(frozen=True)
class Chip:
    """The chip: the account his record comes from, and every account the menu lists."""

    shown: Account
    accounts: tuple[Account, ...]
    across: bool = False  # two brokers have a record of his: "All my brokers" is offered


def mask(account: str | None) -> str:
    """His account with all but the last 4 characters hidden: ••••0001."""
    if not account:
        return ""
    return "••••" + account[-4:]


def _fetched(at: datetime) -> str:
    local = at.astimezone(formatting.TRADER_ZONE)
    return FETCHED.format(day=formatting.local_day(at), time=f"{local:%H:%M}")


def _connection(row: m.BrokerConnection, now: datetime) -> Account | None:
    broker = brokers.BY_KEY.get(row.broker)
    if broker is None:
        return None
    if now >= row.key_expires_at:
        words = PASTE_AGAIN if broker.key in PASTED_TOKEN else SIGN_IN_AGAIN
        renew = WHERE.get(broker.key)
        return Account(
            broker,
            mask(row.account),
            words.format(broker=broker.name),
            live=False,
            renew=f"{renew}?again=1" if renew else None,
            connected=True,
        )
    if row.fetch_started_at is not None and (now - row.fetch_started_at).total_seconds() < (
        FETCHING_FOR
    ):
        state = FETCHING
    elif row.last_fetched_at is not None:
        state = _fetched(row.last_fetched_at)
    else:
        state = NOT_YET
    return Account(broker, mask(row.account), state, live=True, connected=True)


def _file(sess: Session, trader: m.Trader) -> Account | None:
    """The latest file he gave Scope, as the chip shows a record with no connection."""
    imp = sess.scalars(
        select(m.Import)
        .where(m.Import.trader_id == trader.id)
        .where(
            m.Import.export_date_source.is_(None) | (m.Import.export_date_source != "connection")
        )
        .order_by(m.Import.id.desc())
        .limit(1)
    ).first()
    if imp is None:
        return None
    broker: brokers.Broker | None
    if confirmed.is_confirmed(imp.adapter_id):
        broker = brokers.BY_KEY.get(confirmed.broker_key_of(sess, imp) or "", OTHER_BROKER)
    else:
        broker = brokers.BY_KEY.get(ADAPTER_BROKER.get(imp.adapter_id, ""))
    if broker is None:
        return None
    day = (
        formatting.day(imp.export_date) if imp.export_date else formatting.local_day(imp.created_at)
    )
    return Account(broker, "", FROM_FILE.format(day=day), live=False)


def chip_for(sess: Session, trader: m.Trader, now: datetime | None = None) -> Chip | None:
    """His chip: his connections first, the file's broker if no connection covers it. None when
    he has neither, so there is no chip."""
    now = now or datetime.now(UTC)
    rows = sess.scalars(
        select(m.BrokerConnection)
        .where(m.BrokerConnection.trader_id == trader.id)
        .order_by(m.BrokerConnection.id)
    ).all()
    accounts = [a for a in (_connection(r, now) for r in rows) if a is not None]
    file = _file(sess, trader)
    if file is not None and all(a.broker.key != file.broker.key for a in accounts):
        accounts.append(file)
    if not accounts:
        return None
    return Chip(
        shown=accounts[0], accounts=tuple(accounts), across=all_brokers.has_two(sess, trader)
    )


def said(answer: str | None, broker_key: str | None) -> str | None:
    """What a "Fetch now" came to, in one sentence, from the word it sent back in the address."""
    sentence = SAID.get(answer or "")
    if sentence is None:
        return None
    broker = brokers.BY_KEY.get(broker_key or "")
    return sentence.format(broker=broker.name if broker else "Your broker")


def landed(broker_key: str, told: dict) -> dict | None:
    """What the page after a connect says the first fetch brought; None when no fetch ran."""
    if "fetched" not in told:
        return None
    n, first, last = told["fetched"]
    name = brokers.BY_KEY[broker_key].name
    if n == 0 or first is None or last is None:
        return {"n": None, "after": LANDED_NONE.format(broker=name)}
    if first == last:
        after = LANDED_ONE_DAY.split("{n}", 1)[1].format(day=formatting.day(first))
        return {"n": n, "after": after}
    return {
        "n": n,
        "after": LANDED.split("{n}", 1)[1].format(
            first=formatting.day(first), last=formatting.day(last)
        ),
    }
