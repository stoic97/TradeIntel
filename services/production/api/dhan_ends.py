"""Dhan's day key ends: say when, before it does, and after it has, with a one-tap reconnect.

Dhan's access token lasts 24 hours, so a connected trader makes a new one each day or Scope stops
fetching. ``line_for`` is the one place that decides what the page says about it:

- **soon**: under ``WARN_WITHIN`` left on the key kept for him, "Your Dhan connection ends at
  {time}." Only Home and Your accounts carry it (``SOON_PAGES``).
- **ended**: the key ended (or Scope already deleted its copy), "Your Dhan connection ended at
  {time}, so your new trades stopped coming in." Every page of his own record carries it, once, in
  the layout's one line spot (``_dhan_ends.html``).

The time is the key's own end as Dhan gave it at connect (``broker_connection.store_key``'s
``expires_at``: the token's ``exp``, or the earlier of it and Dhan's ``expiryTime`` for the API key
way), shown in IST. When he connected by his own API key, Scope deletes the day's key row once it
ends and only his app is left, so that line says the connection has ended with no time.

The tap goes where reconnecting is quickest: Connect Dhan again with his Client ID filled in
(``/connect/dhan?again=1``), or, with his own API key kept and that way open, straight to Dhan's
sign-in (a POST to ``/connect/dhan/sign-in``). New words, D9 requested on the ticket.
"""

# TICKET-1467

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from services.production.accounts import broker_connection as bc
from services.production.api import formatting, routes_connect_dhan
from services.production.db import models as m

BROKER = "dhan"
WARN_WITHIN = timedelta(hours=6)
"""How long before the key ends the line appears (the ticket's gate 1)."""

TAP = "Reconnect in one tap ›"
SOON = "Your Dhan connection ends at {time}."
ENDED = "Your Dhan connection ended at {time}, so your new trades stopped coming in."
ENDED_NO_TIME = "Your Dhan connection has ended, so your new trades stopped coming in."
ON_DAY = "{time} on {day}"

AGAIN_HREF = "/connect/dhan?again=1"
SIGN_IN_ACTION = "/connect/dhan/sign-in"

SOON_PAGES = ("home_signed_in.html", "account.html")
"""Before the end, the line is on Home and Your accounts only; after it, on every record page."""


@dataclass(frozen=True)
class EndsLine:
    kind: str  # "soon" or "ended"
    sentence: str
    href: str = AGAIN_HREF
    sign_in: bool = False  # True: the tap is a POST to Dhan's sign-in with his kept API key

    tap = TAP
    action = SIGN_IN_ACTION


def when(at: datetime, now: datetime) -> str:
    """The IST clock time, with the day when it is not today in India."""
    local = at.astimezone(formatting.TRADER_ZONE)
    clock = formatting.time_of_day(local)
    if local.date() == now.astimezone(formatting.TRADER_ZONE).date():
        return clock
    return ON_DAY.format(time=clock, day=formatting.local_day(at))


def _aware(at: datetime) -> datetime:
    return at if at.tzinfo is not None else at.replace(tzinfo=UTC)


def _sign_in_open(sess: Session, trader: m.Trader) -> bool:
    """Whether his tap can go straight to Dhan's sign-in: his own API key is kept, and that way is
    open to him (``routes_connect_dhan.api_key_open``)."""
    app = sess.scalars(
        select(m.BrokerApp.id).where(
            m.BrokerApp.trader_id == trader.id, m.BrokerApp.broker == BROKER
        )
    ).first()
    return app is not None and routes_connect_dhan.api_key_open(trader)


def line_for(sess: Session, trader: m.Trader, now: datetime | None = None) -> EndsLine | None:
    """What his Dhan connection's end says now, or None: not connected, or more than
    ``WARN_WITHIN`` left."""
    now = now or datetime.now(UTC)
    row = sess.scalars(
        select(m.BrokerConnection).where(
            m.BrokerConnection.trader_id == trader.id, m.BrokerConnection.broker == BROKER
        )
    ).first()
    sign_in = _sign_in_open(sess, trader)
    if row is None:
        if not sign_in:  # never connected, or disconnected: nothing to say
            return None
        return EndsLine("ended", ENDED_NO_TIME, sign_in=True)
    ends = _aware(row.key_expires_at)
    if bc.lapsed(row) or ends <= now:
        return EndsLine("ended", ENDED.format(time=when(ends, now)), sign_in=sign_in)
    if ends - now < WARN_WITHIN:
        return EndsLine("soon", SOON.format(time=when(ends, now)), sign_in=sign_in)
    return None


def for_page(sess: Session, trader: m.Trader, name: str) -> EndsLine | None:
    """The line a page carries: the ended line on every page, the soon line on ``SOON_PAGES``."""
    line = line_for(sess, trader)
    if line is None or (line.kind == "soon" and name not in SOON_PAGES):
        return None
    return line


def email_line(sess: Session, trader: m.Trader, base: str) -> str | None:
    """The opt-in day email's reconnect line, only once his Dhan key has ended."""
    line = line_for(sess, trader)
    if line is None or line.kind != "ended":
        return None
    return f"{line.sentence} {TAP}\n{base}{AGAIN_HREF}"
