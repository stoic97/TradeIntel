"""Your brokers on the Account page: every connection and every uploaded tradebook, and its state.

One row per broker connection (``broker_connection`` and, for a broker signed in to with his own
app, ``broker_app``) and one per broker whose tradebook he uploaded (his imports that a sync did
not write). His record stays one record, as it is today: these rows are where its trades come
from, not separate reviews.

A row's state is always words, one of: Synced {ago}, Syncing…, Needs reconnect, Sync failed:
{reason}, Uploaded {ago}, Not synced yet. Its actions follow how the broker connects (the
founder's ruling of 18 Dec on the broker-connect epic, carried in the registry's ``renew``):

- a connection that works: Sync now, which waits ``broker_fetch.SYNC_COOLDOWN`` after the last
  sync and says when he can sync again; Disconnect {broker}, for that broker alone;
- a connection whose key ended or was refused: for a broker he signs in to each morning, one
  button that reuses his kept app; for one he pastes a token for, a form with the account locked
  and a field for the fresh token, posted to that broker's own connect;
- an uploaded tradebook: Connect {broker} where Scope has a connect for it and it is not already
  connected, and Add missing trades (the upload, for that broker). Deleting is not offered on the
  card: the one deletion that exists removes his whole account, so it stays in Your data.

For a broker whose API gives only the day's trades (the registry's ``today_only``), banners say
what that leaves missing: the days before he connected, a trading day he did not sync, and a gap
between his tradebook and the first sync. Nothing here says anything about the trades themselves.

The words are new and D9-signed by rikk, as founder, on the ticket (20 Dec 2026).
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime, timedelta

from markupsafe import Markup, escape
from sqlalchemy import select
from sqlalchemy.orm import Session

from services.production.accounts import broker_connection as bc
from services.production.api import (
    broker_chip,
    broker_fetch,
    brokers,
    dhan_reach,
    fetch_gaps,
    formatting,
)
from services.production.db import models as m

INTRO = (
    "Each broker you connected and each tradebook you uploaded. All of them feed your one record."
)
NOTHING = "None yet."  # the Account page's own words, D9-signed by rikk (24 Dec): two links,
NOTHING_CONNECT = "Connect a broker"  # so each half of the sentence opens what it names
NOTHING_OR = "or"
NOTHING_UPLOAD = "upload a tradebook"
CONNECTED = "Connected"
UPLOADED_BOOK = "Uploaded tradebook"

SYNCED = "Synced {ago}"
SYNCING = "Syncing…"
NEEDS_RECONNECT = "Needs reconnect"
SYNC_FAILED = "Sync failed: {reason}"
UPLOADED = "Uploaded {ago}"
NOT_SYNCED = "Not synced yet"

JUST_NOW = "just now"
MINUTE_AGO = "1 minute ago"
MINUTES_AGO = "{n} minutes ago"
HOUR_AGO = "1 hour ago"
HOURS_AGO = "{n} hours ago"
ON_DAY = "on {day}"

REASONS = {
    "no_answer": "{broker} didn't answer",
    "not_carried": "your record has a file this sync can't add to",
    "out_of_time": "{broker} took longer to send your trades than the sync could wait",
}
"""Why a sync did not finish, by the kind ``broker_connection.SYNC_FAILED`` keeps."""

SYNC_NOW = "Sync now"
SYNC_AGAIN_AT = "You can sync again at {time}."
LOCKED_NOTE = "The account being reconnected. It can't be changed here."
RECONNECT_WITH_TOKEN = "Reconnect {broker}"
TOKEN_LABEL = "Access token"
CLIENT_ID_LABEL = "{broker} Client ID"
CONNECT = "Connect {broker}"
ADD_MISSING = "Add missing trades"
CONNECT_ANOTHER = broker_chip.CONNECT_ANOTHER
UPLOAD_A_TRADEBOOK = "Upload a tradebook"
OR_UPLOAD = "Or upload a tradebook"  # the hero's second way in, beside Connect {broker}
OR_CONNECT = "Or connect a broker"  # the hero's second way in, beside Upload a tradebook

NO_BOOK_TITLE = "Your trades from before you connected aren't here yet"
NO_BOOK = (
    "{broker} sends Scope only the trades of the day it syncs. Upload your {broker} tradebook once "
    "to bring in every earlier day."
)
MISSED_TITLE = "Scope didn't sync {days}"
MISSED = (
    "{broker} sends only the day's trades, so {them} {verb} missing from your record. Open Scope "
    "each trading day to sync, or upload your {broker} tradebook to fill {them}."
)
GAP_TITLE = "A gap between your tradebook and the first sync"
GAP = (
    "Your {broker} tradebook ends on {last} and the first sync was on {first}. Upload a {broker} "
    "tradebook covering {start} to {end} to fill the gap."
)
UPLOAD_BROKER = "Upload your {broker} tradebook"

UPLOADS_SHOWN = 5
"""How many uploads the Account page lists beside these rows, newest first: the page's data is
decided here, not in the route that draws it."""

UP_TO_DATE_DAYS = 1
"""His record is up to date while his last trade is at most this many trading days behind: today's
trades are not in yet, so nothing is missing."""
FRESH_DAYS = 7
"""Up to this many trading days behind the hero says how many; after that, where his file ends."""
UP_TO_DATE = "Up to date."
DAYS_OLD = "Your latest trades are {n} days old."
FILE_ENDS = "Your file ends {day}. Everything Scope shows stops there."


def trading_days_behind(last: date, today: date) -> int:
    """The trading days after ``last``, up to and including ``today``, as the after-close sync
    counts a trading day (``broker_sync.trading_day``, on the exchange calendar the missed days
    read). A weekday that calendar has no data for counts, as the sync runs on it: his record is
    never called up to date because the calendar has run out."""
    from services.production.api import broker_sync

    days = (last + timedelta(days=n) for n in range(1, (today - last).days + 1))
    return sum(broker_sync.trading_day(d) != broker_sync.CLOSED for d in days)


def record(sess: Session, trader: m.Trader) -> dict | None:
    """The hero's Your record: his trades and the span Home's Account progress prints, both from
    ``how_you_got_here.build`` (so the two pages never name different dates), and how fresh it is
    today, the IST day Home's stale-file line reads (``year_view.today``): the line as he reads
    it, and its tone (``ok`` or ``old``), and the unit its count is in (``outcomes.unit_of``, as
    every record page counts it). None only when he has no trades."""
    from services.production.api import how_you_got_here as how
    from services.production.api import year_view
    from services.production.ctr.intake import outcomes
    from services.production.mirror import loader

    trips, imp = loader.load_for(sess, trader)
    if not trips:
        return None
    view = how.build(trips, imp)
    behind = trading_days_behind(date.fromisoformat(view["last_day"]), year_view.today())
    tone = "ok"
    if behind <= UP_TO_DATE_DAYS:
        fresh = UP_TO_DATE
    elif behind <= FRESH_DAYS:
        fresh = DAYS_OLD.format(n=formatting.count(behind))
    else:
        tone = "old"
        fresh = FILE_ENDS.format(day=formatting.day(view["last_day"]))
    return {
        "trades": view["trades"],
        "unit": outcomes.unit_of(imp),
        "first_day": view["first_day"],
        "last_day": view["last_day"],
        "days": view["days"],
        "tone": tone,
        "fresh": fresh,
    }


NOT_SET = (
    "Not set yet. Tell Scope your limit, and it shows how many of your trades lost more than it, "
    "and what the part past it came to."
)
SET = "{amount} · see which of your trades lost more than that"
"""Settings' most he'd lose on one trade, which opens /budget. Not set, what /budget's "Try a
number against your own losses" read shows; set, the trades /budget counts past his number. If
that page changes what it shows, these change with it. Signed by rikk on the ticket, 23 Dec."""


def your_data() -> tuple[str, str]:
    """Your data's lines: the door's own two signed lines on data, read from door.LINES, so a
    change of the door's wording reaches the Account page with no edit here."""
    from services.production.api import door

    return door.LINES[1], door.LINES[3]


def most_you_lose(sess: Session, trader: m.Trader) -> str:
    """Settings' line: NOT_SET, or his latest number (routes_budget._latest) as /budget's own
    history writes it, in rupees or as a per cent of his capital."""
    from services.production.api import routes_budget

    latest = routes_budget._latest(sess, trader)
    if latest is None:
        return NOT_SET
    if latest.unit == "INR":
        amount = formatting.rupees(latest.value, signed=False)
    else:
        amount = f"{latest.value}% of {formatting.rupees(latest.capital_amount, signed=False)}"
    return SET.format(amount=amount)


def ago(at: datetime, now: datetime) -> str:
    """How long ago, as a sentence says it: just now, 7 minutes ago, 2 hours ago, on 18 Dec 2026."""
    since = now - at
    if since < timedelta(minutes=1):
        return JUST_NOW
    if since < timedelta(hours=1):
        n = since // timedelta(minutes=1)
        return MINUTE_AGO if n == 1 else MINUTES_AGO.format(n=n)
    if since < timedelta(days=1):
        n = since // timedelta(hours=1)
        return HOUR_AGO if n == 1 else HOURS_AGO.format(n=n)
    return ON_DAY.format(day=formatting.local_day(at))


@dataclass(frozen=True)
class Row:
    """One account as the list shows it."""

    broker: brokers.Broker
    kind: str  # "connected" or "uploaded"
    account: str  # masked; empty when none is known
    state: str
    sync: bool = False  # Sync now is offered
    sync_again_at: str = ""  # inside the cooldown: when he can sync again
    renew: str = ""  # "sign_in" or "token" when the key needs renewing
    renew_label: str = ""
    connect_href: str = ""  # an uploaded tradebook of a broker Scope connects and he has not
    disconnect_href: str = ""
    reach: object = None  # Dhan: dhan_reach.Reach, how far back its history gave his trades

    @property
    def warn(self) -> bool:
        """A state that asks something of him: reconnect, or a sync that failed."""
        return bool(self.renew) or self.state.startswith(SYNC_FAILED.split("{")[0])

    @property
    def tone(self) -> str:
        """The state chip's tone: ``warn`` when it asks something of him, ``good`` once a sync
        finished, ``neutral`` otherwise (syncing, not synced yet, uploaded)."""
        if self.warn:
            return "warn"
        if self.state.startswith(SYNCED.split("{")[0]):
            return "good"
        return "neutral"

    @property
    def kind_label(self) -> str:
        return CONNECTED if self.kind == "connected" else UPLOADED_BOOK

    @property
    def client_id_label(self) -> str:
        """The locked account's label on the token reconnect form."""
        return CLIENT_ID_LABEL.format(broker=self.broker.name)

    @property
    def reconnect_label(self) -> str:
        """The token reconnect form's button."""
        return RECONNECT_WITH_TOKEN.format(broker=self.broker.name)

    @property
    def connect_label(self) -> str:
        """The hero's Connect {broker}, for an uploaded tradebook Scope can connect."""
        return CONNECT.format(broker=self.broker.name)

    @property
    def where(self) -> str:
        return broker_chip.WHERE.get(self.broker.key, "")

    @property
    def add_missing_href(self) -> str:
        return f"/upload?broker={self.broker.key}&mode=upload"


@dataclass(frozen=True)
class Banner:
    title: str
    body: str
    broker: brokers.Broker

    @property
    def upload_label(self) -> str:
        return UPLOAD_BROKER.format(broker=self.broker.name)

    @property
    def upload_href(self) -> str:
        return f"/upload?broker={self.broker.key}&mode=upload"


@dataclass(frozen=True)
class Accounts:
    rows: tuple[Row, ...]
    banners: tuple[Banner, ...] = field(default=())


def _renew(broker: brokers.Broker) -> dict:
    if broker.renew == "sign_in":
        label = broker_chip.SIGN_IN_AGAIN.format(broker=broker.name)
    else:
        label = broker_chip.PASTE_AGAIN.format(broker=broker.name)
    return {
        "state": NEEDS_RECONNECT,
        "renew": broker.renew if broker.key in broker_chip.WHERE else "",
        "renew_label": label,
    }


def _connected(
    broker: brokers.Broker,
    row: m.BrokerConnection | None,
    app: m.BrokerApp | None,
    now: datetime,
) -> Row:
    kept_id = row.account if row is not None else None
    account = broker_chip.mask(kept_id or (app.client_id if app is not None else None))
    where = broker_chip.WHERE.get(broker.key, "")
    disconnect = f"{where}/disconnect" if where else ""
    if row is None or bc.lapsed(row) or now >= row.key_expires_at:
        return Row(broker, "connected", account, disconnect_href=disconnect, **_renew(broker))
    running = row.fetch_started_at is not None and (now - row.fetch_started_at) < bc.FETCH_RUN_STALE
    failed = row.fetch_failed in REASONS and row.fetch_failed_at is not None
    if failed and row.last_fetched_at is not None:
        failed = row.fetch_failed_at > row.last_fetched_at  # type: ignore[operator]
    if running:
        state = SYNCING
    elif failed:
        reason = REASONS[str(row.fetch_failed)].format(broker=broker.name)
        state = SYNC_FAILED.format(reason=reason)
    elif row.last_fetched_at is not None:
        state = SYNCED.format(ago=ago(row.last_fetched_at, now))
    else:
        state = NOT_SYNCED
    again_at = ""
    if not running and row.last_fetched_at is not None:
        opens = row.last_fetched_at + broker_fetch.SYNC_COOLDOWN
        if now < opens:
            local = opens.astimezone(formatting.TRADER_ZONE)
            again_at = SYNC_AGAIN_AT.format(time=formatting.time_of_day(local))
    return Row(
        broker,
        "connected",
        account,
        state,
        sync=not running and not again_at and broker.key in broker_chip.WHERE,
        sync_again_at=again_at,
        disconnect_href=disconnect,
    )


def _uploads(sess: Session, trader: m.Trader) -> dict[str, m.Import]:
    """His latest upload per broker: the files he gave Scope, not what a sync wrote, nor the demo,
    nor a file that was not a tradebook."""
    imports = sess.scalars(
        select(m.Import)
        .where(m.Import.trader_id == trader.id)
        .where(
            m.Import.export_date_source.is_(None) | (m.Import.export_date_source != "connection")
        )
        .where(m.Import.source_account != "DEMO")
        .order_by(m.Import.id)
    ).all()
    latest: dict[str, m.Import] = {}
    for imp in imports:
        if imp.outcome.value == "rejected":
            continue
        key = broker_chip.ADAPTER_BROKER.get(imp.adapter_id)
        if key in brokers.BY_KEY:
            latest[key] = imp
    return latest


def _banners(
    sess: Session, trader: m.Trader, broker: brokers.Broker, uploaded: bool
) -> list[Banner]:
    name = broker.name
    if not uploaded:
        return [Banner(NO_BOOK_TITLE, NO_BOOK.format(broker=name), broker)]
    out = []
    missed = fetch_gaps.missed(sess, trader, broker.key)
    if missed:
        days = fetch_gaps.sentence("{days}", missed)
        them = "that day" if len(missed) == 1 else "those days"
        verb = "is" if len(missed) == 1 else "are"
        out.append(
            Banner(
                MISSED_TITLE.format(days=days),
                MISSED.format(broker=name, them=them, verb=verb),
                broker,
            )
        )
    last, first, gap = fetch_gaps.before_first_fetch(sess, trader, broker.key)
    if gap:
        out.append(
            Banner(
                GAP_TITLE,
                GAP.format(
                    broker=name,
                    last=formatting.day(last.isoformat()),
                    first=formatting.day(first.isoformat()),
                    start=formatting.day(gap[0].isoformat()),
                    end=formatting.day(gap[-1].isoformat()),
                ),
                broker,
            )
        )
    return out


def for_trader(sess: Session, trader: m.Trader, now: datetime | None = None) -> Accounts:
    """His accounts: connections first, in the order he made them, then his uploaded tradebooks."""
    now = now or datetime.now(UTC)
    keys = {
        r.broker: r
        for r in sess.scalars(
            select(m.BrokerConnection)
            .where(m.BrokerConnection.trader_id == trader.id)
            .order_by(m.BrokerConnection.id)
        )
    }
    apps = {
        a.broker: a
        for a in sess.scalars(
            select(m.BrokerApp).where(m.BrokerApp.trader_id == trader.id).order_by(m.BrokerApp.id)
        )
    }
    rows: list[Row] = []
    banners: list[Banner] = []
    uploads = _uploads(sess, trader)
    for key in [*keys, *(k for k in apps if k not in keys)]:
        broker = brokers.BY_KEY.get(key)
        if broker is None:
            continue
        row = _connected(broker, keys.get(key), apps.get(key), now)
        if key == dhan_reach.BROKER:
            row = replace(row, reach=dhan_reach.for_trader(sess, trader))
        rows.append(row)
        if broker.today_only:
            banners.extend(_banners(sess, trader, broker, key in uploads))
    connected = set(keys) | set(apps)
    for key, imp in uploads.items():
        broker = brokers.BY_KEY[key]
        where = broker_chip.WHERE.get(key, "")
        rows.append(
            Row(
                broker,
                "uploaded",
                "",
                UPLOADED.format(ago=ago(imp.created_at, now)),
                connect_href=where if where and key not in connected else "",
            )
        )
    return Accounts(tuple(rows), tuple(banners))


LIST_HREF = "/account#accounts"
SETTINGS = "your settings"


def to_your_accounts(sentence: str) -> Markup:
    """The consent's "Press Disconnect in your settings", with "your settings" a link to this
    list. Only a link is added: the words, and what is kept as the wording he was shown, stay as
    they are."""
    safe = str(escape(sentence))
    if SETTINGS not in safe:
        return Markup(safe)
    link = f'<a class="link" href="{LIST_HREF}">{SETTINGS}</a>'
    return Markup(safe.replace(SETTINGS, link, 1))


def register(env) -> None:
    env.filters["to_your_accounts"] = to_your_accounts
